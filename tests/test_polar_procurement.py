import json
from copy import deepcopy

import pytest

from src.systems import academic, economic_ledger as ledger, lunar_filters, market_network, polar_procurement as polar
from tests.test_corridor import game  # noqa: F401
from tests.test_heir_freight import start

DAY = 1440


def snap(game):
    state = game[0].engine.state
    return deepcopy((state.citylife[polar.KEY], state.economic_ledger, state.citylife[lunar_filters.KEY]))


def test_90_days_world_funds_base_freight_and_repairs_without_hero(game):
    api, client, model, paths = game
    assert start(game, explicit=False).status_code == 200
    api.engine.state.citylife[market_network.KEY]["policy"]["activation_days"] = 365
    start_cash = api.engine.state.character["credits"]
    assert client.post("/api/save", json={"slot_name": "opening"}).get_json()["success"]
    initial, opened, initial_stock = snap(game)
    assert initial["contract"]["state"] == "authorised"
    assert ledger.balance(opened, polar.TREASURY) == 900
    assert ledger.balance(opened, polar.FREIGHT) == 1250
    assert ledger.balance(opened, polar.MAINTENANCE) == 1150

    api.engine._advance_time(3 * DAY)
    live, spent, _ = snap(game)
    assert live["contract"]["state"] == "dispatched" and live["contract"]["invoice"] is None
    assert ledger.balance(spent, polar.CARRIER) == 275
    assert ledger.balance(spent, polar.FREIGHT) == 1250
    assert client.post("/api/save", json={"slot_name": "in_transit"}).get_json()["success"]

    api.engine = type(api.engine)(**paths)
    assert client.post("/api/load", json={"slot_name": "in_transit"}).get_json()["success"]
    assert snap(game)[:2] == (live, spent)
    for _ in range(87):
        api.engine._advance_time(DAY)
    normal = snap(game)
    case, journal, stock = normal
    contract = case["contract"]
    assert contract["state"] == "paid"
    assert contract["quote"] == {"units": 3, "crew": 165, "terminal": 360, "cost": 525, "margin": 95, "price": 620}
    assert contract["invoice"]["paid_minute"] == case["opened_minute"] + 6 * DAY
    assert ledger.balance(journal, polar.CARRIER) == 895
    assert ledger.balance(journal, polar.FREIGHT) == 630 - sum(r["reallocated"] for r in case["repair_orders"].values())
    assert len(case["repair_orders"]) == 18
    assert stock["received"] == 3
    assert sum(r["funded"] for r in case["repair_orders"].values()) == stock["remanufactured"]
    assert stock["stock"] == initial_stock["stock"] + stock["received"] + stock["remanufactured"] - stock["issued"]
    additions = sum(row["amount"] for row in journal["entries"].values()
                    if row["payee"] == polar.MAINTENANCE and row["id"].startswith("charter_budget:"))
    assert 1150 + additions - ledger.balance(journal, polar.MAINTENANCE) == ledger.balance(journal, polar.WORKSHOP)
    assert ledger.reconcile(journal)
    external = sum(r["amount"] for r in journal["entries"].values() if r["payer_external"])
    assert sum(a["opening"] for a in journal["accounts"].values()) + external == sum(
        a["balance"] for a in journal["accounts"].values())
    assert api.engine.state.character["credits"] == start_cash

    api.engine = type(api.engine)(**paths)
    assert client.post("/api/load", json={"slot_name": "opening"}).get_json()["success"]
    api.engine._advance_time(90 * DAY)
    assert snap(game) == normal
    assert not client.get("/api/world").get_json()["filter_news"]
    balances = {k: a["balance"] for k, a in journal["accounts"].items()}
    print("ECON-02 day 90:", json.dumps({"balances": balances, "receipts": len(journal["entries"]),
          "required_repairs": sum(r["requested"] for r in case["repair_orders"].values()),
          "funded_repairs": stock["remanufactured"], "issued": stock["issued"],
          "stock": stock["stock"]}, ensure_ascii=False, sort_keys=True))
    model.generate.assert_not_called()


def test_tariff_uses_slots_and_defers_unfunded_stock_recovery(game):
    api, client, _, _ = game
    assert start(game).status_code == 200
    case = api.engine.state.citylife[polar.KEY]
    route = case["route"]
    assert polar.tariff(route, 4, 3)["price"] > polar.tariff(route, 3, 3)["price"]
    with pytest.raises(ValueError, match="does not fit"):
        polar.tariff(route, 5, 3)
    # Stress case: same colony and stock, but updated unit costs exceed its earmark.
    case["repair_unit_cost"] = 1400
    api.engine._advance_time(10 * DAY)
    assert sum(r["requested"] for r in case["repair_orders"].values()) > 0
    assert all(r["funded"] == 0 for r in case["repair_orders"].values())
    j = api.engine.state.economic_ledger
    assert ledger.balance(j, polar.MAINTENANCE) == 1150
    assert ledger.balance(j, polar.WORKSHOP) == 0
    assert ledger.reconcile(j)
    assert client.post("/api/map/move", json={"planet": "Луна"}).get_json()["success"]
    news = client.get("/api/world").get_json()["filter_news"]
    assert any("Целевая смета не покрыла восстановление" in row["text"] for row in news)
    assert "carrier_working_cash" not in repr(news) and "appropriated_polar_program" not in repr(news)


def test_same_background_finance_in_academic_campaign(game):
    api, client, model, _ = game
    assert client.post("/api/character/create", json={"name": "Рэй", "age": 22}).status_code == 200
    assert client.post("/api/game/start", json={"name": "Рэй", "episode": academic.EPISODE}).status_code == 200
    assert polar.KEY in api.engine.state.citylife
    api.engine._advance_time(10 * DAY)
    case, journal, stock = snap(game)
    assert case["contract"]["invoice"]["credits"] == 620
    assert stock["received"] == 3 and len(case["repair_orders"]) == 2
    assert ledger.reconcile(journal)
    model.generate.assert_not_called()
