"""A cash statement is neither a national balance sheet nor a payment promise."""
from copy import deepcopy

from src.systems import ceres_fiscal as fiscal, ceres_royalty_works as civic, ceres_treasury as ceres
from src.systems import economic_ledger as ledger, mineral_market as minerals, solar_exchange as travel
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_public_accounts import bookmap, statement
from tests.test_solar_exchange import local, step


def position(client):
    return bookmap(client)["industrial_charter"]["fiscal_position"]


def test_fiscal_boundary_exact_floor_and_no_receivable_monetization(game):
    api, client, s, _ = standard(game)
    step(api.engine, 120)
    local(api.engine, "deck")
    m, j = s.solar_exchange, s.economic_ledger
    t = ceres.state(m)
    cfg = t["cfg"]
    initial = position(client)
    assert initial["cash_reconciled"] and initial["royalty_reconciled"]
    assert initial["survey_capacity"] == ledger.balance(j, ceres.FUND) - cfg["reserve"] - cfg["common_service"]
    rec = next(iter(m[minerals.KEY]["sites"].values()))
    rec["fee_arrears"] = 987654321
    assert position(client) == initial
    assert "987654321" not in repr(statement(client))
    world = client.get("/api/world").get_json()
    assert "987654321" not in repr(world) and "assessed_site_dues" not in repr(world)
    t["arrears"] = ledger.balance(j, ceres.FUND) + 1
    pos = position(client)
    assert pos["cash_after_payable"] == -1
    assert pos["maintenance_shortfall"] == cfg["common_service"] + 1
    assert pos["survey_capacity"] == pos["civic_capacity"] == 0
    saved = deepcopy((j, s.game_time, t))
    for route in ("/api/action", "/api/action/stream"):
        read = client.post(route, json={"action":"Читаю публичные бюджеты"}).get_json()
        assert "0 ₡ на разведку" in read["narrative"]
    assert (j, s.game_time, t) == saved
    j["accounts"][ceres.FUND]["balance"] += 99999
    wrong = position(client)
    assert not wrong["cash_reconciled"]
    assert wrong["survey_capacity"] is None and wrong["civic_capacity"] is None


def test_actual_mineral_royalty_budget_close_and_reload(game, monkeypatch):
    monkeypatch.setenv("NEXUS_CERES_ROYALTY_WORKS_PILOT", "1")
    api, client, _, _ = standard(game)
    e = api.engine
    m = e.state.solar_exchange
    m["stock"]["belt_ore"] = m["opening"]["belt_ore"] = 9
    local(e, "deck")
    for _ in range(180):
        t = ceres.state(e.state.solar_exchange)
        if t["royalties"] > t[civic.KEY]["cleared"]:
            break
        step(e, 5)
    else:
        raise AssertionError("No royalty landed between fiscal closes in fixture")
    p = position(client)
    assert p["cash_reconciled"] and p["royalty_reconciled"]
    assert p["civic"]["royalties"] > 0
    assert 0 <= p["civic"]["indicative_payment"] <= p["civic"]["maximum"]
    assert client.post("/api/save", json={"slot_name":"fiscal-live"}).get_json()["success"]
    assert client.post("/api/load", json={"slot_name":"fiscal-live"}).get_json()["success"]
    assert position(client) == p
    s = e.state
    t = ceres.state(s.solar_exchange)
    j = s.economic_ledger
    received_id = next(k for k,r in j["entries"].items() if k.endswith(":royalty") and r["payee"] == ceres.FUND)
    received = j["entries"][received_id]["reference"] + ":accepted"
    row = j["entries"][received]
    j["entries"][received] = {**row, "minute": row["minute"] + 1}
    broken = position(client)
    assert broken["cash_reconciled"] and not broken["royalty_reconciled"] and broken["civic"] is None
    j["entries"][received] = row
    assert position(client) == p
    # A close computes from the same rules, without reserving the preview.
    close = t["next_dues"]
    flow = civic.close(s, s.solar_exchange, t, ceres.FUND, close, travel.moment(close))
    assert flow["paid"] == p["civic"]["indicative_payment"]
    assert position(client)["civic"]["indicative_payment"] == 0
    assert ledger.reconcile(j)


def test_capacity_boundary_exact_and_one_unit():
    t = {"arrears":0, "royalties":100, "program":{},
         "cfg":{"reserve":20, "common_service":10, "prospects":[{"id":"p", "survey_cost":50}],
                "royalty_works":{"pct":10}}}
    w = {"cleared":0,"cap":5}
    assert fiscal.liquidity(t, 80)["survey_capacity"] == 50
    for cash, expected in ((79,0),(80,0),(81,1),(99,5)):
        current = fiscal.liquidity(t, cash)
        assert fiscal.civic_preview(t,w,current["civic_capacity"])["indicative_payment"] == expected
    t["arrears"] = 1
    assert fiscal.liquidity(t, 200)["civic_capacity"] == 0
