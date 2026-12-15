"""Campaign cash subledger. Player wallet is still owned by the legacy engine."""

KEY = "economic_ledger"
CURRENCY = "credit"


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
             *, wallet=None, imported_wallet_payment=False):
    """Book both legs or neither. Repeating an identical event is a no-op."""
    if (type(amount) is not int or amount <= 0 or payer == payee or type(minute) is not int
            or minute < 0 or not all((event, purpose, reference))):
        raise ValueError("Invalid cash transfer")
    entry = {"id": event, "minute": minute, "currency": CURRENCY, "payer": payer,
             "payee": payee, "amount": amount, "purpose": purpose, "reference": reference,
             "payer_external": wallet is not None or imported_wallet_payment,
             "imported": imported_wallet_payment}
    entries = journal["entries"]
    if event in entries:
        if any(entries[event][key] != value for key, value in entry.items()):
            raise ValueError("Event id already used with different facts")
        return dict(entries[event])
    accounts = journal["accounts"]
    target = accounts[payee]
    if imported_wallet_payment:
        if wallet is not None:
            raise ValueError("Imported payments must not debit the live wallet")
        payer_before = None
    else:
        payer_before = wallet["credits"] if wallet is not None else accounts[payer]["balance"]
        if payer_before < amount:
            raise ValueError("Insufficient funds")
    payee_before = target["balance"]
    entry.update(payer_before=payer_before,
                 payer_after=None if payer_before is None else payer_before - amount,
                 payee_before=payee_before, payee_after=payee_before + amount)
    if wallet is not None:
        wallet["credits"] = entry["payer_after"]
    elif not imported_wallet_payment:
        accounts[payer]["balance"] = entry["payer_after"]
    target["balance"] = entry["payee_after"]
    entries[event] = entry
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
        key = row["payee"]
        if totals[key] != row["payee_before"]:
            return False
        totals[key] += amount
        if totals[key] != row["payee_after"]:
            return False
    return totals == {key: row["balance"] for key, row in journal["accounts"].items()}
