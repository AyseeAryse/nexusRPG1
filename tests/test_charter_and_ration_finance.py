import json
from copy import deepcopy

from src.systems import charter_budget as charter, economic_ledger as ledger, lunar_filters, market_network
from src.systems import polar_procurement as polar, ration_finance as ration, supply
from tests.test_corridor import game  # noqa: F401
from tests.test_heir_freight import start
from src.systems import heir_freight


def test_90_days_missed_contribution_and_restricted_reallocation(game):
    api, client, model, paths = game
    assert client.post("/api/character/create", json={"origin": heir_freight.ORIGIN, "age": 27}).status_code == 200
    api.engine.state.id = "econ03-charter-2387"
    assert client.post("/api/game/start", json={"name": "Рэй"}).status_code == 200
    api.engine.state.citylife[market_network.KEY]["policy"]["activation_days"] = 365
    assert client.post("/api/save", json={"slot_name": "before-policy"}).get_json()["success"]
    arms = {}
    for name, held, approvals in (
        ("normal", [], ["JP", "US", "IN"]),
        ("missed", [1], ["JP", "US", "IN"]),
        ("denied", [1], ["JP", "JP", "invalid", "US"]),
    ):
        api.engine = type(api.engine)(**paths)
        assert client.post("/api/load", json={"slot_name": "before-policy"}).get_json()["success"]
        s = api.engine.state
        settings = s.citylife[charter.KEY]["policy"]
        settings["withhold_installments"] = held
        settings["emergency"]["approvals"] = approvals
        api.engine._advance_time(90 * 1440)
        j = s.economic_ledger
        c = s.citylife[charter.KEY]
        assert ledger.reconcile(j)
        assert len(c["calls"]) == 3
        assert all(row["paid"] in (0, row["amount"]) for row in c["calls"].values())
        assert sum(row["paid"] for row in c["calls"].values()) == (600 if held else 900)
        assert list(c["calls"].values())[0]["paid"] == (0 if held else 300)
        m = c["mandate"]
        if approvals[-1] == "US":
            assert m is None and c["proceedings"]
        else:
            assert m["used"] and m["amount"] <= m["cap"] <= 176
            assert 0 == charter.reallocate(s, day=m["issued"], freight=polar.FREIGHT,
                                           maintenance=polar.MAINTENANCE, requested=44, free=630)
            assert 0 == charter.reallocate(s, day=m["expires"], freight=polar.FREIGHT,
                                           maintenance=polar.MAINTENANCE, requested=44, free=630)
        assert sum(row["amount"] for row in j["entries"].values()
                   if row["id"].startswith("charter_budget:") and row["payer"] == polar.TREASURY) == (600 if held else 900)
        stock = s.citylife[lunar_filters.KEY]
        world_news = client.get("/api/world").get_json()
        assert not world_news["filter_news"]  # Still on Earth; no remote private books leaked.
        assert "economic_ledger" not in client.get("/api/state").get_json()
        assert ledger.balance(j, ration.ESCROW) == (s.orbit["contract"] or {}).get("payment", 0)
        assert s.orbit["stock"] == 12 + s.orbit["delivered"] + s.orbit["imports"] - s.orbit["used"] - s.orbit["sold"]
        arms[name] = {"freight": ledger.balance(j, polar.FREIGHT), "repaired": stock["remanufactured"],
                      "issued": stock["issued"], "stock": stock["stock"], "transfer": (m or {}).get("amount", 0),
                      "ration_cost": ledger.balance(j, ration.REPLACEMENT), "ration_tariff": supply.tariff(s.orbit),
                      "assessment_paid": [r["paid"] for r in c["calls"].values()]}
    assert arms["missed"]["transfer"] > arms["normal"]["transfer"]
    assert arms["missed"]["freight"] < arms["normal"]["freight"]
    assert arms["denied"]["repaired"] < arms["missed"]["repaired"] <= arms["normal"]["repaired"]
    assert {a["ration_tariff"] for a in arms.values()} == {arms["normal"]["ration_tariff"]}
    print("ECON-03 90 days:", json.dumps(arms, ensure_ascii=False, sort_keys=True))
    model.generate.assert_not_called()


def test_tender_real_restart_source_contract_and_retail(game):
    api, client, _, _ = game
    assert start(game).status_code == 200
    e = api.engine
    s = e.state
    # Do not use price-affecting randomness: both payment paths use the real managed offer.
    zone = next(z for z in e.streets.values() if z["key"] == "ind")
    loc = next(k for k, v in e.streets.items() if v is zone)
    e._set_local_start(loc, zone["sites"][0]["rooms"][0]["address"])
    item = next(i for i in client.get("/api/shop").get_json()["items"] if i["id"] == s.orbit["item"])
    assert client.post("/api/shop/buy", json={"item_id": item["id"], "quote": item["price"]}).status_code == 200
    wallet_balance = s.character["credits"]
    assert e._handle_mechanical_action({"type": "buy", "target": item["id"]})["success"]
    assert s.character["credits"] == wallet_balance - item["price"]
    j = s.economic_ledger
    assert len([k for k in j["entries"] if ":retail:" in k]) == 2
    assert ration.balance(s, ration.KITCHEN) == 40000 + 2 * item["price"]
    group = s.orbit["groups"][0]
    group["until"] = 1
    account = ration.account_for(group)
    ledger.transfer(j, "test:operating_loss", account, ration.WORK, group["budget"] - 40,
                    e._campaign_minute(), "Тестовая хозяйственная потеря", "test")
    sponsor_before = ration.balance(s, ration.SPONSOR)
    e._advance_time(5 * 1440)
    n = s.orbit["period"]
    r = j["entries"][f"{ration.KEY}:restart:{n}:{group['id']}"]
    assert (r["payer"], r["payee"], r["amount"]) == (ration.SPONSOR, account, 18 * s.orbit["unit"] - 40)
    assert ration.balance(s, ration.SPONSOR) == sponsor_before - r["amount"]
    assert s.orbit["contract"]["escrowed"]
    assert ledger.reconcile(j)
    assert client.post("/api/save", json={"slot_name": "escrow"}).get_json()["success"]
    before = deepcopy(j)
    assert client.post("/api/load", json={"slot_name": "escrow"}).get_json()["success"]
    assert e.state.economic_ledger == before


def test_empty_sponsor_cannot_create_contractor_money(game):
    api, _, _, _ = game
    assert start(game).status_code == 200
    s = api.engine.state
    j = s.economic_ledger
    g = s.orbit["groups"][0]
    for source in (ration.SPONSOR, ration.account_for(g)):
        ledger.transfer(j, f"test:exhaust:{source}", source, ration.WORK, ledger.balance(j, source),
                        api.engine._campaign_minute(), "Real cash was already spent", "test")
    g["until"] = 1
    api.engine._advance_time(5 * 1440)
    assert ration.balance(s, ration.account_for(g)) == 0
    assert g["until"] > s.orbit["period"]
    assert not any(k.startswith(f"{ration.KEY}:restart:") for k in j["entries"])
    assert ledger.reconcile(j)


def test_same_supply_contract_delay_changes_price_and_recipient(game):
    from tests.test_supply_world import stage

    i = stage(game)
    api, client, _, paths = game
    e = api.engine
    s = e.state
    # Hold 10 of the 12 original lots in reserve for this counterfactual.
    s.orbit["stock"], s.orbit["used"] = 10, s.orbit["used"] - 10
    assert client.post("/api/save", json={"slot_name": "food-fork"}).get_json()["success"]
    cases = {}
    for name, load in (("on_time", 0), ("delay", 14)):
        api.engine = type(api.engine)(**paths)
        assert client.post("/api/load", json={"slot_name": "food-fork"}).get_json()["success"]
        e = api.engine
        s = e.state
        s.citylife["districts"]["ind"]["firms"][i]["queue"] = load
        e._advance_time(5 * 1440)
        news = client.get("/api/world").get_json()["supply_news"][-1]
        offer = next(x for x in client.get("/api/shop").get_json()["items"] if x["id"] == s.orbit["item"])
        j = s.economic_ledger
        assert ledger.reconcile(j)
        booked = f"{ration.KEY}:delivery:1" in j["entries"]
        assert booked == (name == "on_time")
        assert news["stock"] == offer["stock"]
        cases[name] = (news["tariff"], offer["price"], news["stock"])
    assert cases["delay"][0] == 125 and cases["on_time"][0] < 125
    assert cases["delay"][1] > cases["on_time"][1]
    print("ECON-03 food delivery fork:", cases)
