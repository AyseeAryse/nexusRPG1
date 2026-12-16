from copy import deepcopy

from src.systems import economic_ledger as ledger, economic_scale as scale, solar_exchange as trade
from src.systems import supply_situation as situation
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def test_window_is_observation_not_cause_or_receipt():
    q = {"available": 0, "slot_lots": 0, "purchasable": 0,
         "shortage": 2, "underway": 5, "possible": 0}
    trip = {"destination": "belt", "cargo": "food", "due": 23}
    m = {"orders": [trip, {**trip, "cargo": "parts", "due": 13}], "epoch": 4}
    snapshot = situation.capture(m, {"mars": q, "moon": {**q, "shortage": 0}}, 10, [])
    assert snapshot == {"day": 6, "next_scheduled_arrival": 19, "lanes": [
        {"origin": "mars", "sent": 0, "limits": ["no_export_stock", "no_window", "protected_cash"]},
        {"origin": "moon", "sent": 0, "limits": ["covered"]},
    ]}
    assert "не подтверждение приёмки" in situation.lines(snapshot)[-1]
    assert "причина" not in repr(situation.lines(snapshot))
    assert situation.capture(m, {"mars": {"shortage": 4, "available": 4, "slot_lots": 4,
                                        "purchasable": 4, "possible": 4}}, 10,
                             [{"origin": "mars", "destination": "belt", "cargo": "food", "qty": 1}]
                             )["lanes"][0] == {"origin": "mars", "sent": 1, "limits": ["not_allocated"]}


def test_real_shortage_window_shared_with_news_and_gm(game, monkeypatch):
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    api, client, s, _ = standard(game)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    m["opening"]["belt_food"] = m["stock"]["belt_food"] = 0
    m["cfg"]["closures"].append(["ROUTE-MC", 115, 145])
    step(e, 120)
    local(e, "deck")
    data = client.get("/api/world").get_json()
    window = data["solar_trade"]["food_window"]
    mars = next(x for x in window["lanes"] if x["origin"] == "mars")
    assert "no_window" in mars["limits"] and mars["sent"] == 0 and window["day"] == 120
    line = next(x for x in data["solar_trade"]["food_window_lines"] if "Марс:" in x)
    assert line in repr(data["solar_news"])
    assert line in e._build_system_prompt("Проверяю поставки")
    assert "purchasable" not in repr(window) and trade.ESCROW not in repr(window)
    assert ledger.reconcile(j)
    assert client.post("/api/save", json={"slot_name": "food-window"}).get_json()["success"]
    assert client.post("/api/load", json={"slot_name": "food-window"}).get_json()["success"]
    assert client.get("/api/world").get_json()["solar_trade"]["food_window"] == window
    local(e, "farm")
    assert "food_window" not in client.get("/api/world").get_json()["solar_trade"]


def test_reporting_does_not_change_allocation_or_money(game, monkeypatch):
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    api, client, s, _ = standard(game)
    s.solar_exchange["opening"]["belt_food"] = s.solar_exchange["stock"]["belt_food"] = 0
    assert client.post("/api/save", json={"slot_name":"before-shortage"}).get_json()["success"]
    def finish():
        step(api.engine, 300)
        state = api.engine.state
        m = state.solar_exchange
        return deepcopy((m["stock"], m["orders"], m["totals"], state.economic_ledger))
    observed = finish()
    assert client.post("/api/load", json={"slot_name":"before-shortage"}).get_json()["success"]
    monkeypatch.setattr(situation, "inbound_food", lambda _lane: False)
    assert finish() == observed


def test_optional_175_year_supply_boundary(game, monkeypatch):
    from os import getenv
    import pytest
    if getenv("NEXUS_SHORTAGE_SOAK") != "175":
        pytest.skip("set NEXUS_SHORTAGE_SOAK=175 for early and late shortage diagnostics")
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    api, _, s, _ = standard(game)
    m = s.solar_exchange
    years = 0
    for end, expected in ((75, (0, 1)), (100, (0, 33)), (150, (1016, 483)), (175, (11960, 5955))):
        step(api.engine, (end - years) * 365)
        years = end
        actual = tuple(m["totals"].get(f"unfed_{node}", 0) for node in ("mars", "belt"))
        assert actual == expected
        print("FOOD WINDOW", end, actual, m["totals"]["made_mars_food"], len(s.economic_ledger["entries"]), flush=True)
    assert m["stock"]["earth_parts"] == m["stock"]["mars_parts"] == 0
    assert m["mars_material_recovery"]["rejects"] == 2
    buyer = m["cfg"]["operating_accounts"]["mars"]
    assert ledger.balance(s.economic_ledger, buyer) > m["cfg"]["production"]["mars_crop_operating_cost"]
    window = next(r["ceres_food_window"] for r in reversed(m["reports"]) if "ceres_food_window" in r)
    mars = next(x for x in window["lanes"] if x["origin"] == "mars")
    assert "no_export_stock" in mars["limits"]
    assert window["next_scheduled_arrival"] is None
