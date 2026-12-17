from copy import deepcopy
import os

import pytest
from src.systems import ceres_food as food, ceres_nutrients as supply, economic_ledger as ledger, economy_audit
from tests.test_ceres_local_food import setup_trial
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import step


def review_corridor(game,monkeypatch):
    monkeypatch.setenv(supply.FLAG,"1")
    monkeypatch.setenv(food.LINER_FLAG,"0")
    api,client,s = setup_trial(game,monkeypatch)
    m=s.solar_exchange
    m["cfg"][supply.KEY].update(lot=12,ratio=2)
    j=s.economic_ledger
    ledger.open_account(j,"fixture:private_subscriber",150000,"Paid source for controlled freight review")
    ledger.transfer(j,"fixture:paid-operator","fixture:private_subscriber",food.payer(m),
                    150000,m["epoch"]*1440+480,"Prior contract accepted in fixture","fixture")
    m["cfg"]["closures"] = [["ROUTE-MC",0,1500],["ROUTE-LB",0,450]]
    return api,client,s


def test_two_physical_legs_and_no_double_pay_on_reload(game,monkeypatch):
    api,client,s=review_corridor(game,monkeypatch)
    e,m,j=api.engine,s.solar_exchange,s.economic_ledger
    x=m[supply.KEY]
    for _ in range(96):
        step(e,5)
        if x["order"]:
            break
    o=x["order"]
    assert o and o["phase"] == "earth", (m[food.KEY],m["belt_unfed"],supply.available(s,m),food.can_pay(s,m,3190),s.citylife["corridor_commerce"]["report"])
    ref=o["id"]
    terminal=s.citylife["corridor_commerce"]["reports"][-1]
    assert terminal["nutrient_points"] == 1
    assert terminal["filter_points"]+terminal["food_points"]+terminal["nutrient_points"] <= terminal["capacity"]
    assert not m[food.KEY].get("imported")
    assert j["entries"][ref+":hold"]["amount"] == 3190
    assert api.engine.save_game("first-leg")["success"]
    for _ in range(250):
        step(e,5)
        if x["accepted"]:
            break
    assert x["accepted"] == 12 and m[food.KEY]["imported"] == 12
    assert not m["totals"].get("received_belt_food")
    assert "сухая смесь принята" in client.get("/api/world").get_json()["solar_trade"][supply.KEY]["line"]
    assert j["entries"][ref+":origin"]["amount"] == 960
    assert j["entries"][ref+":first"]["amount"] == 780
    assert j["entries"][ref+":last"]["amount"] == 1450
    assert not j["accounts"][supply.ESCROW]["balance"]
    elapsed=m["last_day"]-o["sent"]
    final=deepcopy((m,j))
    assert e.load_game("first-leg")["success"]
    step(e,elapsed)
    assert (e.state.solar_exchange,e.state.economic_ledger) == final
    e.state.solar_exchange[food.KEY]["imported"]+=1
    assert not economy_audit.inspect(e.state)["checks"][supply.KEY]


def test_blocked_second_leg_refunds_only_undelivered_freight(game,monkeypatch):
    api,_,s=review_corridor(game,monkeypatch)
    e,m=api.engine,s.solar_exchange
    m["cfg"]["closures"] = [["ROUTE-MC",0,1500],["ROUTE-LB",0,1500]]
    x=m[supply.KEY]
    for _ in range(200):
        step(e,5)
        if x["expired"]:
            break
    assert x["expired"] == 12, (m[food.KEY],m["belt_unfed"],supply.available(s,m),food.can_pay(s,m,3190),s.citylife["corridor_commerce"]["report"])
    entries=s.economic_ledger["entries"]
    ref=next(k.removesuffix(":refund") for k in entries if k.startswith(supply.PREFIX) and k.endswith(":refund"))
    assert entries[ref+":refund"]["amount"] == 1450
    assert ref+":last" not in entries and not x["accepted"]
    assert not m[food.KEY].get("imported")
    assert entries[ref+":first"]["amount"] == 780


def test_optional_long_nutrient_freight(game,monkeypatch):
    if os.environ.get("NEXUS_NUTRIENT_CORRIDOR_SOAK") != "225":
        pytest.skip("set NEXUS_NUTRIENT_CORRIDOR_SOAK=225 for the paired comparison")
    for k,v in (("NEXUS_ECONOMY_PRESET","solar-living-2387"),(food.FLAG,"1"),(food.LINER_FLAG,"1")):
        monkeypatch.setenv(k,v)
    outcomes = {}
    for flag in ("0","1"):
        monkeypatch.setenv(supply.FLAG,flag)
        api,_,s,_=standard(game)
        for a,b in ((0,95),(95,175),(175,225)):
            step(api.engine,(b-a)*365)
            m=s.solar_exchange
            print("NUTRIENTS",flag,b,m.get(supply.KEY),food.public(m),
                  {k:m["totals"].get(k,0) for k in ("unfed_belt","unfed_mars","made_belt_parts","tracked_repairs")},
                  len(s.economic_ledger["entries"]),flush=True)
        outcomes[flag] = (dict(m["totals"]),s.orbit["used"], m.get(supply.KEY))
    base, earth_base, _ = outcomes["0"]
    target, earth_target, transfer = outcomes["1"]
    assert transfer["accepted"] > 0
    assert target["unfed_belt"] < base["unfed_belt"]
    assert target["unfed_mars"] <= base["unfed_mars"]
    assert earth_target >= earth_base
    assert target["tracked_repairs"] >= base["tracked_repairs"]
