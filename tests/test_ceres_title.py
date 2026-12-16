from copy import deepcopy

import pytest

from src.systems import ceres_treasury as budget, ceres_title, economic_ledger as ledger, mineral_market as minerals
from tests.test_ceres_treasury import fork
from tests.test_corridor import game  # noqa: F401
from tests.test_mineral_market import near_depletion
from tests.test_solar_exchange import local, step


def titles(client):
    response = client.get("/api/world/public-accounts")
    assert response.status_code == 200
    return {item["name"]: item for item in response.get_json()["concessions"]}


@pytest.mark.parametrize("case", ["sale", "cure", "no_buyer", "all_arrears", "debt_exceeds_price"])
def test_old_save_titles_follow_only_booked_concession_transfers(game, case):
    api, client, model, paths = near_depletion(game)
    e, m, v, t = fork(api, client, paths, "reserve")
    step(e, 120)
    s, j = e.state, e.state.economic_ledger
    site, other = v["cfg"]["sites"]
    sid, holder = site["id"], site["account"]
    rec = v["sites"][sid]
    price = t["cfg"]["asset_value"]
    debt = {"all_arrears": price, "debt_exceeds_price": price + 1}.get(case, 2 * t["cfg"]["site_fee"])
    rec.update(permitted=True, suspended=True, fee_arrears=debt, missed=2)
    v["paused_sites"] = [other["id"]]
    v["opened"] = m["last_day"]
    if case != "cure":
        ledger.transfer(j, "fixture:plant_outage", holder, minerals.WORK,
                        ledger.balance(j, holder), 0, "Поломка", "fixture")
    else:
        assert ledger.balance(j, holder) >= debt + site["work_cost"]
    if case == "no_buyer":
        ledger.transfer(j, "fixture:partner_reserve", budget.SPONSOR, minerals.WORK,
                        ledger.balance(j, budget.SPONSOR), 0, "Расходы", "fixture")

    local(e, "deck")
    assert titles(client)[site["label"]]["evidence"] == "historical_unknown"
    assert client.post("/api/save", json={"slot_name": "pre-title"}).get_json()["success"]
    assert client.post("/api/load", json={"slot_name": "pre-title"}).get_json()["success"]
    s = e.state
    m = s.solar_exchange
    v = m[minerals.KEY]
    t = budget.state(m)
    j = s.economic_ledger
    before = deepcopy(v["sites"][sid])
    cash_before = ledger.balance(j, budget.FUND)
    day = m["last_day"]
    timestamp = e._campaign_minute()
    budget._transfer_sites(s, v, t, day, timestamp)
    rec = v["sites"][sid]
    row = titles(client)[site["label"]]
    assert all(rec[k] == before[k] for k in ("remaining", "contracted", "received"))
    sold = case in ("sale", "all_arrears")
    assert rec.get("owner") == (budget.SPONSOR if sold else None)
    assert ledger.balance(j, budget.FUND) == cash_before + (0 if case in ("no_buyer", "debt_exceeds_price") else debt)
    if sold:
        assert row["evidence"] == "recorded"
        assert row["last_transfer"] == {"day": day, "price": price}
        ref = f"ceres:asset:{sid}:{day}"
        assert j["entries"][ref + ":dues"]["amount"] == debt
        assert j["entries"].get(ref + ":seller", {}).get("amount", 0) == price - debt
        assert row["initial_basis"] is None
    else:
        assert row["evidence"] == "historical_unknown" and row["last_transfer"] is None
    assert holder not in str(row) and budget.SPONSOR not in str(row)
    assert ledger.reconcile(j)
    assert client.post("/api/save", json={"slot_name": "post-title"}).get_json()["success"]
    assert client.post("/api/load", json={"slot_name": "post-title"}).get_json()["success"]
    assert titles(client)[site["label"]] == row
    s = e.state
    m = s.solar_exchange
    journal = deepcopy(s.economic_ledger)
    budget._transfer_sites(s, m[minerals.KEY], budget.state(m), day, timestamp)
    assert s.economic_ledger == journal
    if case == "sale":
        # In-memory test only: a partial journal must not be shown as a discount sale.
        s.economic_ledger["entries"].pop(f"ceres:asset:{sid}:{day}:seller")
        broken = titles(client)[site["label"]]
        assert broken["evidence"] == "unreconciled" and broken["last_transfer"] is None
    model.generate.assert_not_called()


@pytest.mark.parametrize("basis", ["permit", "commission"])
def test_new_admission_and_commission_are_not_acquisitions_and_local_only(game, basis):
    api, client, _, paths = near_depletion(game)
    e, m, v, t = fork(api, client, paths, "invest")
    if basis == "permit":
        v["paused_sites"] = []
    step(e, 3650)
    local(e, "deck")
    report = titles(client)
    assert basis in {r["initial_basis"] for r in report.values()}
    assert all(r["last_transfer"] is None for r in report.values())
    register = ceres_title.Register(m)
    for key, row in e.state.economic_ledger["entries"].items():
        register.include(key, row)
    assert {r["name"]: r for r in register.rows()} == report
    local(e, "farm")
    assert "concessions" not in client.get("/api/world/public-accounts").get_json()
