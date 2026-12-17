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



def test_save_archive_keeps_every_entry_and_order():
    from src.systems import ledger_storage as storage

    j = {"accounts": {}, "entries": {}}
    ledger.open_account(j, "treasury", 600, "opening")
    ledger.open_account(j, "operator", 0, "opening")
    for n in range(530):
        ledger.transfer(j, f"id{n}", "treasury", "operator", 1, n, "paid", f"invoice{n}")
    packed = storage.pack(j)
    assert len(packed[storage.KEY]) == 2
    assert len(packed["entries"]) == 18
    rebuilt = storage.unpack(packed)
    assert rebuilt == j and list(rebuilt["entries"]) == list(j["entries"])
    assert ledger.reconcile(rebuilt)
    assert ledger.transfer(rebuilt, "id5", "treasury", "operator", 1, 5, "paid", "invoice5") == j["entries"]["id5"]
    assert rebuilt == j
    packed["entries"]["id5"] = rebuilt["entries"]["id5"]
    with pytest.raises(ValueError, match="Повтор"):
        storage.unpack(packed)


def test_tracked_disbursement_to_legacy_wallet_is_reconciled_and_idempotent():
    j = {"accounts": {}, "entries": {}}
    ledger.open_account(j, "operator", 120, "funded wage")
    wallet = {"credits": 9}
    args = (j, "shift", "operator", "hero:wallet", 120, 15, "manifest check", "order")
    payment = ledger.transfer(*args, recipient_wallet=wallet)
    assert payment["payee_external"] and (payment["payee_before"], payment["payee_after"]) == (9, 129)
    assert ledger.transfer(*args, recipient_wallet=wallet) == payment
    assert wallet["credits"] == 129 and ledger.balance(j, "operator") == 0 and ledger.reconcile(j)
    with pytest.raises(ValueError, match="different facts"):
        ledger.transfer(*args)
    with pytest.raises(TypeError):
        j["entries"]["shift"]["payee_after"] += 1
    j["entries"]["shift"] = {**j["entries"]["shift"], "payee_after": 130}
    assert not ledger.reconcile(j)


def test_checkpoint_forks_metadata_and_keeps_legacy_nested_rows_isolated():
    from src.systems import ledger_storage

    raw = {"accounts": {}, "entries": {
        "scalar": {"id": "scalar", "reference": "contract"},
        "legacy": {"id": "legacy", "metadata": {"labels": ["old"]}},
    }}
    restored = ledger_storage.unpack(raw)
    before = deepcopy(restored, ledger.checkpoint_memo(restored))
    assert list(before["entries"]) == list(raw["entries"])
    assert before["entries"]["scalar"] is restored["entries"]["scalar"]
    restored["entries"]["legacy"]["metadata"]["labels"].append("new")
    assert before["entries"]["legacy"]["metadata"]["labels"] == ["old"]
    restored["entries"].pop("scalar")
    assert "scalar" in before["entries"]
