"""Ceres workshop contractors co-pay for physically accepted ST-07 rations."""
from . import economic_ledger as ledger, freight_dividend

KEY = "ceres_ration_cofinance"
FLAG = "NEXUS_CERES_RATION_COFINANCE_PILOT"
FREIGHT_FLAG = "NEXUS_CERES_WORKSHOP_FREIGHT_PILOT"
FREIGHT = "st07:inputs:"
TRANSIT = "ST07:nutrient_transit_escrow"
WATER_FLAG = "NEXUS_CERES_WORKSHOP_WATER_PILOT"
TREAT = "ceres:water-loop:treat:"
WATER_SERVICE = "Ceres:st07_water_service_receipts"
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
    if terms.get("nutrient_freight"):
        m[KEY]["freight"] = {"held": 0, "returned": 0}
    if terms.get("water_service"):
        m[KEY]["water_paid"] = 0


def available(s, m):
    book = m[KEY]
    freight = book.get("freight", {})
    used = book["paid"] + freight.get("held", 0) - freight.get("returned", 0) + book.get("water_paid", 0)
    earned_share = book["earned"] * m["cfg"][KEY]["receipt_pct"] // 100
    return min(ledger.balance(s.economic_ledger, SPONSOR), earned_share - used)


def may_buy_inputs(s, m, cost):
    book = m.get(KEY, {})
    # One physically useful lot and a separately affordable later harvest.
    # Don't book capital projects or water treatment through this account.
    return ("freight" in book and m["ceres_water_loop"]["installed"] is not None
            and m["ceres_local_food"]["water"] * 2 >= m["cfg"]["ceres_nutrient_corridor"]["lot"]
            and available(s, m) >= cost + m["cfg"]["ceres_local_food"]["crop_cost"])


def count_freight(m, leg, amount):
    m[KEY]["freight"][leg] += amount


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
    if not 0 < needed <= min(config["cycle_cap"], available(s, m)):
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
    earned_cash = paid = cycles = held = returned = treated_cash = 0
    last = None
    def phase(k):
        # Refund at dawn; rations before work; terminal closes after work.
        if k.startswith(FREIGHT):
            return 0 if k.endswith(":refund") else 4
        if k.startswith(TREAT):
            return 3
        return 2 if k.startswith(WORK) else 1

    def supported(k, row):
        return (k.startswith((WORK, PREFIX)) or k.startswith((FREIGHT,TREAT)) and
                (row["payer"] == SPONSOR or row["payee"] == SPONSOR))

    entries = ((k, row) for k, row in j["entries"].items() if supported(k,row))
    for k, row in sorted(entries, key=lambda x: (x[1]["minute"], phase(x[0]))):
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
        if k.startswith(TREAT):
            if ("water_paid" not in book or installed is None or day <= installed
                    or (row["payer"], row["payee"]) != (SPONSOR, WATER_SERVICE)
                    or paid + held - returned + treated_cash + cash + m["cfg"]["ceres_local_food"]["crop_cost"]
                    > earned_cash * config["receipt_pct"] // 100):
                return {KEY: False}
            treated_cash += cash
            continue  # The water ledger checks the paid volume and its due date.
        if k.startswith(FREIGHT):
            if "freight" not in book or installed is None or day < installed:
                return {KEY: False}
            if (k.endswith(":hold") and (row["payer"], row["payee"]) == (SPONSOR, TRANSIT)
                    and paid + held - returned + treated_cash + cash + m["cfg"]["ceres_local_food"]["crop_cost"]
                    <= earned_cash * config["receipt_pct"] // 100):
                held += cash
            elif (k.endswith(":refund") and (row["payer"], row["payee"]) == (TRANSIT, SPONSOR)):
                returned += cash
            else:
                return {KEY: False}
            continue  # The route independently verifies each escrow reference and amount.
        invoice_key = f"{HARVEST}{day}"
        invoice = j["entries"].get(invoice_key)
        if (installed is None or day <= installed or k != f"{PREFIX}{day}"
                or row["payer"] != SPONSOR or row["payee"] != operator
                or row["reference"] != invoice_key or not invoice
                or invoice["minute"] != row["minute"]
                or invoice["payer_before"] != row["payee_after"]
                or not 0 < cash <= config["cycle_cap"]
                or paid + held - returned + treated_cash + cash > earned_cash * config["receipt_pct"] // 100):
            return {KEY: False}
        paid += cash
        cycles += 1
        last = {"day": day, "workshop": cash, "operator": invoice["amount"] - cash}
    expected = {"earned": earned_cash, "paid": paid, "cycles": cycles, "last": last}
    if config.get("nutrient_freight"):
        expected["freight"] = {"held": held, "returned": returned}
    if config.get("water_service"):
        expected["water_paid"] = treated_cash
    return {KEY: book == expected and 0 <= returned <= held}
