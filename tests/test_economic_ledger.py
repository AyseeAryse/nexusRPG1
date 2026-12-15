from copy import deepcopy

import pytest

from src.systems import economic_ledger as ledger


def test_conservation_idempotency_and_conflict_are_enforced():
    j = {"accounts": {}, "entries": {}}
    ledger.open_account(j, "treasury", 100, "authorised opening")
    ledger.open_account(j, "operator", 0, "no settlements before campaign")
    a = ledger.transfer(j, "1", "treasury", "operator", 40, 15, "charter subsidy", "contract")
    assert (a["payer_before"], a["payer_after"], a["payee_before"], a["payee_after"]) == (100, 60, 0, 40)
    assert ledger.reconcile(j)
    before = deepcopy(j)
    assert ledger.transfer(j, "1", "treasury", "operator", 40, 15, "charter subsidy", "contract") == a
    for key, amount in (("1", 30), ("2", 61), ("2", 0), ("2", -1), ("2", True)):
        with pytest.raises(ValueError):
            ledger.transfer(j, key, "treasury", "operator", amount, 15, "charter subsidy", "contract")
    assert before == j
    j["accounts"]["operator"]["balance"] = 41
    assert not ledger.reconcile(j)
