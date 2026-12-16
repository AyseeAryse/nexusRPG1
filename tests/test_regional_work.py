"""Votes, actual work and household cash from the same campaign fork."""

from copy import deepcopy

from src.systems import economic_ledger as ledger, households, regional_work as region
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step

PLANET = "Марс"


def forced_queue(e):
    for geo, zone in e.streets.items():
        if geo[0] != PLANET:
            continue
        for firm in e.state.citylife["districts"][zone["key"]]["firms"]:
            firm.update(queue=14, lost=6, jobs=0)


def tip(client, planet=PLANET):
    news = client.get("/api/world").get_json()["regional_news"]
    assert planet in news[-1]["source"]
    return news[-1]


def spend_fund(s, keep, now):
    j = s.economic_ledger
    source = region.account(PLANET, "fund")
    other = "test:pre-existing_commitments"
    ledger.open_account(j, other, 0, "Earlier funded commitments in the empty fund fork")
    ledger.transfer(j, "test:drain", source, other, ledger.balance(j, source) - keep, now,
                    "Budget already obligated before council", "test:funding-fork")


def test_regional_vote_on_same_queue_only_buys_cash_backed_extra_capacity(game):
    api, client, s, _ = standard(game)
    e = api.engine
    local(e, "farm")
    forced_queue(e)
    assert client.post("/api/save", json={"slot_name": "regional-queue"}).get_json()["success"]
    outcomes = {}
    for name, cash in [("funded", None), ("partial", 144), ("unfunded", 71)]:
        assert client.post("/api/load", json={"slot_name": "regional-queue"}).get_json()["success"]
        s = e.state
        if cash is not None:
            spend_fund(s, cash, e._campaign_minute())
        m = s.citylife[region.KEY]
        j = s.economic_ledger
        status = s.citylife["blocks"]
        step(e, 5)
        rows = m["live"]
        feed = tip(client)
        assert feed["bonus"] == 0 and (feed["paid"], feed["used"], feed["released"]) == (0, 0, 0)
        assert feed["ordered_shifts"] == {"funded": 8, "partial": 2, "unfunded": 0}[name]
        assert region.account(PLANET, "fund") not in str(feed)
        if name == "unfunded":
            assert PLANET not in rows and "средств" in feed["text"]
            assert f"regional:{PLANET}:period:{status + 1}:reserve" not in j["entries"]
            zone_key = outcomes["funded"]["zone"]
            order = None
        else:
            order = deepcopy(rows[PLANET])
            zone_key = order["zone"]
            assert (j["entries"][order["ref"] + ":reserve"]["amount"], feed["block"]) == (feed["ordered_shifts"] * 72, status+1)

        area = s.citylife["districts"][zone_key]
        for firm in area["firms"]:
            firm.update(queue=8, lost=0, jobs=0)
        before_wallet = s.character["credits"]
        step(e, 5)
        area = s.citylife["districts"][zone_key]
        after = tip(client)
        outcomes[name] = {"queue": sum(f["queue"] for f in area["firms"]), "zone":zone_key, **after}
        assert after["paid"] == after["used"] * 72
        assert s.character["credits"] == before_wallet  # No remote payout to the hero.
        if order:
            receipts = [r for k, r in j["entries"].items() if k.startswith(order["ref"] + ":site:")]
            assert sum(row["amount"] for row in receipts) == after["paid"]
            assert all(row["payee_external"] and row["payee"].startswith(f"household:{zone_key}:") for row in receipts)
            assert after["used"] + after["released"] == feed["ordered_shifts"]
            assert ledger.reconcile(j)
    assert 0 < outcomes["funded"]["used"] and outcomes["unfunded"]["used"] == 0
    assert outcomes["funded"]["queue"] < outcomes["unfunded"]["queue"]
    assert outcomes["partial"]["used"] <= 2


def test_unused_regional_escrow_releases_after_reload_and_without_player(game):
    api, client, s, _ = standard(game)
    e = api.engine
    forced_queue(e)
    step(e, 5)
    order = deepcopy(s.citylife[region.KEY]["live"][PLANET])
    zone = s.citylife["districts"][order["zone"]]
    # Work has been done privately before the sponsored window; no qualifying
    # backlog remains. Zero demand for this specific fixture forces non-use.
    for firm in zone["firms"]:
        firm.update(queue=0, lost=0, jobs=0)
    local(e, "ind")  # Player is on Earth, not at the public works site.
    assert client.post("/api/save", json={"slot_name": "regional-escrow"}).get_json()["success"]
    from unittest.mock import patch

    class QuietPeriod:
        def randrange(self, *args):
            return 0

    with patch.object(households, "council", return_value=(0, QuietPeriod())):
        step(e, 5)
        expected = deepcopy((s.citylife[region.KEY], s.economic_ledger))
        assert client.post("/api/load", json={"slot_name": "regional-escrow"}).get_json()["success"]
        for days in (2, 2, 1):
            step(e, days)
    s = e.state
    assert (s.citylife[region.KEY], s.economic_ledger) == expected
    local(e, "farm")
    bulletin = tip(client)
    assert bulletin["used"] == bulletin["paid"] == 0 and bulletin["released"] == sum(order["slots"].values())
    returned = s.economic_ledger["entries"][order["ref"] + ":release"]
    assert returned["amount"] == bulletin["released"] * 72 and returned["payee"] == region.account(PLANET, "fund")
