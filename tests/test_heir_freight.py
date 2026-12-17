"""Proof that choice changes the existing Moon stock, not just the opening text."""

import json

from src.systems import critical_shipment, economic_ledger, heir_freight, lunar_filters
from tests.test_corridor import game  # noqa: F401


def start(game, origin=heir_freight.ORIGIN, age=27, explicit=True):
    _, client, _, _ = game
    c = client.post("/api/character/create", json={"origin": origin, "name": "Рэй", "age": age})
    assert c.status_code == 200
    return client.post("/api/game/start", json={"name": "Рэй", **({"episode": heir_freight.EPISODE} if explicit else {})})


def state(game):
    return game[1].get("/api/state").get_json()


def act(game, op):
    button = next(x for x in state(game)["heir_freight"]["actions"] if x["op"] == op)
    p = game[1].post("/api/action/stream", json={"action": button["action"]}).get_json()
    assert "error" not in p, p
    return button["action"]


def test_fork_has_different_payer_dates_and_live_lunar_receipts(game):
    api, client, model, paths = game
    assert start(game, explicit=False).status_code == 200
    v = state(game)["heir_freight"]
    assert v["scope"] == "нет"
    personal, company = v["personal_cash"], v["company_cash"]
    assert personal > 280 and company == 700
    assert client.post("/api/save", json={"slot_name": "same-start"}).get_json()["success"]

    for mode, qty, day, debits, cutoff in (
        ("personal", 3, 4, (280, 0), 5),
        ("company", 4, 5, (0, 460), 5),
        ("regular", 3, 6, (0, 0), 10),
    ):
        api.engine = type(api.engine)(**paths)
        assert client.post("/api/load", json={"slot_name": "same-start"}).get_json()["success"]
        if mode == "company":
            act(game, "mandate")
            assert state(game)["heir_freight"]["scope"] == "действует"
        old = act(game, mode if mode != "regular" else "wait")
        v = state(game)["heir_freight"]
        journal = api.engine.state.economic_ledger
        receipt = v["receipt"]
        assert economic_ledger.balance(journal, heir_freight.CARRIER) == sum(debits)
        assert economic_ledger.reconcile(journal)
        if receipt:
            assert (receipt["amount"], receipt["payee_before"], receipt["payee_after"]) == (sum(debits), 0, sum(debits))
            assert receipt["payee"] == heir_freight.CARRIER
            assert receipt["id"] == v["order"]["receipt_id"]
        else:
            assert mode == "regular" and heir_freight.PAYMENT not in journal["entries"]
        assert v["order"]["source"] == mode
        assert (v["units"], v["arrival_days"]) == (qty, day)
        assert v["reserve_receipt"] is None and v["reserve_status"] == "pending"
        assert (personal-v["personal_cash"], company-v["company_cash"]) == debits
        assert "error" in client.post("/api/action", json={"action": old}).get_json()
        assert client.post("/api/save", json={"slot_name": "booked"}).get_json()["success"]
        api.engine = type(api.engine)(**paths)
        assert client.post("/api/load", json={"slot_name": "booked"}).get_json()["success"]
        assert state(game)["heir_freight"] == v
        assert api.engine.state.economic_ledger == journal
        start_day = api.engine.state.citylife[lunar_filters.KEY]["opened_day"]
        if mode == "regular":
            api.engine._advance_time(6 * 1440)
            mid = state(game)["heir_freight"]
            assert mid["stage"] == "arrived" and mid["reserve_receipt"] is None
            assert "ещё не зарегистрировано" in heir_freight.facts(mid)
            api.engine._advance_time(4 * 1440)
        else:
            api.engine._advance_time(10 * 1440)
        delivered = state(game)["heir_freight"]
        assert delivered["reserve_receipt"] == {"day": cutoff, "units": qty}
        assert delivered["reserve_status"] == "recorded"
        assert "Зачислено в лунный резерв" in heir_freight.facts(delivered)
        assert not client.get("/api/world").get_json()["filter_news"]
        assert client.post("/api/map/move", json={"planet": "Луна"}).get_json()["success"]
        news = client.get("/api/world").get_json()["filter_news"]
        rows = [x for x in news if x["received"]]
        assert len(rows) == 1 and (rows[0]["received"], rows[0]["day"] - start_day) == (qty, cutoff)
        assert "компания" not in rows[0]["text"] and "amount" not in rows[0]
        ship = api.engine.state.critical_shipment
        assert ship["stage"] == "arrived" and ship["broker"] == heir_freight.KEY
        assert state(game)["character"]["credits"] == personal-debits[0]
        assert not any(q.get("episode") == critical_shipment.EPISODE_ID for q in api.engine.state.completed_quests)
        api.engine._advance_time(10 * 1440)
        assert api.engine.state.citylife[lunar_filters.KEY]["received"] == qty
        assert state(game)["heir_freight"]["reserve_receipt"] == {"day": cutoff, "units": qty}
        # Old saves mark the cargo registered without storing a separately dated entry.
        del api.engine.state.citylife[lunar_filters.KEY]["story_receipt"]
        legacy = state(game)["heir_freight"]
        assert legacy["reserve_receipt"] is None and legacy["reserve_status"] == "historical"
        assert "не подтверждена" in heir_freight.facts(legacy)
    model.generate.assert_not_called()


def test_no_company_budget_without_mandate_or_after_expiry(game):
    api, client, _, _ = game
    assert start(game, origin="ORIGIN_EARTH_SLUMS").status_code == 400
    assert start(game, age=17).status_code == 400
    assert start(game).status_code == 200
    v = state(game)["heir_freight"]
    assert {a["op"] for a in v["actions"]} == {"personal", "mandate", "wait"}
    ticket = next(a for a in v["actions"] if a["op"] == "personal")
    forged = ticket["action"].replace(ticket["label"], "Оплатить перевозку из бюджета компании (460 ₡)")
    assert "error" in client.post("/api/action/stream", json={"action": forged}).get_json()
    assert state(game)["heir_freight"] == v
    assert not (state(game)["critical_shipment"] or {}).get("actions")
    act(game, "mandate")
    company = next(a["action"] for a in state(game)["heir_freight"]["actions"] if a["op"] == "company")
    assert client.post("/api/map/move", json={"planet": "Луна"}).get_json()["success"]
    assert "error" in client.post("/api/action", json={"action": company}).get_json()
    assert "error" not in client.post("/api/action", json={"action": "Подождать сутки"}).get_json()
    assert state(game)["heir_freight"]["order"]["source"] == "regular"
    assert "error" in client.post("/api/action", json={"action": company}).get_json()
    assert state(game)["heir_freight"]["company_cash"] == v["company_cash"]
    assert state(game)["character"]["credits"] == v["personal_cash"]
    assert api.engine.state.critical_shipment["route"] == "decline"

def test_legacy_paid_wallet_is_imported_without_second_debit(game):
    api, client, _, paths = game
    assert start(game).status_code == 200
    act(game, "personal")
    cash = state(game)["heir_freight"]["personal_cash"]
    assert client.post("/api/save", json={"slot_name": "legacy"}).get_json()["success"]
    filename = api.engine._save_path("legacy")
    with open(filename, encoding="utf-8") as infile:
        saved = json.load(infile)
    city = saved["state"]["citylife"]
    del saved["state"][economic_ledger.KEY]
    saved["state"]["orbit"].pop("tokyo_ration_finance")
    city.pop("charter_budget")
    del city["polar_procurement"]  # This fiscal layer did not exist in NXR-03.
    case = city[heir_freight.KEY]
    case.update(version=1, cash=700)
    del case["order"]["receipt_id"]
    with open(filename, "w", encoding="utf-8") as outfile:
        json.dump(saved, outfile)
    api.engine = type(api.engine)(**paths)
    assert client.post("/api/load", json={"slot_name": "legacy"}).get_json()["success"]
    v = state(game)["heir_freight"]
    assert v["personal_cash"] == cash and v["company_cash"] == 700
    assert v["receipt"]["imported"] and v["receipt"]["payer_before"] is None
    assert v["receipt"]["payee_after"] == 280
    api.engine._advance_time(10 * 1440)
    journal = api.engine.state.economic_ledger
    assert {k for k in journal["entries"] if not k.startswith("tokyo_ration_finance:")} == {heir_freight.PAYMENT}
    assert economic_ledger.reconcile(journal)
