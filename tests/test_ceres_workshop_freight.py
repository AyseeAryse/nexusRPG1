import os
from copy import deepcopy

import pytest
from src.systems import (ceres_food as food, ceres_nutrients as supply,
                         ceres_ration_cofinance as cofinance, ceres_water_loop as water,
                         economic_ledger as ledger, freight_dividend)
from tests.test_ceres_water_loop import review_water
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import step


def review_freight(game, monkeypatch):
    for flag in (supply.FLAG, cofinance.FLAG, cofinance.FREIGHT_FLAG):
        monkeypatch.setenv(flag, "1")
    api, client, s = review_water(game, monkeypatch)
    m, j = s.solar_exchange, s.economic_ledger
    e = api.engine
    # Compress the storage tank before any material is collected. The
    # normal draw / collect logic still accounts for every accepted unit.
    m["cfg"][food.KEY]["nutrient_cap"] = 24
    m["cfg"][supply.KEY]["ratio"] = 1000000  # Do not book before the controlled terminal shift.
    for _ in range(120):
        step(e, 30)
        if (m[water.KEY]["installed"] and cofinance.available(s,m) >= 4790
                and m[food.KEY]["nutrients"] < 24 and m["belt_unfed"]):
            break
    x, policy = m[supply.KEY], m["cfg"][supply.KEY]
    # Shorter certified lot in the isolated QA map. The cost is unchanged.
    assert not x["shipped"] and m[water.KEY]["installed"] and cofinance.available(s,m) >= 4790
    policy.update(lot=12, ratio=2)
    assert supply.available(s,m) >= 12
    assert m[food.KEY]["nutrients"] < 24 and m["belt_unfed"], m[food.KEY]
    ledger.open_account(j, "QA:locked-operator-funds", 0, "QA ring fence")
    operator = food.payer(m)
    hold = ledger.balance(j,operator) - freight_dividend.protected_cash(m)
    if hold > 0:
        ledger.transfer(j,"qa:hold-for-freight",operator,"QA:locked-operator-funds",hold,
                        m["last_day"]*1440+480,"Fixture locks free operator cash","qa")
    return api, client, s


@pytest.mark.parametrize("expires",[False,True])
def test_workshop_books_and_recovers_only_unused_freight(game,monkeypatch,expires):
    api, client, s = review_freight(game,monkeypatch)
    m, j, e = s.solar_exchange, s.economic_ledger, api.engine
    x = m[supply.KEY]
    day = m["last_day"]
    terminal = {"day":day,"filter_points":2,"food_points":2,"capacity":4}
    supply.after_terminal(s,day,terminal)
    assert not x["order"]
    terminal["capacity"] = 5
    supply.after_terminal(s,day,terminal)
    o = x["order"]
    assert o and o["workshop"] and o["phase"] == "earth"
    ref = o["id"]
    assert j["entries"][ref+":hold"]["payer"] == cofinance.SPONSOR
    assert j["entries"][ref+":hold"]["amount"] == 3190
    assert not m[food.KEY].get("imported")
    assert client.get("/api/world").get_json()["solar_trade"][supply.KEY]["payer"] == "workshop"
    if expires:
        m["cfg"]["closures"] += [[supply.ROUTE,0,4000]]
    assert e.save_game("workshop-freight")["success"]
    start=m["last_day"]
    for _ in range(135):
        step(e,5)
        if ref+":refund" in j["entries"] or ref+":last" in j["entries"]:
            break
    assert j["entries"][ref+":first"]["amount"] == 780
    assert j["entries"][ref+":origin"]["amount"] == 960
    if expires:
        assert j["entries"][ref+":refund"]["payee"] == cofinance.SPONSOR
        assert j["entries"][ref+":refund"]["amount"] == 1450
        assert m[cofinance.KEY]["freight"]["returned"] == 1450 and not x["accepted"]
    else:
        assert j["entries"][ref+":last"]["amount"] == 1450
        assert x["accepted"] == 12
        assert m[cofinance.KEY]["freight"]["returned"] == 0
    elapsed=m["last_day"]-start
    expected=deepcopy((m,j))
    monkeypatch.delenv(cofinance.FREIGHT_FLAG,raising=False)
    assert e.load_game("workshop-freight")["success"]
    step(e,elapsed)
    assert (e.state.solar_exchange,e.state.economic_ledger) == expected


def test_optional_225_workshop_freight_pair(game,monkeypatch):
    if os.environ.get("NEXUS_WORKSHOP_FREIGHT_SOAK") != "225":
        pytest.skip("set NEXUS_WORKSHOP_FREIGHT_SOAK=225 for paired sim")
    for k,v in (("NEXUS_ECONOMY_PRESET","solar-living-2387"),(food.FLAG,"1"),
                (food.LINER_FLAG,"1"),(supply.FLAG,"1"),(water.FLAG,"1"),(cofinance.FLAG,"1")):
        monkeypatch.setenv(k,v)
    outcomes={}
    for flag in ("0","1"):
        monkeypatch.setenv(cofinance.FREIGHT_FLAG,flag)
        api,_,s,_=standard(game)
        for a,b in ((0,95),(95,175),(175,225)):
            step(api.engine,(b-a)*365)
            m=s.solar_exchange
            print("FREIGHT",flag,b,m[cofinance.KEY],m[supply.KEY],m[food.KEY],m[water.KEY],
                  {k:m["totals"].get(k,0) for k in ("unfed_belt","unfed_mars","tracked_repairs")},
                  s.orbit["used"],len(s.economic_ledger["entries"]),flush=True)
        outcomes[flag]=(dict(m["totals"]), s.orbit["used"],m[supply.KEY]["accepted"])
    base, earth, cargo = outcomes["0"]
    pilot, earth_pilot, cargo_pilot = outcomes["1"]
    assert cargo_pilot > cargo
    assert pilot["unfed_belt"] < base["unfed_belt"]
    assert pilot["unfed_mars"] <= base["unfed_mars"]
    assert pilot["tracked_repairs"] >= base["tracked_repairs"]
    assert earth_pilot >= earth
