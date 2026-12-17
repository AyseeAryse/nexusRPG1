"""An actual paid lunar refit can support food, not create source material."""
from copy import deepcopy

from src.systems import agroluna, agroluna_local as pilot, economic_ledger as ledger, economy_audit
from src.systems import polar_procurement as polar, solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def prepare(game):
    api, client, s, _ = standard(game)
    e = api.engine
    m = s.solar_exchange
    for k, v in {"moon_farm_kits":0, "moon_scrap":3, "moon_parts":24, "belt_food":0,
                 "belt_ore":0, "belt_parts":0}.items():
        m["opening"][k] = m["stock"][k] = v
    m["cfg"]["closures"] = [["ROUTE-MC",0,450], ["ROUTE-LB",0,180]]
    m["belt_unfed"] = 18
    local(e, "hub")
    return api, client, s


def enable(monkeypatch, state=True):
    monkeypatch.setenv("NEXUS_AGROLUNA_PILOT", "1")
    monkeypatch.setenv(pilot.FLAG, "1" if state else "0")


def test_local_refit_survives_save_and_real_food_reaches_ceres(game, monkeypatch):
    enable(monkeypatch)
    api, client, s = prepare(game)
    e, m = api.engine, s.solar_exchange
    step(e, 119)
    assert e.save_game("before-refit")["success"]
    step(e, 1)
    plan = m["cfg"][pilot.KEY]
    progress = pilot.public(m)
    assert progress == {"paid_refits": 1, "fitted": 0, "ready": 0, "scrap_lots": 2, "due": 150}
    assert m["stock"]["moon_scrap"] == plan["export_floor"] and not m["stock"]["moon_farm_kits"]
    assert not m["totals"].get("made_moon_food")
    ref = pilot.PREFIX + str(m["last_day"])
    j = s.economic_ledger
    assert j["entries"][ref+":refit"]["amount"] == plan["cost"] == 900
    assert j["entries"][ref+":material"]["payee"] == polar.MAINTENANCE
    assert j["entries"][ref+":material"]["amount"] == pilot.replacement(m)
    assert "Испытание не раньше дня 150" in repr(client.get("/api/world").get_json()["solar_news"])
    assert e.save_game("during-lunar-test")["success"]
    step(e, 90)
    assert pilot.public(m)["fitted"] == 1
    assert m["totals"]["moon_harvests"] == 2
    assert m["totals"]["made_moon_food"] == 72
    assert m["totals"].get("received_moon_farm_kits",0) == 0
    order = next(o for o in m["orders"] if o["origin"] == "moon" and o["cargo"] == "food")
    assert order["due"] - order["sent"] == 150 and 0 < order["qty"] <= 18
    assert order["id"]+":value" not in j["entries"]
    step(e, order["due"] - m["last_day"])
    end = deepcopy((s.solar_exchange, s.economic_ledger))
    assert j["entries"][order["id"]+":value"]["payee"] == agroluna.FARM
    assert m["totals"]["received_belt_food"] > 0
    assert e.load_game("during-lunar-test")["success"]
    step(e, 30); step(e, order["due"] - e.state.solar_exchange["last_day"])
    assert (e.state.solar_exchange, e.state.economic_ledger) == end
    # Money reconciliation alone cannot validate the purpose of the two legs.
    book = e.state.economic_ledger
    key = ref+":refit"
    book["entries"][key] = {**book["entries"][key], "reference": "wrong-refit"}
    assert ledger.reconcile(book)
    assert not economy_audit.inspect(e.state)["checks"]["nf31_local_refit"]


def test_refit_does_not_raid_repair_parts_or_cash_or_replace_a_booked_kit(game, monkeypatch):
    enable(monkeypatch)
    api, _, s = prepare(game)
    m, j = s.solar_exchange, s.economic_ledger
    m[agroluna.KEY]["opened"] = m["epoch"]
    day = m["epoch"] + 120
    minute = trade.moment(day)
    m["stock"]["moon_scrap"] = 2
    assert pilot.fund(s,m,day,minute) is None
    m["stock"]["moon_scrap"] = 3
    m["stock"]["moon_parts"] = 0
    assert pilot.fund(s,m,day,minute) is None
    m["stock"]["moon_parts"] = 1
    m["orders"].append({"cargo":"farm_kits","destination":"moon","due":day+30})
    assert pilot.fund(s,m,day,minute) is None
    m["orders"].clear()
    cfg = m["cfg"]
    needed = cfg[pilot.KEY]["cost"] + pilot.replacement(m) + 2*cfg[agroluna.KEY]["cost"]
    ledger.open_account(j, "fixture:earlier",0,"Paid operating obligations")
    ledger.transfer(j,"fixture:expense",agroluna.FARM,"fixture:earlier",
                    ledger.balance(j,agroluna.FARM)-needed+1,minute,"Prior bills","fixture")
    before = deepcopy(j)
    assert pilot.fund(s,m,day,minute) is None
    assert j == before
    ledger.transfer(j,"fixture:refund","fixture:earlier",agroluna.FARM,1,minute,"Settled bill","fixture")
    assert pilot.fund(s,m,day,minute)
    assert ledger.balance(j,agroluna.FARM) == 2*cfg[agroluna.KEY]["cost"]
    assert m["stock"]["moon_parts"] == 1 and m["stock"]["moon_scrap"] == 1
    assert pilot.fund(s,m,day,minute) is None


def test_optional_lunar_refit_225_year_pair(game, monkeypatch):
    import os
    import pytest
    if os.environ.get("NEXUS_AGROLUNA_REFIT_SOAK") != "225":
        pytest.skip("set NEXUS_AGROLUNA_REFIT_SOAK=225 to compare stock and scarcity")
    monkeypatch.setenv("NEXUS_ECONOMY_PRESET","solar-living-2387")
    result = {}
    for enabled in (False, True):
        enable(monkeypatch, enabled)
        api, _, s, _ = standard(game)
        for a,b in ((0,100),(100,150),(150,225)):
            step(api.engine,(b-a)*365)
            m = s.solar_exchange
            counters = {k:m["totals"].get(k,0) for k in
                        ("sent_moon_food","received_belt_food","unfed_belt","unfed_mars","tracked_repairs",
                         "made_mars_food","received_moon_farm_kits","sent_moon_scrap")}
            report = (counters, pilot.public(m), {k:m["stock"][k] for k in
                        ("moon_scrap","belt_ore","belt_scrap","mars_parts","moon_farm_kits")})
            result[enabled,b] = report
            print("NF31",enabled,b,report,flush=True)
    assert result[False,225][1] is None and result[True,225][1] is not None


def test_existing_safe_profile_never_gains_the_pilot_from_host_flags(game, monkeypatch):
    enable(monkeypatch, False)
    api, client, s = prepare(game)
    assert pilot.public(s.solar_exchange) is None
    e = api.engine
    assert e.save_game("nf31-before-local-policy")["success"]
    enable(monkeypatch)
    assert client.post("/api/load", json={"slot_name":"nf31-before-local-policy"}).get_json()["success"]
    step(e, 150)
    assert pilot.public(e.state.solar_exchange) is None
    assert pilot.SERVICE not in e.state.economic_ledger["accounts"]


def test_cadence_uses_stock_instead_of_paying_or_wearing_module(game, monkeypatch):
    enable(monkeypatch, False)
    monkeypatch.setenv(agroluna.CADENCE_FLAG, "1")
    api, client, s = prepare(game)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    m["opening"]["moon_food"] = m["stock"]["moon_food"] = 30
    m["opening"]["moon_farm_kits"] = m["stock"]["moon_farm_kits"] = 2
    start_cash = ledger.balance(j, agroluna.FARM)
    local(e, m["cfg"]["districts"]["moon"])
    step(e, 120)
    assert m["reports"][-1]["agroluna"]["stock_hold"]
    assert "Новый цикл не оплачен" in repr(client.get("/api/world").get_json()["solar_news"])
    assert m["stock"]["moon_food"] == 18
    assert m["stock"]["moon_farm_kits"] == 2
    assert ledger.balance(j, agroluna.FARM) == start_cash
    assert e.save_game("stock-cadence")["success"]
    step(e, 30)
    assert m["stock"]["moon_food"] == 42
    assert m[agroluna.KEY]["charges"] == 5
    assert ledger.balance(j, agroluna.FARM) == start_cash - 1220
    expected = deepcopy((m, j))
    monkeypatch.setenv(agroluna.CADENCE_FLAG, "0")
    assert e.load_game("stock-cadence")["success"]
    step(e, 15)
    step(e, 15)
    assert (e.state.solar_exchange, e.state.economic_ledger) == expected


def test_optional_lunar_cadence_pair(game, monkeypatch):
    import os
    import pytest
    if os.environ.get("NEXUS_AGROLUNA_CADENCE_SOAK") != "225":
        pytest.skip("set NEXUS_AGROLUNA_CADENCE_SOAK=225 to price the operating trade-off")
    monkeypatch.setenv("NEXUS_ECONOMY_PRESET","solar-living-2387")
    enable(monkeypatch, False)
    keys = ("unfed_belt","unfed_mars","made_moon_food","eaten_moon_food","moon_harvests",
            "sent_moon_food","sent_moon_scrap","made_mars_food","tracked_repairs",
            "received_moon_farm_kits","received_belt_food")
    for cadence in (False,True):
        monkeypatch.setenv(agroluna.CADENCE_FLAG, str(int(cadence)))
        api, _, s, _ = standard(game)
        for a,b in ((0,95),(95,175),(175,225)):
            step(api.engine,(b-a)*365)
            m = s.solar_exchange
            print("CADENCE",cadence,b,{k:m["totals"].get(k,0) for k in keys},
                  ledger.balance(s.economic_ledger,agroluna.FARM),
                  len(s.economic_ledger["entries"]),flush=True)
