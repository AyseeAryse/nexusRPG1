"""A fallback inside the actual Earth–Mars route; neither cargo nor money spawn."""
from copy import deepcopy

from src.systems import earth_spares, economic_ledger as ledger, solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def test_limited_earth_spares_arrive_once_and_respect_route_and_real_stocks(game, monkeypatch):
    monkeypatch.setenv("NEXUS_EARTH_SPARES_PILOT", "1")
    api, client, s, _ = standard(game)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    # Explicit two-lot test stock; usual Earth reserve is 36.
    m["opening"]["earth_parts"] = m["stock"]["earth_parts"] = 2
    m["opening"]["mars_parts"] = m["stock"]["mars_parts"] = 0
    m["cfg"]["closures"].extend([["ROUTE-MC",0,600],["ROUTE-EM",0,150]])
    step(e,120)
    assert not any(row.get("earth_spares") for row in m["orders"])
    assert m["stock"]["earth_parts"] == 2
    assert ledger.balance(j, earth_spares.SELLER) == 0
    step(e,30)
    row = next(row for row in m["orders"] if row.get("earth_spares"))
    sent = row["id"]
    assert row["route"] == "ROUTE-EM" and row["due"] - row["sent"] == 60
    assert row["qty"] == 2 and row["value"] == 12400 and row["freight"] == 480
    assert m["stock"]["earth_parts"] == 0 and m["stock"]["mars_parts"] == 0
    assert j["entries"][sent + ":reserve"]["amount"] == 12880
    assert not ledger.balance(j, earth_spares.SELLER)
    assert sum(r["qty"] for r in m["reports"][-1]["sent"] if r["route"] == "ROUTE-EM") <= 10
    assert client.post("/api/save", json={"slot_name":"em-spares-at-sea"}).get_json()["success"]
    step(e,60)
    assert m["totals"]["received_earth_spares"] == 2
    assert j["entries"][sent + ":value"]["minute"] == trade.moment(row["due"])
    assert ledger.balance(j,earth_spares.SELLER) == 12400
    step(e,180)
    final = deepcopy((m,j))
    assert client.post("/api/load", json={"slot_name":"em-spares-at-sea"}).get_json()["success"]
    for days in (25,65,150):
        step(e,days)
    s=e.state
    assert (s.solar_exchange,s.economic_ledger) == final
    assert s.solar_exchange["totals"]["sent_earth_parts"] == 2
    assert s.solar_exchange["totals"]["received_earth_spares"] == 2
    assert ledger.balance(s.economic_ledger,earth_spares.SELLER) == 12400
    local(e,"farm")
    assert client.get("/api/world").get_json()["solar_trade"]["received_earth_spares"] == 2
    assert "принял 2 совместимых узлов" in e._build_system_prompt("Торговая сводка")


def test_primary_order_and_protected_crop_precede_fallback(game, monkeypatch):
    monkeypatch.setenv("NEXUS_EARTH_SPARES_PILOT","1")
    api, _, s, _ = standard(game)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    lane = next(l for l in m["cfg"]["lanes"] if l["id"] == earth_spares.LANE)
    step(e,120)
    assert not trade.shipment_quote(m,s,lane,10)
    m["opening"]["mars_parts"] -= m["stock"]["mars_parts"]
    m["stock"]["mars_parts"] = 0
    # Actual earlier order in normal accounting prevents a competing order.
    primary = next(l for l in m["cfg"]["lanes"] if l["id"] == "belt_to_mars_parts")
    assert trade.dispatch(m,s,primary,m["last_day"],1)["origin"] == "belt"
    assert not trade.shipment_quote(m,s,lane,10)
    office=m["cfg"]["operating_accounts"]["mars"]
    ledger.open_account(j, "fixture:earlier-costs",0,"Earlier operational commitments")
    # Use a clean market simulation for the cash boundary without discarding old orders.
    plain = {**m, "orders":[]}
    floor = earth_spares.terms(plain)[-1]
    needed = floor + lane["unit_price"] + lane["freight"]
    at=e._campaign_minute()
    ledger.transfer(j,"fixture:out",office,"fixture:earlier-costs",
                    ledger.balance(j,office)-needed+1,at,"Costs already paid","fixture")
    assert not trade.shipment_quote(plain,s,lane,10)
    ledger.transfer(j,"fixture:in","fixture:earlier-costs",office,1,at,"One credit released","fixture")
    assert not trade.shipment_quote(plain,s,lane,0)
    assert trade.shipment_quote(plain,s,lane,1)["qty"] == 1


def test_earth_spares_is_opt_in_and_persisted(game,monkeypatch):
    monkeypatch.delenv("NEXUS_EARTH_SPARES_PILOT",raising=False)
    _,client,s,_=standard(game)
    assert earth_spares.KEY not in s.solar_exchange["cfg"]
    assert client.post("/api/save",json={"slot_name":"no-earth-spares"}).get_json()["success"]
    monkeypatch.setenv("NEXUS_EARTH_SPARES_PILOT","1")
    assert client.post("/api/load",json={"slot_name":"no-earth-spares"}).get_json()["success"]
    assert "received_earth_spares" not in (client.get("/api/world").get_json()["solar_trade"] or {})


def test_food_has_priority_in_the_only_earth_mars_slot(game,monkeypatch):
    monkeypatch.setenv("NEXUS_EARTH_SPARES_PILOT","1")
    api,_,s,_=standard(game)
    m=s.solar_exchange
    m["cfg"]["route_capacity"]["ROUTE-EM"]=1
    m["cfg"]["closures"].append(["ROUTE-MC",0,600])
    m["opening"]["mars_parts"]=m["stock"]["mars_parts"]=0
    step(api.engine,120)
    outbound=[r for r in m["reports"][-1]["sent"] if r["route"]=="ROUTE-EM"]
    assert len(outbound)==1 and outbound[0]["cargo"]=="food" and outbound[0]["qty"]==1
    assert m["reports"][-1]["available_after_dispatch"]["ROUTE-EM"]==0
    assert m["stock"]["earth_parts"]==36 and not m["totals"].get("sent_earth_parts")
