"""Local recovery must pay, compete for actual scrap, and conserve slots."""
from copy import deepcopy
import os

import pytest

from src.systems import economic_ledger as ledger, lunar_filters as filters, lunar_recovery as recovery
from src.systems import polar_procurement as polar, solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def scenario(game, monkeypatch):
    monkeypatch.setenv(recovery.FLAG, "1")
    api, client, s, _ = standard(game)
    e = api.engine
    step(e, 125)  # Activate the network and accrue real workshop sales.
    w, m = s.citylife[filters.KEY], s.solar_exchange
    # Prior withdrawals are recorded in the QA control snapshot. No payment
    # is granted to the player; the advance built the workshop's real cash.
    w["issued"] += w["stock"]
    w["stock"] = 0
    m["opening"]["moon_parts"] -= m["stock"]["moon_parts"]
    m["stock"]["moon_parts"] = 0
    m["stock"]["moon_scrap"] += 2
    m["opening"]["moon_scrap"] += 2
    m["lunar_service_slots"] = 0
    # Model the unfinished contents of the last opened kit as previously used.
    m["totals"]["tracked_repairs"] = (m["totals"].get("used_moon_parts", 0)
                                      * m["cfg"]["production"]["lunar_repairs_per_part"])
    m["opening"]["belt_scrap"] -= m["stock"]["belt_scrap"]
    m["stock"]["belt_scrap"] = 0
    day = s.citylife["epoch"] + (s.citylife["blocks"] + 1) * 5
    # This test positions the next freight window *after* the civic cutoff.
    m["next_cycle"] = day + 5
    # Another lunar inbound contract is full in this fixture; its booked
    # third slot cannot mask the scrap comparison.
    inbound = next(l for l in m["cfg"]["lanes"] if l["id"] == "belt_to_moon_parts")
    inbound["safety"] = inbound["cycle_demand"] = 0
    m["wear"]["ROUTE-LB"] = 0
    local(e, w["hub"])
    assert ledger.balance(s.economic_ledger, polar.WORKSHOP) >= 1416
    return e, client, day


def test_matched_save_repairs_and_export_compete_for_same_scrap(game, monkeypatch):
    e, client, day = scenario(game, monkeypatch)
    assert e.save_game("recovery-fork")["success"]
    out = {}
    for mode in ("paid", "reload", "control", "bad-exchange", "public-cash-without-workshop"):
        assert e.load_game("recovery-fork")["success"]
        s, m, j = e.state, e.state.solar_exchange, e.state.economic_ledger
        w = s.citylife[filters.KEY]
        if mode == "control":
            m.pop(recovery.KEY)
        if mode == "public-cash-without-workshop":
            m["cfg"][recovery.KEY]["workshop_floor"] = ledger.balance(j, polar.WORKSHOP)
        lane = next(l for l in m["cfg"]["lanes"] if l["id"] == recovery.EXPORT)
        if mode == "bad-exchange":
            lane["unit_price"] = 8000
        cutoff = trade.moment(day)
        e._advance_time(cutoff - e._campaign_minute())
        first = w["reports"][-1]
        if mode in ("paid", "reload"):
            expected = {"scrap_lots":1, "certified_operations":4, "paid":360, "alternative_quote":550}
            assert first.get("lunar_recovery") == expected, (first,m["stock"],m["active"])
            posting = j["entries"][recovery.PREFIX + str(day)]
            assert posting["payer"] == polar.WORKSHOP and posting["payee"] == recovery.SERVICE
            snap = deepcopy((w,m,j))
            # No repeated payment or source consumption at the same cutoff.
            assert recovery.fund(s,m,day,cutoff,3) is None and (w,m,j) == snap
            assert "Сертифицировано ремонтных операций: 4" in repr(client.get("/api/world").get_json()["filter_news"])
        else:
            assert "lunar_recovery" not in first and recovery.PREFIX + str(day) not in j["entries"]
        # Call the exact route quote under the same one-lot/2-slot capacity;
        # then the normal dispatch window consumes the new physical remainder.
        quote = trade.shipment_quote(m,s,lane,2)
        offer = quote["qty"] if quote else 0
        step(e, 5)
        orders = [o for o in m["orders"] if o["id"].startswith("solar:" + recovery.EXPORT + ":")
                  and o["sent"] >= day]
        shipped = sum(o["qty"] for o in orders)
        if orders:
            arrives = max(o["due"] for o in orders)
            step(e, arrives - m["last_day"])
            assert all(o not in m["orders"] for o in orders)
            assert sum(j["entries"][o["id"] + ":value"]["amount"] for o in orders) == shipped * lane["unit_price"]
        out[mode] = (first["issued"], first["repaired"], offer, shipped)
        assert ledger.reconcile(j)
        assert ledger.balance(j, recovery.SERVICE) in (0,360)
    print("L01 RECOVERY PAIRED",out)
    assert out["paid"] == out["reload"]
    assert out["paid"][:2] > out["control"][:2]
    assert out["paid"][2:] == (1,1) and out["control"][2:] == (2,2)
    assert out["bad-exchange"][:2] == out["public-cash-without-workshop"][:2] == out["control"][:2]


def test_last_export_lot_is_reserved_and_old_save_not_reinitialized(game, monkeypatch):
    e, _, day = scenario(game, monkeypatch)
    s, m = e.state, e.state.solar_exchange
    m["opening"]["moon_scrap"] -= m["stock"]["moon_scrap"] - 1
    m["stock"]["moon_scrap"] = 1
    assert recovery.fund(s,m,day,trade.moment(day),3) is None
    assert m["stock"]["moon_scrap"] == 1
    monkeypatch.delenv(recovery.FLAG)
    assert e.save_game("existing-recovery")["success"]
    assert e.load_game("existing-recovery")["success"]
    assert recovery.KEY in e.state.solar_exchange
    api, _, old, _ = standard(game)
    assert recovery.KEY not in old.solar_exchange
    assert api.engine.save_game("no-recovery")["success"]
    monkeypatch.setenv(recovery.FLAG,"1")
    assert api.engine.load_game("no-recovery")["success"]
    assert recovery.KEY not in api.engine.state.solar_exchange


def test_unassisted_replay(game, monkeypatch):
    horizon = os.getenv("NEXUS_LUNAR_RECOVERY_SOAK")
    if horizon not in {"10", "100"}:
        pytest.skip("set NEXUS_LUNAR_RECOVERY_SOAK=10 or 100 for paired unattended replay")
    monkeypatch.setenv("NEXUS_ECONOMY_PRESET","solar-living-2387")
    outcomes = {}
    for on in (False, True):
        monkeypatch.setenv(recovery.FLAG,"1" if on else "0")
        api, _, s, _ = standard(game)
        step(api.engine, int(horizon) * 365)
        m,w = s.solar_exchange,s.citylife[filters.KEY]
        outcomes[on] = {"restored":w["remanufactured"],"issues":w["issued"],
                        "lunar_scrap_sent":m["totals"].get("sent_moon_scrap",0),
                        "ceres_scrap_received":m["totals"].get("received_belt_scrap",0),
                        "recovery_lots":recovery.lots(m),
                        "paid":recovery.paid(m),"journal":len(s.economic_ledger["entries"])}
    print("L01 RECOVERY REPLAY",horizon,outcomes)
    assert outcomes[False]["paid"] == 0
    assert outcomes[True]["paid"] == outcomes[True]["recovery_lots"] * 360
