"""Settle player employment against existing industrial ration contractors."""
from . import economic_ledger as ledger, economic_scale, ration_finance

KEY = "industrial_payroll"
WALLET = "hero:wallet"
ASSIGNMENT = "funded_industrial_assignment"
COMPLETED = "industrial_assignment_completion"
ASSIGN_PREFIX = "industrial:assignment:"
ASSIGN_SUFFIX = ":assignment_escrow"


def employer(s, zone, index):
    if (zone != "ind" or not ration_finance.active(s)
            or s.economic_scale.get("preset", {}).get("id") != economic_scale.LIVING_PROFILE):
        return None
    return next((g for g in s.orbit["groups"] if g["site"] == index), None)


def floor(s, g):
    # Preserve the next levy and at least four lots of working capital.
    return g["levy"] + 4 * s.orbit["unit"]


def can_pay(s, g, amount):
    return (g is None or (not g["until"] and not s.citylife.get(KEY)
                          and ration_finance.balance(s, ration_finance.account_for(g)) >= floor(s, g) + amount))


def fund(s, g, amount, minute, kind):
    """Reserve before advancing the work clock; never debit a public fund."""
    if g is None:
        return True
    ref = f"industrial:payroll:{g['id']}:{kind}:{minute}"
    j = s.economic_ledger
    if not can_pay(s, g, amount) or any(ref + suffix in j["entries"] for suffix in (":hold", ":paid")):
        return False
    employer_cash = ration_finance.account_for(g)
    escrow = employer_cash + ":payroll_escrow"
    ledger.open_account(j, escrow, 0, "Промежуточная бронь оплаты работника на промышленном участке.")
    ledger.transfer(j, ref + ":hold", employer_cash, escrow, amount, minute,
                    "Бронь зарплаты из свободной оборотки подрядчика", ref)
    g["budget"] = ledger.balance(j, employer_cash)  # projection used by the existing tender
    s.citylife[KEY] = {"escrow": escrow, "ref": ref, "amount": amount}
    return True


def settle(s, minute):
    pending = s.citylife.get(KEY)
    if not pending:
        return False
    ref, escrow = pending["ref"], pending["escrow"]
    ledger.transfer(s.economic_ledger, ref + ":paid", escrow, WALLET, pending["amount"],
                    minute, "Оплата принятой работы героя на промышленном участке", ref,
                    recipient_wallet=s.character)
    del s.citylife[KEY]
    return True


def reserve_assignment(s, g, amount, minute, deadline):
    """The accepted quote is an obligation, even during a later cash squeeze."""
    ref = f"{ASSIGN_PREFIX}{g['id']}:{minute}"
    j = s.economic_ledger
    if not can_pay(s, g, amount) or ref + ":hold" in j["entries"]:
        return None
    payer = ration_finance.account_for(g)
    escrow = payer + ASSIGN_SUFFIX
    ledger.open_account(j, escrow, 0, "Бронь оплаты принятой разовой работы подрядчика.")
    ledger.transfer(j, ref + ":hold", payer, escrow, amount, minute,
                    "Бронь оплаты разового наряда из оборотки подрядчика", ref)
    g["budget"] = ledger.balance(j, payer)
    return {"ref": ref, "escrow": escrow, "payer": payer, "amount": amount, "deadline": deadline}


def refund_assignment(s, reservation):
    """Return unearned wages at the deadline, before the next tender."""
    ref, escrow, payer = (reservation[k] for k in ("ref", "escrow", "payer"))
    j = s.economic_ledger
    ledger.transfer(j, ref + ":expired", escrow, payer, reservation["amount"],
                    reservation["deadline"], "Истёкший наряд: бронь возвращена подрядчику", ref)
    g = next(g for g in s.orbit["groups"] if ration_finance.account_for(g) == payer)
    g["budget"] = ledger.balance(j, payer)


def settle_assignment(s, minute):
    reservation = s.citylife.get(COMPLETED)
    if not reservation:
        return False
    ref, escrow = reservation["ref"], reservation["escrow"]
    ledger.transfer(s.economic_ledger, ref + ":paid", escrow, WALLET, reservation["amount"],
                    minute, "Оплата принятого разового наряда", ref, recipient_wallet=s.character)
    del s.citylife[COMPLETED]
    return True


def audit_assignments(s):
    j = s.economic_ledger
    accounts = j.get("accounts", {})
    escrows = {key: 0 for key in accounts
               if key.startswith("Tokyo:ration_contractor:") and key.endswith(ASSIGN_SUFFIX)}
    pending = [r for r in ((s.citylife.get("task") or {}).get(ASSIGNMENT), s.citylife.get(COMPLETED)) if r]
    rows = {key: row for key, row in j.get("entries", {}).items() if key.startswith(ASSIGN_PREFIX)}
    if not (rows or pending or escrows):
        return {}
    holds = {row["reference"]: row for key, row in rows.items() if key.endswith(":hold")}
    valid = bool(holds) and len(pending) <= 1
    refs = {r["ref"]: r for r in pending}
    matched = set()
    for ref, hold in holds.items():
        escrow, payer = hold["payee"], hold["payer"]
        if (ref + ":hold" != hold["id"] or escrow not in escrows or escrow != payer + ASSIGN_SUFFIX
                or ref != f"{ASSIGN_PREFIX}{payer.rsplit(':', 1)[-1]}:{hold['minute']}"
                or hold["payer_external"] or hold.get("payee_external")):
            valid = False
            continue
        paid, refund = rows.get(ref + ":paid"), rows.get(ref + ":expired")
        r = refs.get(ref)
        matched.add(ref + ":hold")
        if sum(x is not None for x in (paid, refund, r)) != 1:
            valid = False
        elif r:
            valid &= ((r["amount"], r["escrow"], r["payer"]) == (hold["amount"], escrow, payer)
                      and r["deadline"] > hold["minute"])
            escrows[escrow] += r["amount"]
        else:
            entry, key, target = (paid, ":paid", WALLET) if paid else (refund, ":expired", payer)
            matched.add(ref + key)
            valid &= (entry["payer"] == escrow and entry["payee"] == target
                      and entry.get("payee_external", False) == bool(paid) and not entry["payer_external"]
                      and entry["reference"] == ref and entry["amount"] == hold["amount"]
                      and entry["minute"] > hold["minute"])
    return {"industrial_assignments": (valid and matched == rows.keys() and refs.keys() <= holds.keys()
                                       and all(accounts[k]["balance"] == amount for k, amount in escrows.items()))}


def audit(s):
    j = s.economic_ledger
    accounts = j.get("accounts", {})
    rows = j.get("entries", {})
    escrows = {key for key in accounts if key.startswith("Tokyo:ration_contractor:") and key.endswith(":payroll_escrow")}
    if not escrows and not s.citylife.get(KEY):
        return {}
    holds = {row["reference"]: row for key, row in rows.items()
             if key.startswith("industrial:payroll:") and key.endswith(":hold")}
    payments = {row["reference"]: row for key, row in rows.items()
                if key.startswith("industrial:payroll:") and key.endswith(":paid")}
    return {"industrial_payroll": (not s.citylife.get(KEY) and bool(holds)
                                   and holds.keys() == payments.keys()
                                   and all(accounts[key]["balance"] == 0 for key in escrows)
                                   and all(
        (paid := payments.get(row["reference"]))
        and paid["payer"] == row["payee"] and paid["payee"] == WALLET and paid.get("payee_external")
        and paid["reference"] == row["reference"] and paid["amount"] == row["amount"]
        and paid["minute"] > row["minute"] and row["payee"] in escrows
        for row in holds.values()))}
