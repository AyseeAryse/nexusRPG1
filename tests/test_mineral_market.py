from src.systems import economic_ledger as ledger, mineral_market as minerals, solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_corridor_commerce import setup
from tests.test_solar_exchange import local, snap, step


def near_depletion(game):
    api, client, s, _, model, paths = setup(game)
    m = s.solar_exchange
    # Same calibrated deposit in both branches, before the first use of ore.
    m["opening"]["belt_ore"] = m["stock"]["belt_ore"] = 9
    assert client.post("/api/save", json={"slot_name": "before-depletion"}).get_json()["success"]
    return api, client, model, paths


def variants(api, client, paths, paused=()):
    api.engine = type(api.engine)(**paths)
    assert client.post("/api/load", json={"slot_name": "before-depletion"}).get_json()["success"]
    m = api.engine.state.solar_exchange
    v = m[minerals.KEY]
    v["paused_sites"] = list(paused)
    v["treasury"]["cfg"]["policy"] = "reserve"  # ECON-06 isolates existing suppliers from new investment.
    return api.engine, m, v


def test_funded_alternatives_change_supply_long_after_primary_deposit(game):
    api, client, model, paths = near_depletion(game)
    partial = []
    final = []
    for paused in ((), ("rim_cut", "survey_spur")):
        e, m, v = variants(api, client, paths, paused)
        step(e, 1095)
        assert v["legacy_depleted"] is not None and m["stock"]["belt_ore"] == 0
        local(e, "deck")
        public = client.get("/api/world").get_json()
        assert public["solar_trade"]["minerals"]["primary_exhausted"]
        assert not any(site["account"] in repr(public) for site in v["cfg"]["sites"])
        partial.append((m["totals"]["made_belt_parts"], m["totals"]["tracked_repairs"],
                        sum(x["received"] for x in v["sites"].values()), m["totals"]["made_mars_food"]))
        step(e, 2555)
        assert m["stock"]["belt_ore"] == 0
        assert all(r["received"] <= r["contracted"] <= site["reserve"]
                   for site in v["cfg"]["sites"] for r in [v["sites"][site["id"]]])
        final.append((m["totals"]["made_belt_parts"], m["totals"]["tracked_repairs"],
                      sum(x["received"] for x in v["sites"].values()), m["totals"]["made_mars_food"]))
    print("ECON-06 years 3/10:", partial, final)
    assert partial[0][0] > partial[1][0], partial
    assert partial[0][2] > partial[1][2], partial
    for base, no_alt in zip(final[0], final[1]):
        assert base > no_alt, final
    model.generate.assert_not_called()


def test_bidders_are_funded_receive_after_eta_and_can_lose(game):
    api, client, model, paths = near_depletion(game)
    e, m, v = variants(api, client, paths)
    # At the first purchase window, primary/scrap satisfy near-term demand.
    step(e, 120)
    for _ in range(12):
        if v["orders"]:
            break
        step(e, 30)
    order = v["orders"][0]
    assert order["site"] == "rim_cut"
    j = e.state.economic_ledger
    assert j["entries"][order["id"]+":reserved"]["amount"] == order["qty"] * order["ask"]
    assert order["id"]+":permit" in j["entries"]
    assert order["id"]+":accepted" not in j["entries"]
    remaining = order["due"] - m["last_day"]
    step(e, remaining - 5)
    assert order["id"]+":accepted" not in j["entries"]
    step(e, 5)
    assert j["entries"][order["id"]+":accepted"]["minute"] == trade.moment(order["due"])
    assert v["sites"]["rim_cut"]["received"] > 0

    slow, slow_m, slow_v = variants(api, client, paths, ("rim_cut",))
    step(slow, 810)
    assert slow_v["sites"]["rim_cut"]["contracted"] == 0
    assert slow_v["sites"]["survey_spur"]["received"] > 0
    assert slow_v["legacy_depleted"] is not None
    local(slow, "deck")
    public = client.get("/api/world").get_json()
    assert any("Геологический отвод" in row["text"] for row in public["solar_news"])
    model.generate.assert_not_called()


def test_price_and_real_hero_purchase_share_the_industrial_stock(game):
    api, client, s, _, _, _ = setup(game)
    m = s.solar_exchange
    m["opening"]["belt_ore"] = m["stock"]["belt_ore"] = 2
    step(api.engine, 120)
    local(api.engine, "deck")
    seller = m["cfg"]["operating_accounts"]["belt"]
    inventory = m["stock"]["belt_parts"]
    cash = ledger.balance(s.economic_ledger, seller)
    quote = client.get("/api/world").get_json()["solar_trade"]["parts_price"]
    assert quote >= 110
    assert client.post("/api/shop/buy", json={"item_id":trade.PART_ITEM,"quote":quote+1}).status_code == 409
    assert client.post("/api/shop/buy", json={"item_id":trade.PART_ITEM,"quote":quote}).status_code == 200
    assert m["stock"]["belt_parts"] == inventory - 1
    assert ledger.balance(s.economic_ledger, seller) == cash + quote
    step(api.engine, 0)


def test_reload_and_large_time_jump_preserve_mineral_ledger(game):
    api, client, model, paths = near_depletion(game)
    results = []
    for chunks in ([3650], [275, 1115, 1250, 1010]):
        e, m, v = variants(api, client, paths)
        for period in chunks:
            step(e, period)
            assert client.post("/api/save", json={"slot_name":"minerals-in-progress"}).get_json()["success"]
            assert client.post("/api/load", json={"slot_name":"minerals-in-progress"}).get_json()["success"]
        results.append(snap(e))
    assert results[0] == results[1]
    model.generate.assert_not_called()


def test_concessions_cannot_borrow_from_protected_cash(game):
    api, client, _, paths = near_depletion(game)
    e, m, v = variants(api, client, paths)
    s = e.state
    j = s.economic_ledger
    belt = m["cfg"]["operating_accounts"]["belt"]
    fund = v["cfg"]["workshop_cash_reserve"]
    ledger.transfer(j, "test:cash-reserved", belt, minerals.WORK,
                    ledger.balance(j, belt) - fund, 0, "Резерв внешних обязательств", "test")
    m["stock"]["belt_ore"] = m["opening"]["belt_ore"] = 0
    minerals.purchase(s, m, 120, trade.moment(120))
    assert v["opened"] == 120
    assert v["orders"] == []
    assert not any(x["permitted"] for x in v["sites"].values())
    assert ledger.balance(j, minerals.ESCROW) == 0
    assert ledger.balance(j, minerals.PERMITS) == 0
    assert ledger.balance(j, belt) == fund
    assert all(minerals.check(s, m).values())


def test_old_trade_save_activates_market_without_backdated_orders(game):
    import json
    from pathlib import Path

    from src.systems import ledger_storage

    api, client, s, _, _, _ = setup(game)
    e = api.engine
    step(e, 150)
    assert client.post("/api/save", json={"slot_name": "before-market-upgrade"}).get_json()["success"]
    save = Path(e._save_path("before-market-upgrade"))
    raw = json.loads(save.read_text())
    data = raw["state"]
    v = data[trade.KEY].pop(minerals.KEY)
    journal = ledger_storage.unpack(data["economic_ledger"])
    for name in (minerals.ESCROW, minerals.PERMITS, minerals.WORK, *(x["account"] for x in v["cfg"]["sites"])):
        del journal["accounts"][name]
    data["economic_ledger"] = journal
    save.write_text(json.dumps(raw))
    assert client.post("/api/load", json={"slot_name": "before-market-upgrade"}).get_json()["success"]
    state = e.state
    installed = state.solar_exchange[minerals.KEY]
    assert installed["installed"] == e._campaign_minute() // 1440
    assert installed["opened"] is None
    assert installed["orders"] == []
    step(e, 30)
    assert not any(key.startswith("solar:mineral:") for key in state.economic_ledger["entries"])


def test_exhausted_concessions_do_not_regenerate(game):
    api, client, _, paths = near_depletion(game)
    e, m, v = variants(api, client, paths)
    for site in v["cfg"]["sites"]:
        site["reserve"] = 4
        v["sites"][site["id"]]["remaining"] = 4
    step(e, 1095)
    assert v["legacy_depleted"] is not None
    assert all(x["received"] == 4 and not x["remaining"] for x in v["sites"].values())
    no_new_arrivals = {key: x["received"] for key, x in v["sites"].items()}
    step(e, 1095)
    assert {key: x["received"] for key, x in v["sites"].items()} == no_new_arrivals
    assert v["ore"] == 0 and not v["orders"]
    assert v["shortage_cycles"] > 0
    assert ledger.balance(e.state.economic_ledger, minerals.ESCROW) == 0
