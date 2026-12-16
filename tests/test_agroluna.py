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


def test_ceres_matches_farm_cash_only_against_a_real_kit_and_a_free_slot(game, monkeypatch):
    from src.systems import economy_audit, freight_dividend

    monkeypatch.setenv("NEXUS_AGROLUNA_PILOT", "1")
    api, client, s, _ = standard(game)
    step(api.engine, 90)
    m, j = s.solar_exchange, s.economic_ledger
    cfg, state = m["cfg"], m[agroluna.KEY]
    day = m["epoch"] + 120
    today = trade.moment(day)
    state["opened"] = day
    m["opening"]["moon_farm_kits"] = m["stock"]["moon_farm_kits"] = 0
    ops = cfg["operating_accounts"]["belt"]
    lane = next(lane for lane in cfg["lanes"] if lane["cargo"] == "farm_kits")
    ledger.open_account(j, "fixture:past_expenses", 0, "Before this test contract")
    floor = 2 * cfg[agroluna.KEY]["cost"]
    farm_before = floor + 3200
    ledger.transfer(j, "fixture:prior", agroluna.FARM, "fixture:past_expenses",
                    ledger.balance(j, agroluna.FARM) - farm_before, today, "Past costs", "fixture")
    assert m["stock"]["belt_parts"] > 2
    original_cap = cfg[agroluna.KEY]["reserve_contract"]["limit"]
    m["belt_unfed"] = 0
    assert trade.shipment_quote(m, s, lane, 1) is None
    m["belt_unfed"] = 6
    assert trade.shipment_quote(m, s, lane, 0) is None
    quote = trade.shipment_quote(m, s, lane, 1)
    assert quote["qty"] == 1
    grant = quote["nf31_match"]
    assert grant == quote["unit_price"] + lane["freight"] - 3200
    cfg[agroluna.KEY]["reserve_contract"]["limit"] = grant - 1
    assert trade.shipment_quote(m, s, lane, 1) is None
    cfg[agroluna.KEY]["reserve_contract"]["limit"] = original_cap
    route = lane["route"]
    m["wear"][route] = cfg["maintenance"][route]["wear_limit"]
    assert trade.shipment_quote(m, s, lane, 1) is None
    m["wear"][route] = 0
    escrow_before, belt_before = ledger.balance(j, trade.ESCROW), ledger.balance(j, ops)
    protected = freight_dividend.protected_cash(m)
    hold_back = belt_before - protected - grant + 1
    assert hold_back >= 1
    ledger.transfer(j, "fixture:belt-deposit", ops, "fixture:past_expenses",
                    hold_back, today, "Existing commitment", "fixture")
    assert trade.shipment_quote(m, s, lane, 1) is None
    ledger.transfer(j, "fixture:belt-credit-cure", "fixture:past_expenses", ops,
                    1, today, "One credit released", "fixture")
    assert trade.shipment_quote(m, s, lane, 1)["nf31_match"] == grant
    if hold_back > 1:
        ledger.transfer(j, "fixture:belt-restored", "fixture:past_expenses", ops,
                        hold_back - 1, today, "Unrelated commitment settled", "fixture")
    parts_before = m["stock"]["belt_parts"]
    order = trade.dispatch(m, s, lane, day, 1)
    ref = order["id"]
    assert state["committed"] == grant
    assert ledger.balance(j, agroluna.FARM) == floor
    assert ledger.balance(j, trade.ESCROW) == escrow_before + grant + 3200
    assert ledger.balance(j, ops) == belt_before - grant
    assert m["stock"]["belt_parts"] == parts_before - 1
    assert not m["stock"]["moon_farm_kits"] and ref + ":value" not in j["entries"]
    assert trade.shipment_quote(m, s, lane, 1) is None
    assert economy_audit.inspect(s)["balanced"]
    public = trade.public_order(order)
    assert public["nf31_match"] == grant
    assert "nf31_funder" not in public
    assert client.post("/api/save", json={"slot_name":"nf31-compact-at-sea"}).get_json()["success"]
    step(api.engine, 179)
    first = deepcopy((api.engine.state.solar_exchange, api.engine.state.economic_ledger))
    assert ref + ":value" not in first[1]["entries"]
    step(api.engine, 1)
    end = deepcopy((api.engine.state.solar_exchange, api.engine.state.economic_ledger))
    entries = end[1]["entries"]
    assert entries[ref + ":value"]["minute"] == trade.moment(order["due"])
    assert entries[ref + ":value"]["amount"] + entries[ref + ":freight"]["amount"] - grant == 3200
    assert end[0]["totals"]["received_moon_farm_kits"] == 1
    assert economy_audit.inspect(api.engine.state)["balanced"]
    assert client.post("/api/load", json={"slot_name":"nf31-compact-at-sea"}).get_json()["success"]
    for days in (20, 80, 80):
        step(api.engine, days)
    assert (api.engine.state.solar_exchange, api.engine.state.economic_ledger) == end
