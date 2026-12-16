"""Do not conjure a new imported part or free cash at the White Garden."""
from copy import deepcopy

from src.systems import economic_ledger as ledger, economy_audit, mars_reclaim, solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def test_held_core_makes_exactly_one_paid_local_part_and_real_harvest(game, monkeypatch):
    monkeypatch.setenv("NEXUS_MARS_RECLAIM_PILOT", "1")
    api, client, s, _ = standard(game)
    e, m = api.engine, s.solar_exchange
    j = s.economic_ledger
    # Isolated patch of actual campaign stocks: one local used core, no inbound freight.
    m["opening"]["mars_parts"] = m["stock"]["mars_parts"] = 0
    m["opening"]["mars_scrap"] = m["stock"]["mars_scrap"] = 1
    m["cfg"]["closures"].append(["ROUTE-MC", 0, 600])
    assert mars_reclaim.exportable(m, 1) == 0
    assert mars_reclaim.exportable(m, 2) == 1
    assert client.post("/api/save", json={"slot_name":"prior-refurbish"}).get_json()["success"]
    step(e, 240)
    before = deepcopy((m, j))
    cost = m["cfg"][mars_reclaim.KEY]["cost"]
    assert cost == 2390
    assert m["totals"]["refurbished_mars_parts"] == 1
    assert m["totals"]["used_mars_parts"] == 1 and m["totals"]["made_mars_food"] > 0
    assert m["stock"]["mars_scrap"] == 0 and m["stock"]["mars_parts"] == 0
    assert not m["totals"].get("sent_mars_scrap", 0)
    assert not m["totals"].get("received_mars_parts", 0)
    assert ledger.balance(j,mars_reclaim.WORKSHOP) == cost
    registry = [r for r in j["entries"].values() if r["payee"] == mars_reclaim.WORKSHOP]
    assert len(registry) == 1 and registry[0]["payer"] == m["cfg"]["operating_accounts"]["mars"]
    assert any(r.get("mars_refurbish_paid") == cost for r in m["reports"])
    local(e,"farm")
    assert any("2390 ₡" in r["text"] for r in client.get("/api/world").get_json()["solar_news"])
    assert "2390 ₡" in e._build_system_prompt("Проверь служебные новости Белого Сада")
    assert client.post("/api/load", json={"slot_name":"prior-refurbish"}).get_json()["success"]
    for block in (125, 55, 60):
        step(e,block)
    assert (e.state.solar_exchange, e.state.economic_ledger) == before


def test_one_credit_short_and_maintenance_have_priority_over_local_refurbish(game, monkeypatch):
    monkeypatch.setenv("NEXUS_MARS_RECLAIM_PILOT", "1")
    api, _, s, _ = standard(game)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    m["opening"]["mars_parts"] = m["stock"]["mars_parts"] = 0
    m["opening"]["mars_scrap"] = m["stock"]["mars_scrap"] = 1
    m["cfg"]["closures"].append(["ROUTE-MC", 0, 600])
    acct = m["cfg"]["operating_accounts"]["mars"]
    t = e._campaign_minute()
    ledger.open_account(j,"test:prior_expenses",0,"Fixture ledger")
    needed = m["cfg"][mars_reclaim.KEY]["cost"] + m["cfg"]["production"]["mars_crop_operating_cost"]
    ledger.transfer(j,"test:prior",acct,"test:prior_expenses",
                    ledger.balance(j,acct)-needed+1,t,"Prior paid cost","test")
    assert not mars_reclaim.refurbish(s,m,m["next_cycle"],t,trade.amount)
    ledger.transfer(j,"test:credit","test:prior_expenses",acct,1,t,"One real credit","test")
    route = next(route for route,rule in m["cfg"]["maintenance"].items() if rule["operator"]=="mars")
    m["wear"][route] = m["cfg"]["maintenance"][route]["wear_limit"]
    assert not mars_reclaim.refurbish(s,m,m["next_cycle"],t,trade.amount)
    assert m["stock"]["mars_scrap"] == 1 and ledger.balance(j,mars_reclaim.WORKSHOP) == 0
    m["wear"][route] = 0
    step(e,120)
    assert m["totals"]["refurbished_mars_parts"] == 1
    assert economy_audit.inspect(s)["balanced"]


def test_experiment_does_not_change_old_campaign(game, monkeypatch):
    monkeypatch.delenv("NEXUS_MARS_RECLAIM_PILOT", raising=False)
    api, client, s, _ = standard(game)
    assert mars_reclaim.KEY not in s.solar_exchange["cfg"]
    assert client.post("/api/save", json={"slot_name":"no-reclaim"}).get_json()["success"]
    monkeypatch.setenv("NEXUS_MARS_RECLAIM_PILOT", "1")
    assert client.post("/api/load", json={"slot_name":"no-reclaim"}).get_json()["success"]
    assert mars_reclaim.KEY not in api.engine.state.solar_exchange["cfg"]
