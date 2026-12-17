"""A port earns money only from a real protected settlement."""

from copy import deepcopy
from os import environ

from src.systems import economic_ledger as ledger, freight_dividend as dividend, freight_watch, regional_work
from src.systems import solar_exchange as trade
from tests.test_corridor import game  # noqa:F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def test_port_revenue_follows_accepted_freight_and_respects_repair_from_same_save(game):
    api, client, s, _ = standard(game)
    e = api.engine
    step(e, 475)
    m = s.solar_exchange
    m["cfg"]["freight_tender"]["limited_windows"] = [[480, 510, 1]]
    step(e, 5)
    cycle = m["epoch"] + 480
    order = next(r for r in m["orders"] if r["route"] == "ROUTE-MC" and r["sent"] == cycle)
    assert order["qty"] == 1 and order["destination"] == "mars"
    ref = order["id"]
    event = ref + ":public-dividend"
    j = s.economic_ledger
    assert ref + ":freight" not in j["entries"] and event not in j["entries"]

    step(e, 100)
    assert ref + ":freight" in j["entries"] and event not in j["entries"]
    net = j["entries"][ref + ":freight"]["amount"] - j["entries"][ref + ":watch-hold"]["amount"]
    expected = net * 25 // 100
    assert expected == 115
    assert {"id":ref, "port":"mars", "quote":expected} in m[dividend.KEY]["pending"]
    assert j["entries"][ref + ":congestion"]["payee"] == trade.MC_SLOT_RESERVE
    latest_service = f"solar:route-service:ROUTE-MC:{m['epoch'] + 600}"
    assert client.post("/api/save", json={"slot_name":"before-dividend"}).get_json()["success"]
    outcomes = {}
    for branch in ("normal", "low-cash"):
        assert client.post("/api/load", json={"slot_name":"before-dividend"}).get_json()["success"]
        s = e.state
        m, j = s.solar_exchange, s.economic_ledger
        payer = m["cfg"]["operating_accounts"]["belt"]
        m["wear"]["ROUTE-MC"] = m["cfg"]["maintenance"]["ROUTE-MC"]["wear_limit"]
        if branch == "low-cash":
            encumbered = "test:prior-work"
            ledger.open_account(j, encumbered, 0, "Test: committed external operating costs")
            cash = ledger.balance(j,payer) - (dividend.protected_cash(m) - 12_000)
            assert cash > 0
            ledger.transfer(j, "test:prior-commitments", payer, encumbered, cash, e._campaign_minute(),
                            "Previously paid operating expenses", "expense")
        recent = m["cfg"]["operating_accounts"]["belt"]
        step(e, 20)
        report = next(r for r in m["reports"] if r["day"] == m["epoch"] + 600)
        assert "ROUTE-MC" in report["serviced"]  # paid maintenance has priority in both cases
        assert j["entries"][latest_service + ":earmarked"]["payer"] == trade.MC_SLOT_RESERVE
        assert report["freight_dividend"]["mars"]["paid"] <= 288
        if branch == "normal":
            payment = j["entries"][event]
            assert payment["amount"] == expected and payment["payer"] == recent
            assert payment["minute"] > j["entries"][ref + ":freight"]["minute"]
            assert payment["payee"] == regional_work.account("Марс", "fund")
            assert ledger.balance(j, payer) >= dividend.protected_cash(m)
            assert all("фонд дополнительных смен порта" not in row["text"]
                       for row in client.get("/api/world").get_json()["solar_news"])
            local(e,"farm")
            assert any("фонд дополнительных смен порта" in row["text"]
                       for row in client.get("/api/world").get_json()["solar_news"])
        else:
            assert event not in j["entries"]
            assert report["freight_dividend"]["mars"]["paid"] == 0
            assert report["freight_dividend"]["mars"]["withheld"] >= expected
        assert not m[dividend.KEY]["pending"] and ledger.reconcile(j)
        assert client.post("/api/save", json={"slot_name":"dividend-"+branch}).get_json()["success"]
        before = deepcopy(j)
        assert client.post("/api/load", json={"slot_name":"dividend-"+branch}).get_json()["success"]
        assert e.state.economic_ledger == before
        step(e, 35)
        assert (event in e.state.economic_ledger["entries"]) == (branch == "normal")
        outcomes[branch] = deepcopy(report)
    assert outcomes["normal"]["freight_dividend"] != outcomes["low-cash"]["freight_dividend"]


def test_maintenance_owed_on_other_carrier_route_blocks_dividend(game):
    api, _, s, _ = standard(game)
    e = api.engine
    step(e, 580)
    m = s.solar_exchange
    assert m[dividend.KEY]["pending"]
    blocked = "ROUTE-LB"  # Different route, same operator.
    m["cfg"]["closures"].append([blocked, 599, 601])
    m["wear"][blocked] = m["cfg"]["maintenance"][blocked]["wear_limit"]
    step(e, 20)
    report = next(r for r in m["reports"] if r["day"] == m["epoch"] + 600)
    assert blocked in report["closed"] and blocked not in report["serviced"]
    assert m["wear"][blocked] >= m["cfg"]["maintenance"][blocked]["wear_limit"]
    assert report["freight_dividend"]
    assert all(out["paid"] == 0 and out["withheld"] for out in report["freight_dividend"].values())


def test_ten_year_dividend_does_not_displace_route_maintenance_or_physical_trade(game):
    api, client, _, _ = standard(game)
    e = api.engine
    assert client.post("/api/save", json={"slot_name":"ten-year-freight-dividend"}).get_json()["success"]
    days = 36_500 if environ.get("NEXUS_DIVIDEND_SOAK") == "100" else 3650
    outputs = {}
    for label in ("baseline", "with-dividend"):
        assert client.post("/api/load", json={"slot_name":"ten-year-freight-dividend"}).get_json()["success"]
        s = e.state
        m = s.solar_exchange
        if label == "baseline":
            m.pop(dividend.KEY)
        for stride in (days,) if label == "baseline" else (580, 930, days - 1510):
            step(e, stride)
        entries = s.economic_ledger["entries"]
        routes = {ref: row["amount"] for ref, row in entries.items() if ref.startswith("solar:route-service:")}
        outputs[label] = (deepcopy(m["totals"]), routes)
        if label == "with-dividend":
            assert min(m[dividend.KEY]["paid"].values()) > 1000
            assert len(m[dividend.KEY]["pending"]) <= 12
            print(f"ECON-15 {days} days:", m[dividend.KEY]["paid"], "entries", len(entries), "route-service lines", len(routes))
    assert outputs["baseline"] == outputs["with-dividend"]
