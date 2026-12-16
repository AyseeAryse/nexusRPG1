"""Settle player employment against existing industrial ration contractors."""
from . import economic_ledger as ledger, economic_scale, ration_finance

KEY = "industrial_payroll"
WALLET = "hero:wallet"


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
