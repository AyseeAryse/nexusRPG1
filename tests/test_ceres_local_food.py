from copy import deepcopy

import pytest
from src.systems import ceres_food as food, economic_ledger as ledger, economy_audit, solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local,step


def setup_trial(game, monkeypatch):
    monkeypatch.setenv(food.FLAG,"1")
    api,client,s,_ = standard(game)
    m = s.solar_exchange
    for k,v in {"belt_ore":0,"belt_parts":10,"belt_food":138,"belt_scrap":0}.items():
        m["stock"][k] = m["opening"][k] = v
    m["cfg"]["closures"] = [[r,0,810] for r in m["cfg"]["route_capacity"]]
    local(api.engine,"deck")
    return api,client,s


def test_paid_independent_food_accepted_after_qualified_site_and_reload(game,monkeypatch):
    api,client,s = setup_trial(game,monkeypatch)
    e,m,j = api.engine,s.solar_exchange,s.economic_ledger
    case = m[food.KEY]
    step(e,120)
    assert case["phase"] == "survey" and case["water"] == 0
    assert j["entries"][food.PREFIX+"survey"]["amount"] == 38400
    assert e.save_game("st07-survey")["success"]
    step(e,90)
    assert case["phase"] == "proved" and case["proved"] >= 180
    assert food.PREFIX+"fit" not in j["entries"]
    step(e,90)
    assert case["phase"] == "ready" and case["nutrients"] > 0
    assert m["totals"]["st07_fitted_parts"] == 2
    assert j["entries"][food.PREFIX+"fit"]["amount"] == 60000
    assert not m["totals"].get("made_belt_local_food")
    step(e,150)
    assert m["totals"]["made_belt_local_food"] > 0
    assert not m["totals"].get("received_belt_food")
    assert "принято и оплачено местных партий" in repr(client.get("/api/world").get_json()["solar_news"])
    end = deepcopy((m,j))
    monkeypatch.setenv(food.FLAG,"0")
    assert e.load_game("st07-survey")["success"]
    step(e,120); step(e,210)
    assert (e.state.solar_exchange,e.state.economic_ledger) == end


def test_dry_survey_stops_and_pilot_does_not_migrate_into_old_save(game,monkeypatch):
    api,_,s = setup_trial(game,monkeypatch)
    e,m = api.engine,s.solar_exchange
    cfg = m["cfg"][food.KEY]
    cfg["minimum_water"] = cfg["water_span"]
    step(e,450)
    assert m[food.KEY]["phase"] == "dry" and m[food.KEY]["water"] == 0
    assert [k for k in s.economic_ledger["entries"] if k.startswith(food.PREFIX)] == [food.PREFIX+"survey"]
    monkeypatch.setenv(food.FLAG,"0")
    api,_,s,_ = standard(game)
    assert food.KEY not in s.solar_exchange and food.SERVICE not in s.economic_ledger["accounts"]
    assert api.engine.save_game("st07-disabled")["success"]
    monkeypatch.setenv(food.FLAG,"1")
    assert api.engine.load_game("st07-disabled")["success"]
    step(api.engine,450)
    assert food.KEY not in api.engine.state.solar_exchange


def test_zero_free_money_cannot_start_survey(game,monkeypatch):
    api,_,s = setup_trial(game,monkeypatch)
    m,j = s.solar_exchange,s.economic_ledger
    ledger.open_account(j,"fixture:prior_obligations",0,"Already paid operating obligations")
    ledger.transfer(j,"fixture:spent",food.payer(m),"fixture:prior_obligations",
                    ledger.balance(j,food.payer(m)),trade.moment(m["epoch"]),
                    "Funded earlier operating obligations","fixture")
    assert food.procure(s,m,m["epoch"]+120,trade.moment(m["epoch"]+120),trade.amount) is None
    assert m[food.KEY]["phase"] == "candidate"
    assert economy_audit.inspect(s)["checks"][food.KEY]


def test_optional_225_year_route_independence(game,monkeypatch):
    import os
    if os.environ.get("NEXUS_CERES_LOCAL_FOOD_SOAK") != "225":
        pytest.skip("set NEXUS_CERES_LOCAL_FOOD_SOAK=225 for the paired test")
    monkeypatch.setenv("NEXUS_ECONOMY_PRESET","solar-living-2387")
    results = {}
    for flag in ("0","1"):
        monkeypatch.setenv(food.FLAG,flag)
        api,_,s,_ = standard(game)
        for a,b in ((0,95),(95,175),(175,225)):
            step(api.engine,(b-a)*365)
            m=s.solar_exchange
            print("ST07",flag,b,food.public(m),{k:m["totals"].get(k,0) for k in
                  ("unfed_belt","unfed_mars","made_belt_local_food","eaten_belt_food","made_belt_parts",
                   "made_mars_food","received_belt_food","tracked_repairs")},
                  m.get(food.KEY),len(s.economic_ledger["entries"]),flush=True)
        results[flag] = dict(m["totals"])
    if os.environ.get(food.LINER_FLAG) == "1":
        assert results["1"]["st07_used_liners"] == 2
        assert not results["1"].get("st07_fitted_parts")
        assert results["1"]["made_belt_local_food"] > 0
        assert results["1"]["unfed_belt"] < results["0"]["unfed_belt"]
        assert results["1"]["unfed_mars"] <= results["0"]["unfed_mars"]


def setup_liners(game,monkeypatch):
    monkeypatch.setenv(food.LINER_FLAG,"1")
    api,client,s = setup_trial(game,monkeypatch)
    e,m = api.engine,s.solar_exchange
    m["opening"]["belt_food"] = m["stock"]["belt_food"] = 540
    m["cfg"]["closures"] = [["ROUTE-MC",0,1800]]
    m["opening"]["moon_parts"] = m["stock"]["moon_parts"] = 0
    m["cfg"][food.KEY]["lots_per_liner"] = 12  # short review scenario, production policy remains 24
    return api,client,s


def test_only_accepted_ore_shipments_can_supply_frames(game,monkeypatch):
    from src.systems import mineral_market as minerals

    api,client,s = setup_liners(game,monkeypatch)
    e,m = api.engine,s.solar_exchange
    c = m[food.KEY]
    assert food.proved_liners(m) == 0
    step(e,120)
    assert c["phase"] == "survey"
    assert food.proved_liners(m) == 0
    assert any(m[minerals.KEY]["orders"])
    for _ in range(55):
        step(e,30)
        if c["phase"] == "fitting":
            break
    assert c["phase"] == "fitting", (food.proved_liners(m), m[minerals.KEY]["sites"], ledger.balance(s.economic_ledger,food.payer(m)))
    assert food.proved_liners(m) >= 2
    assert m["totals"]["st07_used_liners"] == 2
    assert not m["totals"].get("st07_fitted_parts")
    assert "Ремонтные лоты не забирали" in repr(client.get("/api/world").get_json()["solar_news"])
    assert e.save_game("ore-frames")["success"]
    step(e,150)
    expect = deepcopy((m,s.economic_ledger))
    assert e.load_game("ore-frames")["success"]
    step(e,60); step(e,90)
    assert (e.state.solar_exchange,e.state.economic_ledger) == expect
    e.state.solar_exchange["totals"]["st07_used_liners"] += 1
    assert not economy_audit.inspect(e.state)["checks"][food.KEY]
