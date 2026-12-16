"""Accepted ore, protected industrial obligations, and real civic labor."""

from copy import deepcopy
import os

import pytest

from src.systems import (ceres_royalty_works as civic, ceres_treasury as ceres,
                         economic_ledger as ledger, mineral_market as minerals,
                         regional_work as region, solar_exchange as trade)
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_public_accounts import statement
from tests.test_solar_exchange import local, step

PILOT = "NEXUS_CERES_ROYALTY_WORKS_PILOT"


def test_receipts_pay_for_actual_shifts_only_through_local_vote(game, monkeypatch):
    monkeypatch.setenv(PILOT, "1")
    api, client, s, _ = standard(game)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    t = ceres.state(m)
    work = t[civic.KEY]
    planet = m["ports"]["belt"]["planet"]
    builder = region.account(planet, "fund")
    m["stock"]["belt_ore"] = m["opening"]["belt_ore"] = 9
    # Both forks start with identical pre-existing obligations in the municipal
    # fund. Changing the royalty allocation does not alter these obligations.
    sink = "fixture:accepted-civic-expenses"
    ledger.open_account(j, sink, 0, "Оплаченные работы до тестового периода")
    ledger.transfer(j, "fixture:civic-expenses", builder, sink, ledger.balance(j, builder) - 24,
                    e._campaign_minute(), "Закрыто по предыдущей смете", "fixture:prior")
    # Isolate this source from the ordinary discretionary port dividend.
    m.pop("freight_dividend", None)
    step(e, 120)
    assert work["paid"] == t["royalties"] == 0
    local(e, "deck")
    for _ in range(140):
        if t["next_dues"] is not None and m["last_day"] + 5 == t["next_dues"] and t["royalties"] >= 72:
            break
        step(e, 5)
    assert m["last_day"] + 5 == t["next_dues"] and t["royalties"] >= 72
    day = t["next_dues"]
    assert work["paid"] == 0
    assert any(k.endswith(":accepted") for k in j["entries"] if k.startswith("solar:mineral:"))
    assert client.post("/api/save", json={"slot_name":"quarter-before-close"}).get_json()["success"]
    initial = statement(client)
    expected = None
    outcomes = {}
    for variant, chunks in (("pilot", (5,)), ("reload", (2,3)), ("control", (5,))):
        assert client.post("/api/load", json={"slot_name":"quarter-before-close"}).get_json()["success"]
        s, m, j = e.state, e.state.solar_exchange, e.state.economic_ledger
        t = ceres.state(m)
        if variant == "control":
            t.pop(civic.KEY)
        for days in chunks:
            step(e, days)
        entry = j["entries"].get(civic.PREFIX + str(day))
        report = statement(client)
        books = {b["id"]:b for b in report["books"]}
        if variant != "control":
            assert entry and entry["payer"] == ceres.FUND and entry["payee"] == builder
            paid = entry["amount"]
            assert paid >= 48 and paid == t[civic.KEY]["last"]["paid"]
            assert books["regional_work"]["interprogram"] == {"received":paid,"paid":0}
            assert books["industrial_charter"]["interprogram"] == {"received":0,"paid":paid}
            assert report["combined"]["balanced"] and all(b["balanced"] for b in books.values())
            assert paid < t["royalties"]
            assert "не оплата смен" in repr(trade.prompt(s))
            assert "это пополнение сметы".casefold() in repr(client.get("/api/world").get_json()["solar_news"]).casefold()
            if expected is not None:
                assert expected == (m, j, report)
            else:
                expected = deepcopy((m,j,report))
        else:
            assert entry is None and "combined" not in report
            assert sum(b["received"] for b in books.values()) == expected[2]["combined"]["received"]
            assert sum(b["paid"] for b in books.values()) == expected[2]["combined"]["paid"]
        assert {b["id"] for b in initial["books"]} == set(books)
        # A real council has to encounter a backlog. Verifying money alone
        # would not show that accepted ore buys more actually completed shifts.
        for geo, zone in e.streets.items():
            if geo[0] == planet:
                for firm in s.citylife["districts"][zone["key"]]["firms"]:
                    firm.update(queue=25, lost=0, jobs=0)
        stamp = e._campaign_minute()
        step(e, 10)
        wages = sum(r["amount"] for key,r in j["entries"].items()
                    if key.startswith(f"regional:{planet}:") and ":site:" in key and r["minute"] > stamp)
        outcomes[variant] = wages
    assert outcomes["pilot"] == outcomes["reload"] > outcomes["control"] == 0


def test_fiscal_cap_cash_floor_and_no_rollover(game, monkeypatch):
    monkeypatch.setenv(PILOT, "1")
    _, _, s, _ = standard(game)
    m, j = s.solar_exchange, s.economic_ledger
    t = ceres.state(m)
    base = m["epoch"] + 120
    site = m[minerals.KEY]["cfg"]["sites"][0]["account"]
    # Isolated fiscal fixture: receipt from an already sold batch, not an
    # advance or opening entry for the civic programme.
    source = "fixture:ore-buyers"
    ledger.open_account(j, source, 240000, "Оплаченные промышленные договоры тестового периода")
    def accepted(label, day):
        ore = {"id": label,"qty":40,"seller":site,"ask":2000}
        ledger.transfer(j,label+":accepted",source,site,80000,trade.moment(day),"Партия принята",label)
        ceres.collect(s,m,[ore],day,trade.moment(day))
    accepted("fixture:a",base)
    floor = t["cfg"]["reserve"] + t["cfg"]["common_service"] + t["cfg"]["prospects"][0]["survey_cost"]
    ledger.transfer(j,"fixture:service-cut",ceres.FUND,ceres.SERVICES,ledger.balance(j,ceres.FUND)-floor,
                    trade.moment(base),"Содержание и аварийные расходы", "fixture:service")
    t["services"] += j["entries"]["fixture:service-cut"]["amount"]
    capped = t[civic.KEY]["cap"]
    assert civic.close(s,m,t,ceres.FUND,base,trade.moment(base))["withheld"] == capped
    assert ledger.balance(j,ceres.FUND) == floor
    assert civic.close(s,m,t,ceres.FUND,base,trade.moment(base)) is None
    nxt = base + t["cfg"]["period_days"]
    assert civic.close(s,m,t,ceres.FUND,nxt,trade.moment(nxt))["royalties"] == 0
    assert t[civic.KEY]["paid"] == 0
    nxt += t["cfg"]["period_days"]
    accepted("fixture:b",nxt)
    assert civic.close(s,m,t,ceres.FUND,nxt,trade.moment(nxt))["paid"] == capped
    assert ceres.check(s,m)["ceres_royalty_to_civic_works"]
    nxt += t["cfg"]["period_days"]
    accepted("fixture:c",nxt)
    t["arrears"] = 1
    assert civic.close(s,m,t,ceres.FUND,nxt,trade.moment(nxt))["paid"] == 0
    assert t[civic.KEY]["paid"] == capped and ledger.reconcile(j)


def test_old_save_does_not_get_new_mandate(game, monkeypatch):
    monkeypatch.delenv(PILOT, raising=False)
    api, client, s, _ = standard(game)
    assert civic.KEY not in ceres.state(s.solar_exchange)
    assert client.post("/api/save", json={"slot_name":"old-charter"}).get_json()["success"]
    monkeypatch.setenv(PILOT, "1")
    assert client.post("/api/load", json={"slot_name":"old-charter"}).get_json()["success"]
    assert civic.KEY not in ceres.state(api.engine.state.solar_exchange)


def test_optional_century_matched_replay(game, monkeypatch):
    if os.getenv("NEXUS_ROYALTY_SOAK") != "100":
        pytest.skip("set NEXUS_ROYALTY_SOAK=100 for the paired fiscal replay")
    for label in ("AGROLUNA", "MARS_RECLAIM", "EARTH_SPARES", "MARS_WATER_RECOVERY", "MARS_MATERIAL_RECOVERY"):
        monkeypatch.setenv(f"NEXUS_{label}_PILOT", "1")
    results = {}
    for enabled in (False, True):
        monkeypatch.setenv(PILOT, "1" if enabled else "0")
        api, _, s, _ = standard(game)
        e, m, j = api.engine, s.solar_exchange, s.economic_ledger
        t = ceres.state(m)
        planet = m["ports"]["belt"]["planet"]
        for y0, y1 in ((0,10),(10,40),(40,100)):
            step(e,(y1-y0)*365)
            work = {k:r for k,r in j["entries"].items() if k.startswith(f"regional:{planet}:") and ":site:" in k}
            metrics = {"royalties":t["royalties"], "survey":t["survey_spend"],
                       "public_cash":ledger.balance(j,ceres.FUND),
                       "maintenance_arrears":t["arrears"],
                       "grant":t.get(civic.KEY,{}).get("paid",0), "shift_pay":sum(r["amount"] for r in work.values()),
                       "filters":m["totals"].get("tracked_repairs",0), "ledger":len(j["entries"])}
            results[enabled,y1] = metrics
            print("FISCAL", enabled, y1, metrics, flush=True)
    old, new = results[False,100], results[True,100]
    assert new["grant"] > 0 and new["shift_pay"] > old["shift_pay"]
    for key in ("royalties","survey","filters"):
        assert old[key] == new[key]
    assert new["public_cash"] >= 0
