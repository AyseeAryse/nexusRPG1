import json
from pathlib import Path

from src.systems import ceres_treasury as budget, economic_ledger as ledger, mineral_market as minerals
from tests.test_corridor import game  # noqa: F401
from tests.test_mineral_market import near_depletion, variants
from tests.test_solar_exchange import local, snap, step


def fork(api, client, paths, policy):
    e, m, v = variants(api, client, paths, ("rim_cut", "survey_spur"))
    t = budget.state(m)
    t["cfg"]["policy"] = policy
    return e, m, v, t


def outcome(e, m, v, t):
    return {
        "repairs": m["totals"]["tracked_repairs"], "parts":m["totals"]["made_belt_parts"],
        "harvest":m["totals"]["made_mars_food"], "treasury":ledger.balance(e.state.economic_ledger,budget.FUND),
        "survey": t["survey_spend"], "royalties":t["royalties"], "spending":t["services"],
        "received":sum(v["sites"][sid]["received"] for sid,r in t["program"].items() if r["status"]=="operating"),
        "program":t["program"].copy(),
    }


def test_treasury_policy_changes_real_supply_from_same_save(game):
    api, client, model, paths = near_depletion(game)
    results = {}
    for policy in ("invest", "reserve"):
        e, m, v, t = fork(api, client, paths, policy)
        step(e, 240)
        assert not t["program"], "Do not spend on exploration while primary ore is still available"
        step(e, 3410)
        local(e, "deck")
        data = client.get("/api/world").get_json()
        public = data["solar_trade"]["treasury"]
        assert public["policy"] == policy
        assert all(s not in repr(data) for s in (budget.FUND, budget.SPONSOR))
        assert budget.public(e.state, m) == public
        assert t["services"] > 0
        results[policy] = outcome(e, m, v, t)
    print("ECON 07 same save", results)
    a, b = results["invest"], results["reserve"]
    assert a["survey"] > 0 and a["received"] > 0 and a["royalties"] > 0
    assert b["survey"] == b["received"] == b["royalties"] == 0
    assert a["repairs"] > b["repairs"] and a["parts"] > b["parts"] and a["harvest"] > b["harvest"]
    model.generate.assert_not_called()


def test_no_ore_at_booking_no_financing_below_reserve_and_no_duplicate_after_reload(game):
    api, client, _, paths = near_depletion(game)
    e, m, v, t = fork(api, client, paths, "invest")
    step(e, 750)
    project_id, row = next(iter(t["program"].items()))
    assert row["status"] == "survey"
    assert project_id not in v["sites"]
    assert v["ore"] == 0
    journal = e.state.economic_ledger
    assert f"ceres:survey:{project_id}:commission" not in journal["entries"]
    assert ledger.balance(journal, budget.FUND) >= t["cfg"]["reserve"]
    assert client.post("/api/save", json={"slot_name":"survey-in-flight"}).get_json()["success"]
    step(e, 360)
    first = snap(e)
    assert client.post("/api/load", json={"slot_name":"survey-in-flight"}).get_json()["success"]
    step(e, 120); step(e, 240)
    assert first == snap(e)


def test_liquidation_transfers_existing_asset_and_clears_debt(game):
    api, client, _, paths = near_depletion(game)
    e, m, v, t = fork(api, client, paths, "reserve")
    s, j = e.state, e.state.economic_ledger
    # Site A is insolvent after previous investment; its existing equipment and
    # remaining deposit are still in place. Park site B to isolate the bidder.
    site = v["cfg"]["sites"][0]
    sid, seller = site["id"], site["account"]
    v["paused_sites"] = [v["cfg"]["sites"][1]["id"]]
    rec = v["sites"][sid]
    rec["permitted"] = True
    v["opened"] = m["last_day"]
    initial = rec["remaining"]
    j = s.economic_ledger
    ledger.transfer(j, "case:broken-equipment", seller, minerals.WORK,
                    ledger.balance(j, seller), 0, "Аварийные расходы участка", "case")
    t["next_dues"] = m["epoch"] + 120
    step(e, 120)
    assert rec["fee_arrears"] == t["cfg"]["site_fee"]
    assert not rec.get("owner") and rec["remaining"] == initial
    purchaser = ledger.balance(j, budget.SPONSOR)
    step(e, 90)
    assert rec["owner"] == budget.SPONSOR
    assert not rec["suspended"] and rec["fee_arrears"] == 0
    assert ledger.balance(j, seller) == t["cfg"]["asset_value"] - 2 * t["cfg"]["site_fee"]
    cash = [x for x in j["entries"].values() if x["id"].startswith("ceres:asset:")]
    assert sum(x["amount"] for x in cash) == t["cfg"]["asset_value"]
    assert ledger.balance(j, budget.SPONSOR) <= purchaser - t["cfg"]["asset_value"]
    assert rec["remaining"] + rec["contracted"] == initial
    assert t["assets"] == 1
    step(e, 240)
    assert any(x["seller"] == budget.SPONSOR for x in v["orders"]) or rec["received"] > 0


def test_exploration_budget_cannot_spend_protected_money(game):
    api, client, _, paths = near_depletion(game)
    e, m, v, t = fork(api, client, paths, "invest")
    s, j = e.state, e.state.economic_ledger
    # Apply a real outside maintenance payment to leave only the protected cash;
    # record it under the same public spending category.
    value = ledger.balance(j,budget.FUND) - t["cfg"]["reserve"]
    ledger.transfer(j,"test:emergency-maintenance",budget.FUND,budget.SERVICES,value,0,"Аварийное содержание","test")
    t["services"] += value
    step(e, 1050)
    assert not t["program"] and not t["survey_spend"]
    assert any("не хватило" in x["text"] for x in v["notices"])


def test_upgrading_existing_mineral_save_opens_treasury_prospectively(game):
    api, client, _, paths = near_depletion(game)
    e, m, v, t = fork(api, client, paths, "reserve")
    step(e, 120)
    e.save_game("without-treasury")
    file = Path(e._save_path("without-treasury"))
    data = json.loads(file.read_text())
    del data["state"]["solar_exchange"][minerals.KEY][budget.KEY]
    file.write_text(json.dumps(data))
    assert e.load_game("without-treasury")["success"]
    assert budget.state(e.state.solar_exchange)["installed"] == e._campaign_minute() // 1440
    assert budget.state(e.state.solar_exchange)["next_dues"] is None
    assert not any(key.startswith("ceres:") for key in e.state.economic_ledger["entries"])


def test_failed_survey_consumes_budget_without_creating_asset(game):
    api, client, _, paths = near_depletion(game)
    e, m, v, t = fork(api, client, paths, "invest")
    p = t["cfg"]["prospects"][0]
    t["cfg"]["prospects"] = [p]
    e.state.id = next(str(i) for i in range(100) if budget.geology(str(i), p) < p["viable_lots"])
    step(e, 1000)
    assert t["program"][p["id"]]["status"] == "barren"
    assert p["id"] not in v["sites"] and v["ore"] == 0
    assert t["survey_spend"] == p["survey_cost"]
    assert ledger.balance(e.state.economic_ledger,budget.SURVEY) == p["survey_cost"]
    assert ledger.balance(e.state.economic_ledger,budget.SPONSOR) == t["cfg"]["sponsor_opening"]


def test_no_solvent_buyer_means_suspension_not_debt_forgiveness(game):
    api, client, _, paths = near_depletion(game)
    e, m, v, t = fork(api, client, paths, "reserve")
    s = e.state
    site = v["cfg"]["sites"][0]
    r = v["sites"][site["id"]]
    v["paused_sites"] = [v["cfg"]["sites"][1]["id"]]
    v["opened"] = m["last_day"]
    r["permitted"] = True
    t["next_dues"] = m["epoch"] + 120
    for account in (site["account"], budget.SPONSOR):
        ledger.transfer(s.economic_ledger, "test:cash-loss:"+account, account, minerals.WORK,
                        ledger.balance(s.economic_ledger,account), 0,"Потери оборотного капитала","test")
    step(e, 450)
    assert r["suspended"] and r["fee_arrears"] == 2 * t["cfg"]["site_fee"]
    assert "owner" not in r and r["remaining"] == site["reserve"]
    assert t["assets"] == 0 and not any(o["site"] == site["id"] for o in v["orders"])
