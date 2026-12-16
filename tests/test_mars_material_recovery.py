"""White Garden salvages counted rejects, on time and at the buyer's expense."""

import os
from copy import deepcopy

import pytest

from src.systems import economic_ledger as ledger, mars_material_recovery as materials, solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step

PILOT = "NEXUS_MARS_MATERIAL_RECOVERY_PILOT"


def test_real_discarded_housings_start_paid_work_then_yield_one_part(game, monkeypatch):
    monkeypatch.setenv(PILOT, "1")
    api, client, s, _ = standard(game)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    m["cfg"]["closures"].extend([["ROUTE-MC", 0, 800], ["ROUTE-EM", 0, 800]])
    state = m[materials.KEY]
    assert state == {"rejects":0, "started":0, "certified":0, "due":None}
    assert j["accounts"][materials.SHOP]["opening"] == 0
    step(e, 370)
    assert state["started"] == 0 and state["rejects"] >= 3
    step(e, 20)
    assert m["totals"]["used_mars_parts"] == 10
    assert m["totals"]["recovered_mars_scrap"] == 5
    assert m["stock"]["mars_parts"] == 0
    assert state["rejects"] == 2 and state["started"] == 1 and state["certified"] == 0
    spec = m["cfg"][materials.KEY]
    assert ledger.balance(j, materials.SHOP) == spec["cost"] == 4090
    local(e, "farm")
    world = client.get("/api/world").get_json()
    assert world["solar_trade"]["material_recovery"]["inspection_day"] == state["due"] - m["epoch"]
    assert "готового узла ещё нет" in repr(world["solar_news"])
    assert materials.SHOP not in repr(world)
    assert "узел пока не принят" in repr(trade.prompt(s))
    assert client.post("/api/save", json={"slot_name":"paid-materials"}).get_json()["success"]
    prior_food = m["totals"]["made_mars_food"]
    step(e, 30)
    assert state["certified"] == 1 and state["started"] == 2
    assert m["totals"]["used_mars_parts"] == 11  # repaired part used for a real crop
    assert m["totals"]["made_mars_food"] > prior_food
    assert state["rejects"] == 0 and state["due"] is not None
    assert ledger.balance(j, materials.SHOP) == 2 * spec["cost"]  # one fee for each distinct batch
    assert "испытания пройдены" in repr(client.get("/api/world").get_json()["solar_news"])
    settled = deepcopy((m,j))
    assert client.post("/api/load", json={"slot_name":"paid-materials"}).get_json()["success"]
    step(e, 10)
    step(e, 20)
    assert (e.state.solar_exchange,e.state.economic_ledger) == settled


def test_no_second_booking_when_earlier_cargo_or_cash_shortfall(game, monkeypatch):
    monkeypatch.setenv(PILOT, "1")
    _, _, s, _ = standard(game)
    m, j = s.solar_exchange, s.economic_ledger
    state = m[materials.KEY]
    m["stock"]["mars_parts"], state["rejects"] = 0, 3
    day = m["epoch"] + 120
    m["orders"] = [{"destination":"mars","cargo":"parts","due":day + m["cfg"]["cycle_days"]}]
    assert not materials.start(s,m,day,trade.moment(day))
    m["orders"] = []
    m["cfg"]["mars_reclaim"] = {"cost":2390}
    m["stock"]["mars_scrap"] = 1
    assert not materials.start(s,m,day,trade.moment(day))  # existing cheaper line
    m["stock"]["mars_scrap"] = 0
    payer = m["cfg"]["operating_accounts"]["mars"]
    ledger.open_account(j, "fixture:commitment", 0, "Тестовый счёт предыдущих расходов")
    floor = m["cfg"]["production"]["mars_crop_operating_cost"] + m["cfg"]["maintenance"]["ROUTE-EM"]["service_cost"]
    budget = m["cfg"][materials.KEY]["cost"] + floor - 1
    ledger.transfer(j, "fixture:spent", payer, "fixture:commitment", ledger.balance(j,payer)-budget,
                    trade.moment(day), "Ранее оплаченные обязательства", "fixture")
    assert not materials.start(s,m,day,trade.moment(day))
    assert state["rejects"] == 3 and state["due"] is None and ledger.balance(j,materials.SHOP) == 0


def test_opt_in_does_not_credit_old_saves(game, monkeypatch):
    monkeypatch.delenv(PILOT, raising=False)
    api, client, s, _ = standard(game)
    assert materials.KEY not in s.solar_exchange
    assert client.post("/api/save", json={"slot_name":"old-materials"}).get_json()["success"]
    monkeypatch.setenv(PILOT, "1")
    assert client.post("/api/load", json={"slot_name":"old-materials"}).get_json()["success"]
    assert materials.KEY not in api.engine.state.solar_exchange


def test_optional_matched_material_replay(game, monkeypatch):
    if os.getenv("NEXUS_MATERIAL_SOAK") != "175":
        pytest.skip("set NEXUS_MATERIAL_SOAK=175 for the matched replay")
    for label in ("AGROLUNA", "MARS_RECLAIM", "EARTH_SPARES", "MARS_WATER_RECOVERY"):
        monkeypatch.setenv(f"NEXUS_{label}_PILOT", "1")
    results = {}
    for enabled in (False, True):
        monkeypatch.setenv(PILOT, "1" if enabled else "0")
        api, _, s, _ = standard(game)
        e, m = api.engine, s.solar_exchange
        for y0, y1 in ((0, 80), (80, 100), (100, 150), (150, 175)):
            step(e, (y1-y0)*365)
            results[enabled,y1] = deepcopy(m["totals"])
            print("COMPARE",enabled,y1,{k:m["totals"].get(k,0) for k in
                  ("made_mars_food","unfed_mars","unfed_belt","received_earth_spares","remade_mars_parts")},
                  m["stock"]["earth_parts"], len(s.economic_ledger["entries"]),
                  m.get(materials.KEY), ledger.balance(s.economic_ledger,m["cfg"]["operating_accounts"]["mars"]),
                  flush=True)
        if enabled:
            assert m[materials.KEY]["certified"] > 0
    for key in ("made_mars_food", "unfed_mars", "unfed_belt"):
        assert results[False,80][key] == results[True,80][key]
    for year in (100, 150, 175):
        old, new = results[False,year], results[True,year]
        assert new["made_mars_food"] > old["made_mars_food"]
        assert new["unfed_mars"] < old["unfed_mars"]
        assert new["unfed_belt"] < old["unfed_belt"]
    assert results[True,175]["unfed_mars"] > results[True,150]["unfed_mars"]
