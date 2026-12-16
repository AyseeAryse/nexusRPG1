"""Pay for a genuinely separate food source and share the existing freight slots."""

from copy import deepcopy

from src.systems import agroluna, economic_ledger as ledger, solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def test_nf31_uses_cash_kits_and_lunar_floor_before_any_exports(game, monkeypatch):
    monkeypatch.setenv("NEXUS_AGROLUNA_PILOT","1")
    api, client, s, _ = standard(game)
    e = api.engine
    m = s.solar_exchange
    step(e,90)
    # Same physical campaign, initial ore seam essentially mined out.
    target = 20
    m["opening"]["belt_ore"] += target - m["stock"]["belt_ore"]
    m["stock"]["belt_ore"] = target
    m["belt_unfed"] = 6
    m["opening"]["moon_parts"] -= m["stock"]["moon_parts"]
    m["stock"]["moon_parts"] = 0
    for route in ("ROUTE-MC",):
        m["cfg"]["closures"].append([route,120,600])
    assert client.post("/api/save",json={"slot_name":"pre-NF31"}).get_json()["success"]
    step(e,30)
    day = m["epoch"] + 120
    assert m[agroluna.KEY]["opened"] == day
    # Clean separate service payment and farm kit stock; no filter stock debit.
    j = s.economic_ledger
    r = j["entries"][f"solar:nf31-harvest:{day}"]
    assert (r["payer"],r["payee"],r["amount"]) == (agroluna.FARM,agroluna.EXPENSES,1220)
    first_report = m["reports"][-1]
    assert sum(r["qty"] for r in first_report["sent"]
               if r["destination"]=="moon" and r["cargo"]=="parts")==3
    assert not any(r["origin"]=="moon" and r["cargo"]=="food" for r in first_report["sent"])
    assert m["stock"]["moon_farm_kits"]==1 and m["totals"]["eaten_moon_food"]==12
    supply = None
    for _ in range(12):
        step(e,30)
        supply = next((r for r in m["orders"] if r["origin"]=="moon" and r["cargo"]=="food"),None)
        if supply:
            break
    assert supply is not None
    assert supply["due"]-supply["sent"]==150 and 0<supply["slots"]<=3 and supply["qty"]<=supply["slots"]*6
    assert m["stock"]["moon_food"] >= m["cfg"][agroluna.KEY]["home_rations"]
    key = supply["id"]
    assert j["entries"][key+":reserve"]["amount"]==supply["value"]+supply["freight"]
    assert key+":value" not in j["entries"]
    for report in m["reports"]:
        actual = sum(row.get("slots",row["qty"]) for row in report["sent"] if row["route"]=="ROUTE-LB")
        assert actual <= m["cfg"]["route_capacity"]["ROUTE-LB"]
    local(e,"hub")
    assert any("AgroLuna" in r["text"] for r in client.get("/api/world").get_json()["solar_news"])
    assert client.post("/api/save",json={"slot_name":"NF31-at-sea"}).get_json()["success"]
    step(e,150)
    one = deepcopy((s.solar_exchange,s.economic_ledger))
    assert client.post("/api/load",json={"slot_name":"NF31-at-sea"}).get_json()["success"]
    for block in (5,60,85):
        step(e,block)
    s=e.state
    assert (s.solar_exchange,s.economic_ledger)==one
    paid = s.economic_ledger["entries"][key+":value"]
    assert paid["payee"]==agroluna.FARM and paid["amount"]==supply["value"]
    assert paid["minute"]==trade.moment(supply["due"])
    assert s.solar_exchange["totals"]["received_belt_food"]>0


def test_no_parts_or_cash_means_no_lunar_crop(game, monkeypatch):
    monkeypatch.setenv("NEXUS_AGROLUNA_PILOT","1")
    api, _, s, _ = standard(game)
    e=api.engine
    m,j=s.solar_exchange,s.economic_ledger
    m["opening"]["belt_ore"]=m["stock"]["belt_ore"]=30
    m["belt_unfed"]=6
    ledger.open_account(j,"fixture:agro-other-costs",0,"Already paid operational costs")
    ledger.transfer(j,"fixture:agro-past",agroluna.FARM,"fixture:agro-other-costs",
                    ledger.balance(j,agroluna.FARM)-100,e._campaign_minute(),"Existing cash commitments","fixture")
    step(e,120)
    day=m["epoch"]+120
    assert m[agroluna.KEY]["opened"]==day
    assert not m["totals"].get("made_moon_food",0) and m["stock"]["moon_farm_kits"]==2
    assert all(r["origin"]!="moon" or r["cargo"]!="food" for r in m["orders"])
    ledger.transfer(j,"fixture:agro-cure","fixture:agro-other-costs",agroluna.FARM,
                    5000,e._campaign_minute(),"Refunded paid cost","fixture")
    m["opening"]["moon_farm_kits"]=m["stock"]["moon_farm_kits"]=0
    step(e,30)
    assert not m["totals"].get("made_moon_food",0) and m[agroluna.KEY]["charges"]==0
    assert f"solar:nf31-harvest:{day+30}" not in j["entries"]


def test_nf31_is_opt_in_and_saved_profile_does_not_change_on_reload(game, monkeypatch):
    monkeypatch.delenv("NEXUS_AGROLUNA_PILOT",raising=False)
    api, client, s, paths = standard(game)
    assert agroluna.KEY not in s.solar_exchange
    assert client.post("/api/save",json={"slot_name":"nf31-standard"}).get_json()["success"]
    monkeypatch.setenv("NEXUS_AGROLUNA_PILOT","1")
    api.engine = type(api.engine)(**paths)
    assert client.post("/api/load",json={"slot_name":"nf31-standard"}).get_json()["success"]
    assert agroluna.KEY not in api.engine.state.solar_exchange
