from copy import deepcopy
import os

import pytest
from src.systems import ceres_food as food, ceres_nutrients as supplies, ceres_water_loop as water, economy_audit
from tests.test_ceres_local_food import setup_liners
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import step


def review_water(game,monkeypatch):
    monkeypatch.setenv(water.FLAG,"1")
    api,client,s=setup_liners(game,monkeypatch)
    m=s.solar_exchange
    m["cfg"][water.KEY].update(trigger=2200,min_batch=4,min_output=12)
    m["cfg"][food.KEY]["lots_per_liner"] = 8  # compressed cargo schedule in the review fixture
    return api,client,s


def test_water_paid_from_used_volume_and_accepted_once(game,monkeypatch):
    api,client,s=review_water(game,monkeypatch)
    e,m,j=api.engine,s.solar_exchange,s.economic_ledger
    x=m[water.KEY]
    assert x["tank"] == 0
    for _ in range(70):
        step(e,30)
        if x["pending"]:
            break
    assert x["installed"] is not None and x["pending"] and x["accepted"] == 0, (x,food.proved_liners(m),m[food.KEY])
    assert m["totals"]["st07_used_liners"] == 2 and not m["totals"].get("st07_fitted_parts")
    assert food.proved_liners(m) >= 3
    assert j["entries"][water.PREFIX+"fit"]["amount"] == 16800
    qty=x["pending"]["qty"]
    day=x["pending"]["started"]
    assert j["entries"][f"{water.PREFIX}treat:{day}:{qty}"]["amount"] == 960
    assert e.save_game("water-in-test")["success"]
    step(e,30)
    assert x["accepted"] == qty
    msg=client.get("/api/world").get_json()["solar_trade"][water.KEY]
    assert "возвратная вода принята" in msg["line"]
    final=deepcopy((m,j))
    monkeypatch.setenv(water.FLAG,"0")
    assert e.load_game("water-in-test")["success"]
    step(e,10);step(e,20)
    assert (e.state.solar_exchange,e.state.economic_ledger) == final
    e.state.solar_exchange[water.KEY]["tank"]+=1
    assert not economy_audit.inspect(e.state)["checks"][water.KEY]


def test_old_save_never_gains_water_loop_on_load(game,monkeypatch):
    monkeypatch.setenv(water.FLAG,"0")
    api,_,s=setup_liners(game,monkeypatch)
    assert water.KEY not in s.solar_exchange
    assert api.engine.save_game("old-water")["success"]
    monkeypatch.setenv(water.FLAG,"1")
    assert api.engine.load_game("old-water")["success"]
    step(api.engine,390)
    assert water.KEY not in api.engine.state.solar_exchange


def test_optional_225_water_pair(game,monkeypatch):
    if os.environ.get("NEXUS_WATER_LOOP_SOAK") != "225":
        pytest.skip("set NEXUS_WATER_LOOP_SOAK=225 for paired same-seed trial")
    for k,v in (("NEXUS_ECONOMY_PRESET","solar-living-2387"),(food.FLAG,"1"),
                (food.LINER_FLAG,"1"),(supplies.FLAG,"1")):
        monkeypatch.setenv(k,v)
    results={}
    for flag in ("0","1"):
        monkeypatch.setenv(water.FLAG,flag)
        api,_,s,_=standard(game)
        for a,b in ((0,95),(95,175),(175,225)):
            step(api.engine,(b-a)*365)
            m=s.solar_exchange
            t=m["totals"]
            print("WATER",flag,b,m.get(water.KEY),food.public(m),
                  {k:t.get(k,0) for k in ("unfed_belt","unfed_mars","tracked_repairs")},
                  s.orbit["used"],len(s.economic_ledger["entries"]),flush=True)
        results[flag]=(dict(t),s.orbit["used"])
    base,earth=results["0"]
    pilot,earth_pilot=results["1"]
    assert pilot["unfed_belt"] < base["unfed_belt"]
    assert pilot["unfed_mars"] <= base["unfed_mars"]
    assert pilot["tracked_repairs"] >= base["tracked_repairs"]
    assert earth_pilot>=earth
