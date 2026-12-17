"""Ceres workshop contractors co-pay for physically accepted ST-07 rations."""
from . import economic_ledger as ledger, freight_dividend

KEY = "ceres_ration_cofinance"
FLAG = "NEXUS_CERES_RATION_COFINANCE_PILOT"
SPONSOR = "Ceres:energy_and_workshop_receipts"
PREFIX = "ceres:st07-workshop-cofinance:"
WORK = "solar:workshop:"
HARVEST = "ceres:local-food:harvest:"


def install(m):
    terms = m["cfg"].get(KEY)
    if terms is None:
        return
    if ("ceres_water_loop" not in m
            or type(terms["receipt_pct"]) is not int or not 1 <= terms["receipt_pct"] <= 25
            or type(terms["cycle_cap"]) is not int
            or not 0 < terms["cycle_cap"] <= m["cfg"]["ceres_local_food"]["crop_cost"]
            or not terms["basis"]):
        raise ValueError("Invalid ST-07 ration cofinance terms")
    m[KEY] = {"earned": 0, "paid": 0, "cycles": 0, "last": None}


def earned(m, amount):
    if book := m.get(KEY):
        book["earned"] += amount


def cover(s, m, operator, day, minute, invoice):
    """Only fill the shortfall on this accepted production cycle, never fund survey/fit."""
    book = m.get(KEY)
    if book is None or (installed := m["ceres_water_loop"]["installed"]) is None or day <= installed:
        return False
    j, config = s.economic_ledger, m["cfg"][KEY]
    if f"{PREFIX}{day}" in j["entries"] or f"{HARVEST}{day}" in j["entries"]:
        return False
    floor = freight_dividend.protected_cash(m)
    free = max(0, ledger.balance(j, operator) - floor)
    needed = invoice - free
    available = min(config["cycle_cap"], ledger.balance(j, SPONSOR),
                    book["earned"] * config["receipt_pct"] // 100 - book["paid"])
    if not 0 < needed <= available:
        return False
    ledger.transfer(j, f"{PREFIX}{day}", SPONSOR, operator, needed, minute,
                    "Доля заработка мастерских в оплате принятых пайков своей смене",
                    f"{HARVEST}{day}")
    book["paid"] += needed
    book["cycles"] += 1
    book["last"] = {"day": day, "workshop": needed, "operator": invoice - needed}
    return True


def public(m):
    if (book := m.get(KEY)) is None:
        return None
    return {"paid": book["paid"], "cycles": book["cycles"],
            "last": {**book["last"], "day": book["last"]["day"] - m["epoch"]} if book["last"] else None}


def check(s, m):
    book = m.get(KEY)
    if book is None:
        return {}
    config, j = m["cfg"][KEY], s.economic_ledger
    operator = m["cfg"]["operating_accounts"]["belt"]
    installed = m["ceres_water_loop"]["installed"]
    earned_cash = paid = cycles = 0
    last = None
    entries = ((k, row) for k, row in j["entries"].items() if k.startswith((WORK, PREFIX)))
    # The workshop works only after the rations have been issued. Its earnings
    # at the same minute aren't yet eligible for that harvest.
    for k, row in sorted(entries, key=lambda x: (x[1]["minute"], x[0].startswith(WORK))):
        day, minute = divmod(row["minute"], 1440)
        if minute != 480 or any(row.get(key) for key in ("imported", "payer_external", "payee_external")):
            return {KEY: False}
        cash = row["amount"]
        if k.startswith(WORK):
            if (k != f"{WORK}{day}" or row["payer"] != operator
                    or row["payee"] != SPONSOR or row["reference"] != k):
                return {KEY: False}
            earned_cash += cash
            continue
        invoice_key = f"{HARVEST}{day}"
        invoice = j["entries"].get(invoice_key)
        if (installed is None or day <= installed or k != f"{PREFIX}{day}"
                or row["payer"] != SPONSOR or row["payee"] != operator
                or row["reference"] != invoice_key or not invoice
                or invoice["minute"] != row["minute"]
                or invoice["payer_before"] != row["payee_after"]
                or not 0 < cash <= config["cycle_cap"]
                or paid + cash > earned_cash * config["receipt_pct"] // 100):
            return {KEY: False}
        paid += cash
        cycles += 1
        last = {"day": day, "workshop": cash, "operator": invoice["amount"] - cash}
    return {KEY: book == {"earned": earned_cash, "paid": paid, "cycles": cycles, "last": last}}
