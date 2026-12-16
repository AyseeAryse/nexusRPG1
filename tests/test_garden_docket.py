"""A report-driven choice in existing play, not a scripted source of cargo."""
from copy import deepcopy

from src.systems import citylife, earth_spares, garden_docket, solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def setup_case(game, monkeypatch, extra_food=160):
    monkeypatch.setenv("NEXUS_EARTH_SPARES_PILOT", "1")
    api,client,s,_=standard(game)
    e=api.engine
    m=s.solar_exchange
    m["opening"]["mars_parts"]=m["stock"]["mars_parts"]=0
    m["opening"]["mars_food"]=m["stock"]["mars_food"]=extra_food
    m["cfg"]["closures"].extend([["ROUTE-MC",0,900],["ROUTE-EM",0,150]])
    step(e,120)
    local(e,"farm")
    m=s.solar_exchange
    review=m[garden_docket.KEY]["review"]
    assert review["status"]=="open"
    assert m[garden_docket.KEY]["last"]["reason"]=="window_closed"
    return api,client,e,s,m,review


def sponsor(e,s):
    zone=e.streets[tuple(s.current_location.get(k) for k in citylife.GEO)]
    citizen=citylife.citizen(s,zone,0,0)
    s.npc_registry.register(citizen)
    s.npc_registry.npcs[citizen["name"]]["trust"]=2


def earth_order(m):
    return next(row for row in m["orders"] if row.get("earth_spares"))


def test_sponsored_procurement_changes_only_one_funded_future_order(game,monkeypatch):
    api,client,e,s,m,review=setup_case(game,monkeypatch)
    command=garden_docket.PREFIX+str(review["id"])
    assert not client.get("/api/world").get_json()["garden_proposals"]
    assert "error" in client.post("/api/action",json={"action":command}).get_json()
    sponsor(e,s)
    s.character["age"]=16
    assert "error" in client.post("/api/action",json={"action":command}).get_json()
    s.character["age"]=27
    local(e,"ind")
    assert "error" in client.post("/api/action",json={"action":command}).get_json()
    local(e,"farm")
    world=client.get("/api/world").get_json()
    assert world["garden_proposals"][0]["action"]==command
    assert "окна" in world["solar_trade"]["garden_docket"]["reason"]
    assert "нет" in world["solar_trade"]["garden_docket"]["reason"].lower()
    assert client.post("/api/save",json={"slot_name":"open-docket"}).get_json()["success"]
    step(e,30)
    normal=deepcopy(earth_order(m))
    assert (normal["qty"],normal["value"])==(2,12400)
    assert client.post("/api/load",json={"slot_name":"open-docket"}).get_json()["success"]
    s=e.state; m=s.solar_exchange
    funds=deepcopy(s.economic_ledger)
    orders=deepcopy(m["orders"])
    assert "зарегистрировала" in client.post("/api/action/stream",json={"action":command}).get_json()["narrative"]
    assert m[garden_docket.KEY]["review"]["status"]=="filed"
    assert s.economic_ledger==funds and m["orders"]==orders
    assert "error" in client.post("/api/action",json={"action":command}).get_json()
    assert client.post("/api/save",json={"slot_name":"filed-docket"}).get_json()["success"]
    step(e,30)
    order=earth_order(m)
    assert (order["qty"],order["value"])==(1,6200)
    assert order["id"]==normal["id"] and order["due"]==normal["due"] and order["freight"]==normal["freight"]
    assert m[garden_docket.KEY]["review"]["status"]=="accepted"
    assert m["stock"]["earth_parts"]==35
    assert "ограничила одну отправку" in e._build_system_prompt("Как прошёл разбор закупки?")
    assert any("ограничила одну отправку" in item["text"] for item in client.get("/api/world").get_json()["solar_news"])
    final=deepcopy((m,s.economic_ledger))
    assert client.post("/api/load",json={"slot_name":"filed-docket"}).get_json()["success"]
    step(e,12); step(e,18)
    assert (e.state.solar_exchange,e.state.economic_ledger)==final
    # Future purchases are normal after the single constrained contract.
    step(e,130)
    s=e.state
    accepted_refs=[k for k,v in s.economic_ledger["entries"].items()
                   if v["payee"]==earth_spares.SELLER and k.endswith(":value")]
    assert any(s.economic_ledger["entries"][ref]["amount"]==12400 for ref in accepted_refs)


def test_assembly_rejects_staging_when_people_need_both_parts(game,monkeypatch):
    _,client,e,s,m,review=setup_case(game,monkeypatch,extra_food=50)
    sponsor(e,s)
    command=garden_docket.PREFIX+str(review["id"])
    assert "зарегистрировала" in client.post("/api/action",json={"action":command}).get_json()["narrative"]
    step(e,30)
    assert m[garden_docket.KEY]["review"]["status"]=="declined"
    assert earth_order(m)["qty"]==2
    assert "продовольственного запаса" in e._build_system_prompt("Решение совета")


def test_closed_docket_expires_without_ghost_cash_or_delay(game,monkeypatch):
    _,client,e,s,m,review=setup_case(game,monkeypatch)
    sponsor(e,s)
    m["cfg"]["closures"][1]=["ROUTE-EM",0,270]
    old=garden_docket.PREFIX+str(review["id"])
    assert "зарегистрировала" in client.post("/api/action",json={"action":old}).get_json()["narrative"]
    step(e,120)
    assert m[garden_docket.KEY]["review"]["status"]=="expired"
    assert m["stock"]["earth_parts"]==36
    assert "error" in client.post("/api/action",json={"action":old}).get_json()
    step(e,30)
    assert earth_order(m)["qty"]==2
    assert m[garden_docket.KEY]["review"]["id"]!=review["id"]


def test_docket_says_why_cash_does_not_cover_offer(game,monkeypatch):
    from src.systems import economic_ledger as ledger
    _,client,e,s,m,_=setup_case(game,monkeypatch)
    j=s.economic_ledger
    acct=m["cfg"]["operating_accounts"]["mars"]
    ledger.open_account(j,"test:prior-outgoing",0,"Previously paid reservation")
    ledger.transfer(j,"fixture:withdrawal",acct,"test:prior-outgoing",
                    ledger.balance(j,acct)-4998,e._campaign_minute(),"Actual earlier costs","fixture")
    step(e,30)
    record=client.get("/api/world").get_json()["solar_trade"]["garden_docket"]
    assert "сметы не хватает" in record["reason"]
    assert "4998" not in repr(record)
    assert m["stock"]["earth_parts"]==36 and not m["totals"].get("sent_earth_parts")


def test_proposal_cannot_rewrite_first_order_already_in_transit(game,monkeypatch):
    _,client,e,s,m,review=setup_case(game,monkeypatch,extra_food=230)
    sponsor(e,s)
    step(e,30)
    first=deepcopy(earth_order(m))
    funds=deepcopy(s.economic_ledger)
    assert first["qty"]==2
    command=garden_docket.PREFIX+str(review["id"])
    assert "зарегистрировала" in client.post("/api/action",json={"action":command}).get_json()["narrative"]
    assert earth_order(m)==first and s.economic_ledger==funds
    step(e,60)
    assert m["totals"]["received_earth_spares"]==2
    assert s.economic_ledger["entries"][first["id"]+":value"]["amount"]==12400
    assert m[garden_docket.KEY]["review"]["status"]=="filed"
