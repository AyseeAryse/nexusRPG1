"""Cash reserved across turns for the actual NF8 and MC1 odd jobs."""
from copy import deepcopy

import pytest

from src.systems import citylife, economic_ledger as ledger, economy_audit, households, local_payroll as pay, ration_finance as ration
from tests.test_citylife import enter, select, street
from tests.test_corridor import game, reload  # noqa: F401
from tests.test_industrial_payroll import at_contractor


def post(game, action, endpoint="/api/action"):
    return game[1].post(endpoint, json={"action": action}).get_json()


def move_cash(e, g, remaining, event):
    payer = ration.account_for(g)
    j = e.state.economic_ledger
    ledger.transfer(j, event, payer, ration.PRODUCER, ledger.balance(j, payer) - remaining,
                    e._campaign_minute(), "Финансовое обязательство для проверки", "test")
    g["budget"] = ledger.balance(j, payer)


@pytest.mark.parametrize("site,mode,endpoint", [(1, "take", "/api/action"), (3, "team", "/api/action/stream")])
def test_held_odd_job_survives_reload_and_pays_only_the_worker(game, monkeypatch, site, mode, endpoint):
    api, e, _ = at_contractor(game, monkeypatch, site)
    s = e.state
    take = select(game, "take")
    if mode == "team":
        # Make the previously existing cooperation gate pass.
        s.npc_registry.npcs[take["who"]]["trust"] = 5
        geo = tuple(s.current_location[f] for f in citylife.GEO)
        skill = e.streets[geo]["sites"][site]["skill"]
        s.character["skills"][skill] = 2
        take = select(game, "team")
    g = pay.employer(s, "ind", site)
    payer, cash = ration.account_for(g), s.character["credits"]
    start = ledger.balance(s.economic_ledger, payer)
    assert "зарезервирована" in post(game, take["label"], endpoint)["narrative"]
    task = deepcopy(s.citylife["task"])
    r = task[pay.ASSIGNMENT]
    wage, j = task["pay"], s.economic_ledger
    assert wage == r["amount"] and s.character["credits"] == cash
    assert ledger.balance(j, r["escrow"]) == wage
    assert g["budget"] == ledger.balance(j, payer) == start - wage
    assert economy_audit.inspect(s)["checks"]["industrial_assignments"]

    # Existing quote is not blocked by a competing expense after acceptance.
    move_cash(e, g, pay.floor(s, g), "test:later-expense")
    assert reload(game)["character"]["credits"] == cash
    e = api.engine
    s = e.state
    assert s.citylife["task"] == task and economy_audit.inspect(s)["balanced"]
    s.citylife["task"][pay.ASSIGNMENT]["amount"] += 1
    assert not economy_audit.inspect(s)["checks"]["industrial_assignments"]
    s.citylife["task"][pay.ASSIGNMENT]["amount"] -= 1
    enter(game, site * 2 + 1)
    finish = select(game, "finish")["label"]
    # Completion at the deadline wins over expiry if already started in time.
    e._advance_time(task["deadline"] - e._campaign_minute() - task["duration"])
    assert reload(game)["character"]["credits"] == cash
    e, s = api.engine, api.engine.state
    npc = s.npc_registry.npcs[task["name"]]
    slot = int(npc["resident"].rsplit("-", 1)[1])
    home = s.citylife["districts"]["ind"]["homes"][households.household_number(site, slot)]
    house_cash = home["cash"]
    j = s.economic_ledger
    receipt = post(game, finish, endpoint)
    assert receipt["game_state"]["character"]["credits"] == cash + wage
    assert e._campaign_minute() == task["deadline"]
    paid = j["entries"][r["ref"] + ":paid"]
    assert (paid["payer"], paid["payee"], paid["amount"], paid["minute"]) == (r["escrow"], pay.WALLET, wage, task["deadline"])
    assert r["ref"] + ":expired" not in j["entries"] and not ledger.balance(j, r["escrow"])
    assert home["cash"] == house_cash and npc["completed"] == 1
    assert economy_audit.inspect(s)["balanced"]
    assert reload(game)["character"]["credits"] == cash + wage
    assert "error" in post(game, finish, endpoint)
    assert ledger.balance(api.engine.state.economic_ledger, r["escrow"]) == 0
    game[2].generate.assert_not_called()


def test_assignment_requires_funded_acceptance_and_releases_once_at_deadline(game, monkeypatch):
    api, e, _ = at_contractor(game, monkeypatch)
    s = e.state
    take = select(game, "take")
    g = pay.employer(s, "ind", 1)
    zone = e.streets[tuple(s.current_location[f] for f in citylife.GEO)]
    site = zone["sites"][1]
    tags, rank = citylife.benefits(s.character, citylife.profile(s.character, e.get_creation_data()), site["skill"])
    _, wage = citylife.assignment_quote(s, zone, 1, site, tags, rank, False)
    payer, floor, cash = ration.account_for(g), pay.floor(s, g), s.character["credits"]
    now = e._campaign_minute()
    move_cash(e, g, floor + wage - 1, "test:thin-budget")
    j = s.economic_ledger
    entry_count = len(j["entries"])
    assert "error" in post(game, take["label"], "/api/action/stream")
    assert not s.citylife.get("task") and e._campaign_minute() == now and len(j["entries"]) == entry_count
    assert not any(x["op"] == "take" for x in street(game)["actions"])

    ledger.transfer(j, "test:one-credit-received", ration.PRODUCER, payer, 1,
                    now, "Закрытие старого счета на 1 кредит", "test")
    g["budget"] = ledger.balance(j, payer)
    assert "error" not in post(game, take["label"])
    task = deepcopy(s.citylife["task"])
    res = task[pay.ASSIGNMENT]
    assert g["budget"] == floor
    enter(game, 3)
    stale_finish = select(game, "finish")["label"]
    e._advance_time(task["deadline"] - 1 - e._campaign_minute())
    assert reload(game)["character"]["credits"] == cash
    e, s = api.engine, api.engine.state
    firm = s.citylife["districts"]["ind"]["firms"][1]
    before_lost = firm["lost"]
    e._advance_time(1)
    j = s.economic_ledger
    refund = j["entries"][res["ref"] + ":expired"]
    assert (refund["payer"], refund["payee"], refund["amount"], refund["minute"]) == (res["escrow"], payer, wage, task["deadline"])
    assert not s.citylife["task"] and firm["lost"] == before_lost + 1
    assert "Бронь оплаты возвращена подрядчику" in s.citylife["notice"]
    assert ledger.balance(j, payer) == pay.employer(s, "ind", 1)["budget"] == floor + wage
    assert "error" in post(game, stale_finish, "/api/action/stream")
    assert res["ref"] + ":paid" not in j["entries"]
    assert reload(game)["character"]["credits"] == cash
    api.engine._advance_time(5 * 1440)
    j = api.engine.state.economic_ledger
    assert sum(row["reference"] == res["ref"] for row in j["entries"].values()) == 2
    assert not ledger.balance(j, res["escrow"])
    assert economy_audit.inspect(api.engine.state)["balanced"]
