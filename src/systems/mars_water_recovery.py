"""White Garden water service can co-fund finite physical spares, not the grower's cash."""

from . import earth_spares, economic_ledger as ledger, mars_ration_coop

KEY = "mars_water_recovery"
SOURCE = "WhiteGarden:water_and_grower_receipts"
LEG = ":water-recovery"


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
    operating_floor = terms["service_cycles"] * (crop - cfg[mars_ration_coop.KEY]["net_wages"])
    # This dedicated service account has no opening windfall. Re-add previous
    # commitments only to reconstruct earned turnover, not available cash.
    earned = service_cash + life["reserved"]
    authorised = earned * terms["receipt_pct"] // 100 - life["reserved"]
    return gap if gap <= min(service_cash - operating_floor, authorised) else 0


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
    cycles = terms["service_cycles"]
    floor = cycles * (m["cfg"]["production"]["mars_crop_operating_cost"]
                      - m["cfg"][mars_ration_coop.KEY]["net_wages"])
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

    return {"mars_water_recovery": (
        life["orders"] == len(rows) == len(by_order) <= terms["max_orders"]
        and moving.keys() <= by_order.keys()
        and life["last_day"] == (dates[-1] if dates else None)
        and all(b - a >= terms["cooldown_days"] for a, b in zip(dates, dates[1:]))
        and life["reserved"] == sum(row["amount"] for row in rows)
        and life["reserved"] <= (cash + life["reserved"]) * terms["receipt_pct"] // 100
        and life["paid"] == sum(row["amount"] for ref, row in by_order.items() if ref not in moving)
        and life["arrived"] == life["orders"] - len(moving)
        and all(row["payer"] == SOURCE and row["payee"] == escrow and row["payer_after"] >= floor
                and ref.startswith("solar:" + earth_spares.LANE + ":") and settled(ref, row)
                for ref, row in by_order.items())
    )}
