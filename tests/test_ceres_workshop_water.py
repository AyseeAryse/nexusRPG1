import os
from copy import deepcopy

import pytest
from src.systems import (ceres_food as food, ceres_nutrients as supplies,
                         ceres_ration_cofinance as cofinance, ceres_water_loop as water,
                         economic_ledger as ledger, economy_audit, freight_dividend)
from tests.test_ceres_water_loop import review_water
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import step


def review_workshop_water(game,monkeypatch):
    for flag in (supplies.FLAG, cofinance.FLAG, cofinance.FREIGHT_FLAG, cofinance.WATER_FLAG):
        monkeypatch.setenv(flag,"1")
    api,client,s=review_water(game,monkeypatch)
    e,m,j=api.engine,s.solar_exchange,s.economic_ledger
    x,f=m[water.KEY],m[food.KEY]
    p,c=m["cfg"][water.KEY],m["cfg"][food.KEY]
    p["trigger"]=1
    # Pick a short finite water reserve from the actual deterministic seed.
    c["minimum_water"]=100
    c["water_span"]=next(n for n in range(105,400) if 103 <= food.sample(s.id,{**c,"water_span":n}) <= 150)
    for _ in range(120):
        step(e,30)
        if (x["installed"] is not None and x["tank"] >= p["min_batch"]
                and 2 <= f["water"] < c["crop"] and m["belt_unfed"]):
            break
    assert x["installed"] and x["tank"] >= p["min_batch"] and f["water"] < c["crop"], (x,f)
    assert not x["pending"] and not x["accepted"]
    assert f["nutrients"]//2 >= c["crop"]
    p["trigger"]=240
    operator=food.payer(m)
    free=ledger.balance(j,operator)-freight_dividend.protected_cash(m)
    ledger.open_account(j,"QA:held-water-funds",0,"QA-only budget constraint")
    if free>0:
        ledger.transfer(j,"qa:hold-before-water",operator,"QA:held-water-funds",free,
                        m["last_day"]*1440+480,"QA locks free operator cash","qa")
    # Contract pays the real water processor; only accepted later into stock.
    water.procure(s,m,m["last_day"])
    assert x["pending"] and x["pending"]["workshop"]
    return api,client,s


def test_paid_water_needs_certified_acceptance_once(game,monkeypatch):
    api,client,s=review_workshop_water(game,monkeypatch)
    e,m,j=api.engine,s.solar_exchange,s.economic_ledger
    x=m[water.KEY]
    qty=x["pending"]["qty"]
    day=x["pending"]["started"]
    row=j["entries"][f"{water.PREFIX}treat:{day}:{qty}"]
    assert row["payer"] == cofinance.SPONSOR and row["amount"] == 960
    assert m[cofinance.KEY]["water_paid"] == 960
    assert x["accepted"] == 0
    assert client.get("/api/world").get_json()["solar_trade"][water.KEY]["payer"] == "workshop"
    assert e.save_game("funded-next-water")["success"]
    step(e,30)
    assert x["accepted"] == qty and x["last_accepted"]["payer"] == "workshop"
    final=deepcopy((m,j))
    monkeypatch.delenv(cofinance.WATER_FLAG,raising=False)
    assert e.load_game("funded-next-water")["success"]
    step(e,10);step(e,20)
    assert (e.state.solar_exchange,e.state.economic_ledger) == final
    e.state.solar_exchange[cofinance.KEY]["water_paid"] += 1
    assert not economy_audit.inspect(e.state)["checks"][cofinance.KEY]


def test_optional_225_workshop_water_pair(game,monkeypatch):
    if os.environ.get("NEXUS_WORKSHOP_WATER_SOAK") != "225":
        pytest.skip("set NEXUS_WORKSHOP_WATER_SOAK=225 for paired simulation")
    for k,v in (("NEXUS_ECONOMY_PRESET","solar-living-2387"),(food.FLAG,"1"),
                (food.LINER_FLAG,"1"),(supplies.FLAG,"1"),(water.FLAG,"1"),
                (cofinance.FLAG,"1"),(cofinance.FREIGHT_FLAG,"1")):
        monkeypatch.setenv(k,v)
    outcomes={}
    for flag in ("0","1"):
        monkeypatch.setenv(cofinance.WATER_FLAG,flag)
        api,_,s,_=standard(game)
        for a,b in ((0,95),(95,175),(175,225)):
            step(api.engine,(b-a)*365)
            m=s.solar_exchange
            print("WATER_SERVICE",flag,b,m[cofinance.KEY],m[supplies.KEY],m[food.KEY],m[water.KEY],
                  {k:m["totals"].get(k,0) for k in ("unfed_belt","unfed_mars","tracked_repairs")},
                  s.orbit["used"],len(s.economic_ledger["entries"]),flush=True)
        outcomes[flag]=(dict(m["totals"]),s.orbit["used"],m[water.KEY]["accepted"])
    base,earth,reclaimed=outcomes["0"]
    pilot,earth_pilot,reclaimed_pilot=outcomes["1"]
    assert reclaimed_pilot > reclaimed
    assert pilot["unfed_belt"] < base["unfed_belt"]
    assert pilot["unfed_mars"] <= base["unfed_mars"]
    assert pilot["tracked_repairs"] >= base["tracked_repairs"]
    assert earth_pilot >= earth
