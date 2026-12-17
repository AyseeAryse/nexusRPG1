"""Campaign cash subledger. Player wallet is still owned by the legacy engine."""

from copy import deepcopy

KEY = "economic_ledger"
CURRENCY = "credit"
_SCALAR_TYPES = (str, int, bool, float, type(None))


class _PostedRow(dict):
    """An issued payment is read-only, but keeps existing JSON/dict readers."""
    __slots__ = ()

    def __new__(cls, row):
        instance = super().__new__(cls)
        dict.update(instance, row)
        return instance

    def __init__(self, row):
        pass

    def _immutable(self, *args, **kwargs):
        raise TypeError("Issued journal postings cannot be edited in place")

    __setitem__ = __delitem__ = __ior__ = _immutable
    clear = pop = popitem = setdefault = update = _immutable

    def __deepcopy__(self, memo):
        return self


def posted_row(row):
    # Preserve unusual legacy metadata and its copy semantics.
    if type(row) is _PostedRow:
        return row
    if type(row) is dict and all(type(k) is str and type(v) in _SCALAR_TYPES for k, v in row.items()):
        return _PostedRow(row)
    return row


def checkpoint_memo(journal):
    """Isolate the index and mutable legacy rows, not every historical scalar."""
    entries = journal.get("entries")
    if type(entries) is not dict:
        return {}
    detached = entries.copy()
    memo = {id(entries): detached}
    for key, row in entries.items():
        if type(row) is not _PostedRow:
            detached[key] = deepcopy(row, memo)
    return memo



def book(state):
    if not state.economic_ledger:
        state.economic_ledger = {"version": 1, "accounts": {}, "entries": {}}
    return state.economic_ledger


def open_account(journal, account, opening, basis):
    """Opening position at the campaign boundary, not a revenue transaction."""
    if type(opening) is not int or opening < 0 or not basis:
        raise ValueError("Invalid opening balance or missing provenance")
    row = {"opening": opening, "balance": opening, "basis": basis}
    existing = journal["accounts"].setdefault(account, row)
    if (existing["opening"], existing["basis"]) != (opening, basis):
        raise ValueError("Inconsistent opening balance")


def balance(journal, account):
    return journal["accounts"][account]["balance"]


def transfer(journal, event, payer, payee, amount, minute, purpose, reference,
             *, wallet=None, imported_wallet_payment=False, recipient_wallet=None):
    """Book both legs or neither. Repeating an identical event is a no-op."""
    if (type(amount) is not int or amount <= 0 or payer == payee or type(minute) is not int
            or minute < 0 or not all((event, purpose, reference))):
        raise ValueError("Invalid cash transfer")
    entry = {"id": event, "minute": minute, "currency": CURRENCY, "payer": payer,
             "payee": payee, "amount": amount, "purpose": purpose, "reference": reference,
             "payer_external": wallet is not None or imported_wallet_payment,
             "imported": imported_wallet_payment}
    if recipient_wallet is not None:
        if wallet is not None or imported_wallet_payment:
            raise ValueError("At least one wallet leg must be a tracked account")
        entry["payee_external"] = True
    entries = journal["entries"]
    if event in entries:
        existing = entries[event]
        if (existing.get("payee_external", False) != (recipient_wallet is not None)
                or any(existing.get(key) != value for key, value in entry.items())):
            raise ValueError("Event id already used with different facts")
        return dict(entries[event])
    accounts = journal["accounts"]
    target = accounts[payee] if recipient_wallet is None else None
    if imported_wallet_payment:
        if wallet is not None:
            raise ValueError("Imported payments must not debit the live wallet")
        payer_before = None
    else:
        payer_before = wallet["credits"] if wallet is not None else accounts[payer]["balance"]
        if payer_before < amount:
            raise ValueError("Insufficient funds")
    payee_before = target["balance"] if recipient_wallet is None else recipient_wallet["credits"]
    entry.update(payer_before=payer_before,
                 payer_after=None if payer_before is None else payer_before - amount,
                 payee_before=payee_before, payee_after=payee_before + amount)
    if wallet is not None:
        wallet["credits"] = entry["payer_after"]
    elif not imported_wallet_payment:
        accounts[payer]["balance"] = entry["payer_after"]
    if recipient_wallet is None:
        target["balance"] = entry["payee_after"]
    else:
        recipient_wallet["credits"] = entry["payee_after"]
    entries[event] = posted_row(entry)
    return dict(entry)


def reconcile(journal):
    """Rebuild covered cash accounts from opening positions and the journal."""
    totals = {key: account["opening"] for key, account in journal["accounts"].items()}
    for row in journal["entries"].values():
        amount = row["amount"]
        if type(amount) is not int or amount <= 0:
            return False
        if row["payer_external"] and not row["imported"]:
            if type(row["payer_before"]) is not int or row["payer_before"] < amount:
                return False
            if row["payer_before"] - amount != row["payer_after"]:
                return False
        if not row["payer_external"]:
            key = row["payer"]
            if totals[key] != row["payer_before"] or totals[key] < amount:
                return False
            totals[key] -= amount
            if totals[key] != row["payer_after"]:
                return False
        if row.get("payee_external"):
            if (row["payer_external"] or type(row["payee_before"]) is not int
                    or row["payee_before"] + amount != row["payee_after"]):
                return False
            continue
        key = row["payee"]
        if totals[key] != row["payee_before"]:
            return False
        totals[key] += amount
        if totals[key] != row["payee_after"]:
            return False
    return totals == {key: row["balance"] for key, row in journal["accounts"].items()}
