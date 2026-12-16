from copy import deepcopy

from src.systems import charter_budget as charter, economic_ledger as ledger, lunar_filters
from src.systems import polar_procurement as polar
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import step


def l01_snapshot(s):
    return deepcopy((s.economic_ledger, s.citylife[charter.KEY], s.citylife[lunar_filters.KEY]))


def test_polar_contributions_are_finite_replayable_and_publicly_aggregated(game):
    api, client, s, _ = standard(game)
    step(api.engine, 29)
    assert client.post("/api/save", json={"slot_name": "before-due"}).get_json()["success"]
    step(api.engine, 371)
    expected = l01_snapshot(s)
    assert client.post("/api/load", json={"slot_name": "before-due"}).get_json()["success"]
    s = api.engine.state
    for days in (1, 4, 25, 300, 41):
        step(api.engine, days)
    assert l01_snapshot(s) == expected
    j = s.economic_ledger
    funded = 25344 + 12672
    assert charter.public_sponsors(s) == {"assessed": funded, "paid": funded, "arrears": 0}
    assert len([k for k in j["entries"] if k.startswith("charter_budget:sponsor:")]) == 24
    assert ledger.balance(j, charter.sponsor_account("US")) == 0
    assert ledger.balance(j, charter.sponsor_account("IN")) == 0
    assert ledger.reconcile(j)
    assert lunar_filters.view(s) is None  # Earth does not see the local notice board.
    s.current_location.update(planet="Луна", city=s.citylife[lunar_filters.KEY]["city"])
    report = lunar_filters.view(s)
    assert report["additional_charter_funding"]["paid"] == funded
    assert "US:" not in str(report) and "IN:" not in str(report)


def test_l01_missed_sponsor_is_an_arrear_not_cash_and_other_sponsor_keeps_paying(game):
    api, _, s, _ = standard(game)
    j = s.economic_ledger
    us = charter.sponsor_account("US")
    recovery = "US:test_program_recovery"
    ledger.open_account(j, recovery, 0, "Fixture: provenance for a separate reclaimed budget")
    ledger.transfer(j, "fixture:l01:recover-unused-us-appropriation", us, recovery,
                    ledger.balance(j, us), api.engine._campaign_minute(), "Fixture: legally reclaimed appropriation", "test")
    step(api.engine, 30)
    assert charter.public_sponsors(s) == {"assessed": 3168, "paid": 1056, "arrears": 2112}
    assert "charter_budget:sponsor:US:1" not in j["entries"]
    assert j["entries"]["charter_budget:sponsor:IN:1"]["payee"] == polar.MAINTENANCE
    assert s.citylife[lunar_filters.KEY]["issued"] > 0
    assert ledger.reconcile(j)
