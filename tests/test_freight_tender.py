"""Real Mars–Ceres escrow and capacity, tested from a common save point."""

from copy import deepcopy

from src.systems import economic_ledger as ledger, solar_exchange as trade
from tests.test_corridor import game  # noqa:F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def test_open_window_and_freight_tender_branch_from_one_working_campaign(game):
    api, client, s, _ = standard(game)
    step(api.engine, 475)
    assert client.post("/api/save", json={"slot_name": "before-freight-window"}).get_json()["success"]
    runs = {}
    for name in ("open", "limited"):
        assert client.post("/api/load", json={"slot_name": "before-freight-window"}).get_json()["success"]
        s = api.engine.state
        m = s.solar_exchange
        if name == "open":
            m["cfg"]["freight_tender"]["limited_windows"] = []
        step(api.engine, 5)
        report = m["reports"][-1]
        day = m["epoch"] + 480
        assert report["day"] == day
        assert trade.tender.ROUTE not in report["closed"]
        mcorders = [row for row in m["orders"] if row["sent"] == day and row["route"] == "ROUTE-MC"]
        print(name, report, [(r["id"], r["qty"], r.get("premium")) for r in mcorders])
        runs[name] = (deepcopy(report), deepcopy(mcorders))
        if name == "open":
            assert "freight_tender" not in report
            continue
        contest = report["freight_tender"]
        assert 0 < contest["loaded"] == 18 < contest["requested"] and contest["premium"] > 0
        j = s.economic_ledger
        for row in mcorders:
            ref = row["id"]
            assert j["entries"][ref + ":reserve"]["amount"] == row["value"] + row["freight"]
            assert ref + ":freight" not in j["entries"]
        assert all("Конкурс за окно" not in n["text"] for n in client.get("/api/world").get_json()["solar_news"])
        local(api.engine, "deck")
        assert any("Конкурс за окно" in n["text"] for n in client.get("/api/world").get_json()["solar_news"])
        assert trade.ESCROW not in str(client.get("/api/world").get_json()["solar_news"])

        assert client.post("/api/save", json={"slot_name": "freight-in-transit"}).get_json()["success"]
        step(api.engine, 100)
        expected = deepcopy((s.economic_ledger, s.solar_exchange))
        assert client.post("/api/load", json={"slot_name": "freight-in-transit"}).get_json()["success"]
        s = api.engine.state
        for n in (5, 45, 50):
            step(api.engine, n)
        assert (s.economic_ledger, s.solar_exchange) == expected
        for row in mcorders:
            payment = s.economic_ledger["entries"][row["id"] + ":freight"]
            assert payment["minute"] == trade.moment(row["due"])
            assert payment["amount"] == row["freight"] - row.get("premium", 0)
            if row.get("premium"):
                reserve = s.economic_ledger["entries"][row["id"] + ":congestion"]
                assert (reserve["amount"], reserve["payee"]) == (row["premium"], trade.MC_SLOT_RESERVE)
        assert ledger.reconcile(s.economic_ledger)

    full = sum(o["qty"] for o in runs["open"][1])
    assert full > sum(o["qty"] for o in runs["limited"][1])


def test_losing_order_never_reserves_cash_or_cargo_in_one_slot_window(game):
    api, client, s, _ = standard(game)
    step(api.engine, 475)
    m = s.solar_exchange
    m["cfg"]["freight_tender"]["limited_windows"] = [[480, 510, 1]]
    step(api.engine, 5)
    cycle = m["epoch"] + 480
    wins = [o for o in m["orders"] if o["route"] == "ROUTE-MC" and o["sent"] == cycle]
    assert len(wins) == 1 and wins[0]["qty"] == 1 and wins[0]["cargo"] == "parts"
    j = s.economic_ledger
    assert f"solar:mars_to_belt_food:{cycle}:reserve" not in j["entries"]
    assert f"solar:mars_to_belt_reclaim:{cycle}:reserve" not in j["entries"]
    assert wins[0]["id"] + ":reserve" in j["entries"]
    assert ledger.reconcile(j)
    step(api.engine, 100)
    assert s.economic_ledger["entries"][wins[0]["id"] + ":congestion"]["payee"] == trade.MC_SLOT_RESERVE
    # The ledger cannot treat a fee as revenue before acceptance or credit it
    # back to the sole buyer operating a bid on both sides of the market.
    held = ledger.balance(j, trade.MC_SLOT_RESERVE)
    assert held > 0
    m["wear"]["ROUTE-MC"] = m["cfg"]["maintenance"]["ROUTE-MC"]["wear_limit"]
    step(api.engine, 20)
    service = f"solar:route-service:ROUTE-MC:{m['epoch']+600}"
    earmarked = j["entries"][service + ":earmarked"]
    assert (earmarked["payer"], earmarked["payee"]) == (trade.MC_SLOT_RESERVE, trade.ROUTE_SERVICE)
    assert earmarked["amount"] == held
    assert j["entries"][service]["amount"] + held == m["cfg"]["maintenance"]["ROUTE-MC"]["service_cost"]
