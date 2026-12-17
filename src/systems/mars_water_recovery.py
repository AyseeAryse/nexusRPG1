"""White Garden water service can co-fund finite physical spares, not the grower's cash."""

from . import earth_spares, economic_ledger as ledger, mars_ration_coop

KEY = "mars_water_recovery"
SOURCE = "WhiteGarden:water_and_grower_receipts"
LEG = ":water-recovery"
SETTLEMENT = "mars_water_settlement"
SETTLEMENT_FLAG = "NEXUS_MARS_WATER_SETTLEMENT_PILOT"
POWER = "WhiteGarden:contracted_pump_service"


def operating_floor(m):
    cfg = m["cfg"]
    per_cycle = cfg["production"]["mars_crop_operating_cost"] - cfg[mars_ration_coop.KEY]["net_wages"]
    return cfg[KEY]["service_cycles"] * per_cycle


def _net_receipts(m, cash):
    if books := m.get(SETTLEMENT):
        return books["gross"] - books["paid"]
    return cash + m[KEY]["reserved"]


def install_settlement(s, m):
    terms = m["cfg"].get(SETTLEMENT)
    if not terms:
        return
    if KEY not in m:
        raise ValueError("Utility settlement requires water recovery policy")
    full_receipt = operating_floor(m) // m["cfg"][KEY]["service_cycles"]
    if (type(terms["cost"]) is not int or not 0 < terms["cost"] < full_receipt
            or not terms.get("basis")):
        raise ValueError("Invalid White Garden utility settlement")
    ledger.open_account(ledger.book(s), POWER, 0, terms["basis"])
    m[SETTLEMENT] = {"services": 0, "gross": 0, "paid": 0}


def settle(s, m, receipt, minute):
    books = m.get(SETTLEMENT)
    if books is None:
        return
    j = s.economic_ledger
    ref = receipt["id"]
    if (receipt["payee"] != SOURCE or receipt["payer"] != m["cfg"]["operating_accounts"]["mars"]
            or receipt["minute"] != minute or not ref.startswith("solar:harvest:")
            or j["entries"].get(ref) != receipt):
        raise ValueError("Utility expenses require the actual accepted production cycle")
    key = ref + ":pump-settled"
    if key in j["entries"]:
        return
    cost = m["cfg"][SETTLEMENT]["cost"]
    ledger.transfer(j, key, SOURCE, POWER, cost, minute,
                    "Оплачены насосы и местные технические смены по фактическому урожаю", ref)
    books["services"] += 1
    books["gross"] += receipt["amount"]
    books["paid"] += cost


def settlement_audit(s, m):
    books = m.get(SETTLEMENT)
    if books is None:
        return {}
    j = s.economic_ledger
    entries = j["entries"]
    cost = m["cfg"][SETTLEMENT]["cost"]
    op = m["cfg"]["operating_accounts"]["mars"]
    gross = paid = cycles = accepted = 0
    good = True
    for key, row in entries.items():
        if row["payee"] == SOURCE and key.startswith("solar:harvest:"):
            if row["payer"] != op or row.get("payee_external") or row["payer_external"] or row["imported"]:
                good = False
            accepted += 1
            gross += row["amount"]
        if row["payee"] != POWER:
            continue
        ref = row["reference"]
        receipt = entries.get(ref)
        if (key != ref + ":pump-settled" or not ref.startswith("solar:harvest:")
                or row["payer"] != SOURCE or row.get("payee_external") or row["payer_external"]
                or not receipt or receipt["payee"] != SOURCE or receipt["payer"] != op
                or receipt["minute"] != row["minute"] or row["amount"] != cost
                or row["payer_before"] != receipt["payee_after"] or row["imported"]):
            good = False
        paid += row["amount"]
        cycles += 1
    return {"mars_water_paid_services": good and cycles == accepted == books["services"]
            and gross == books["gross"] and paid == books["paid"] == cost * cycles
            and ledger.balance(j, POWER) == paid
            and ledger.balance(j, SOURCE) == gross - paid - m[KEY]["reserved"]}


def statement(s, m):
    books = m.get(SETTLEMENT)
    if books is None:
        return None
    cash = ledger.balance(s.economic_ledger, SOURCE)
    life = m[KEY]
    reserved = life["reserved"]
    floor = operating_floor(m)
    budget_limit = max(0, min(cash - floor, _net_receipts(m, cash) * m["cfg"][KEY]["receipt_pct"] // 100 - reserved))
    unbooked = min(m["cfg"][KEY]["max_orders"] - life["orders"], m["stock"]["earth_parts"])
    prices = m["cfg"][earth_spares.KEY]
    available = min(budget_limit, unbooked * (prices["unit_price"] + prices["freight"]))
    return {**books, "net": _net_receipts(m, cash), "minimum": floor, "budget_limit": budget_limit,
            "compatible_unbooked": unbooked, "available": available,
            "pending": reserved - life["paid"], "disbursed": life["paid"]}



def install(m):
    cfg = m["cfg"].get(KEY)
    if not cfg:
        return
    if (earth_spares.KEY not in m["cfg"] or mars_ration_coop.KEY not in m
            or any(type(cfg[k]) is not int or cfg[k] <= 0 for k in
                   ("max_orders", "receipt_pct", "cooldown_days", "service_cycles"))
            or cfg["receipt_pct"] > 50 or cfg["cooldown_days"] % m["cfg"]["cycle_days"]
            or not cfg.get("basis")):
        raise ValueError("Invalid White Garden utility recovery compact")
    m[KEY] = {"orders": 0, "reserved": 0, "arrived": 0, "paid": 0, "last_day": None}


def split(s, m, operator, budget, invoice):
    """Order has one priced lot; return only the real gap, without mutating state."""
    life = m.get(KEY)
    if not life or budget >= invoice:
        return 0
    cfg = m["cfg"]
    terms = cfg[KEY]
    if (life["orders"] >= terms["max_orders"]
            or (life["last_day"] is not None
                and m["last_day"] - life["last_day"] < terms["cooldown_days"])):
        return 0
    j = s.economic_ledger
    crop = cfg["production"]["mars_crop_operating_cost"]
    # Importing a part when the next grower shift cannot run just parks the asset.
    if ledger.balance(j, operator) < crop:
        return 0
    own = max(0, budget)
    gap = invoice - own
    service_cash = ledger.balance(j, SOURCE)
    floor = operating_floor(m)
    # This dedicated service account has no opening windfall. Re-add previous
    # commitments only to reconstruct earned turnover, not available cash.
    earned = _net_receipts(m, service_cash)
    authorised = earned * terms["receipt_pct"] // 100 - life["reserved"]
    return gap if gap <= min(service_cash - floor, authorised) else 0


def reserve(s, m, order, escrow, amount, minute):
    ledger.transfer(s.economic_ledger, order["id"] + LEG, SOURCE, escrow, amount, minute,
                    "Доля водной службы в аварийной поставке узла теплиц", order["id"])
    order["water_recovery"] = amount
    life = m[KEY]
    life["orders"] += 1
    life["reserved"] += amount
    life["last_day"] = order["sent"]


def receive(m, order):
    if part := order.get("water_recovery"):
        m[KEY]["arrived"] += order["qty"]
        m[KEY]["paid"] += part


def check(s, m, escrow):
    life = m.get(KEY)
    if not life:
        return {}
    j = s.economic_ledger
    terms = m["cfg"][KEY]
    entries = j["entries"]
    rows = [row for key, row in entries.items() if key.endswith(LEG)]
    moving = {o["id"]: o for o in m["orders"] if o.get("water_recovery")}
    cash = ledger.balance(j, SOURCE)
    floor = operating_floor(m)
    by_order = {row["reference"]: row for row in rows}
    dates = sorted(row["minute"] // 1440 for row in rows)
    prices = m["cfg"][earth_spares.KEY]

    def settled(ref, row):
        value, freight = entries.get(ref + ":value"), entries.get(ref + ":freight")
        deposit = entries.get(ref + ":reserve", {}).get("amount", 0)
        if order := moving.get(ref):
            return (not value and not freight and order["qty"] == 1
                    and order["water_recovery"] == row["amount"]
                    and order["value"] + order["freight"] == deposit + row["amount"])
        return (value and freight and value["payer"] == freight["payer"] == escrow
                and value["payee"] == earth_spares.SELLER and value["amount"] == prices["unit_price"]
                and freight["amount"] == prices["freight"]
                and deposit + row["amount"] == value["amount"] + freight["amount"])

    return {**settlement_audit(s, m), "mars_water_recovery": (
        life["orders"] == len(rows) == len(by_order) <= terms["max_orders"]
        and moving.keys() <= by_order.keys()
        and life["last_day"] == (dates[-1] if dates else None)
        and all(b - a >= terms["cooldown_days"] for a, b in zip(dates, dates[1:]))
        and life["reserved"] == sum(row["amount"] for row in rows)
        and life["reserved"] <= _net_receipts(m, cash) * terms["receipt_pct"] // 100
        and life["paid"] == sum(row["amount"] for ref, row in by_order.items() if ref not in moving)
        and life["arrived"] == life["orders"] - len(moving)
        and all(row["payer"] == SOURCE and row["payee"] == escrow and row["payer_after"] >= floor
                and ref.startswith("solar:" + earth_spares.LANE + ":") and settled(ref, row)
                for ref, row in by_order.items())
    )}
