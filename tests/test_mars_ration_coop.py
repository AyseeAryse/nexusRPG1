"""Working households pay only for physically issued food and can keep a real market open."""

from copy import deepcopy

from src.systems import economic_ledger as ledger, mars_ration_coop as coop, solar_exchange as trade
from tests.test_corridor import game  # noqa:F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def test_marsside_payroll_and_food_have_separate_physical_and_money_constraints(game):
    api, client, s, _ = standard(game)
    e = api.engine
    m, j = s.solar_exchange, s.economic_ledger
    operator = m["cfg"]["operating_accounts"]["mars"]
    first = m["epoch"] + m["cfg"]["activation_days"]
    local(e, "farm")
    step(e, m["cfg"]["activation_days"])
    assert m["reports"][-1]["day"] == first
    assert m["reports"][-1]["mars_rations"] == {"paid": 0, "contributed": 0, "waived": 36}
    wages = j["entries"][f"solar:harvest:{first}:wages"]
    utility = j["entries"][f"solar:harvest:{first}"]
    assert (wages["payer"], wages["payee"], wages["amount"]) == (operator, coop.WAGES, 2160)
    assert (utility["payer"], utility["payee"], utility["amount"]) == (operator, trade.AGRO_OPERATIONS, 1040)
    assert ledger.balance(j, coop.WAGES) == 2160
    assert all(coop.WAGES not in row["text"] for row in client.get("/api/world").get_json()["solar_news"])
    assert client.post("/api/save", json={"slot_name":"wage-fork"}).get_json()["success"]

    # Six physical lots, no new funded harvest. A cash-rich cooperative cannot
    # buy/consume more than the actual lots; wages aren't booked anew.
    for key, value in {"mars_parts": 0, "mars_food": 6}.items():
        m["opening"][key] += value - m["stock"][key]
        m["stock"][key] = value
    e._advance_time(30 * 1440)
    assert m["reports"][-1]["mars_rations"] == {"paid": 180,"contributed":6,"waived":0}
    assert m["mars_unfed"] == 30
    assert j["entries"][f"solar:local-rations:{first+30}"]["amount"] == 180
    assert f"solar:harvest:{first+30}:wages" not in j["entries"]
    assert ledger.reconcile(j)
    e._advance_time(30 * 1440)
    assert m["reports"][-1]["mars_rations"]["paid"] == 0
    assert f"solar:local-rations:{first+60}" not in j["entries"]

    # Replay to the funded benchmark. There are no duplicate wages or paybacks.
    assert client.post("/api/load", json={"slot_name":"wage-fork"}).get_json()["success"]
    s = e.state
    step(e, 30)
    m, j = s.solar_exchange, s.economic_ledger
    assert m["reports"][-1]["mars_rations"] == {"paid":1080,"contributed":36,"waived":0}
    assert j["entries"][f"solar:local-rations:{first+30}"]["payer"] == coop.WAGES
    assert client.post("/api/save", json={"slot_name":"settled-wage-fork"}).get_json()["success"]
    expected = deepcopy((s.solar_exchange, s.economic_ledger))
    assert client.post("/api/load", json={"slot_name":"settled-wage-fork"}).get_json()["success"]
    assert (e.state.solar_exchange, e.state.economic_ledger) == expected


def test_mars_circulation_avoids_the_original_cash_trap_for_25_years(game):
    api, client, _, _ = standard(game)
    assert client.post("/api/save", json={"slot_name":"marsside-counterfactual"}).get_json()["success"]
    e = api.engine
    results = {}
    for label in ("old", "circulation"):
        assert client.post("/api/load", json={"slot_name":"marsside-counterfactual"}).get_json()["success"]
        s = e.state
        m = s.solar_exchange
        if label == "old":
            m.pop(coop.KEY)
        initial = s.economic_ledger["accounts"][m["cfg"]["operating_accounts"]["mars"]]["opening"]
        step(e, 365 * 15)
        before = m["totals"]["made_mars_food"]
        step(e, 365 * 10)
        last = m["totals"]["made_mars_food"]
        results[label] = initial, before, last, m["totals"]["received_belt_food"]
        if label == "circulation":
            assert m[coop.KEY]["paid"] < m[coop.KEY]["wages"]
            assert m[coop.KEY]["paid"] >= 300_000
    a, b = results["old"], results["circulation"]
    assert a[0] == b[0] == 128_000
    assert a[1] == a[2] and b[2] - b[1] >= 6_000
    assert b[3] > 2 * a[3]
