"""White Garden can pay to refurbish one real local core, without a new mine."""

from . import economic_ledger as ledger

KEY = "mars_reclaim"
WORKSHOP = "Mars:hydroponic_remanufacture_receipts"


def install(s, m):
    cfg = m["cfg"].get(KEY)
    if cfg is None:
        return
    if (type(cfg["cost"]) is not int or cfg["cost"] < 1
            or type(cfg["cores_to_keep"]) is not int or cfg["cores_to_keep"] != 1
            or not cfg["basis"]):
        raise ValueError("Invalid White Garden remanufacture terms")
    ledger.open_account(ledger.book(s), WORKSHOP, 0, cfg["basis"])


def exportable(m, current):
    """Keep one physical core if no part will be here before the next harvest."""
    cfg = m["cfg"].get(KEY)
    if cfg is None or m["stock"]["mars_parts"]:
        return current
    next_day = m["next_cycle"]
    if any(row["destination"] == "mars" and row["cargo"] == "parts" and row["due"] <= next_day
           for row in m["orders"]):
        return current
    return max(0, current - cfg["cores_to_keep"])


def refurbish(s, m, day, minute, count):
    cfg = m["cfg"].get(KEY)
    st, j = m["stock"], s.economic_ledger
    if cfg is None or st["mars_parts"] or not st["mars_scrap"]:
        return 0
    mars = m["cfg"]["operating_accounts"]["mars"]
    book = m["cfg"]
    mandatory = sum(rule["service_cost"] for route, rule in book["maintenance"].items()
                    if rule["operator"] == "mars" and m["wear"][route] >= rule["wear_limit"])
    if ledger.balance(j, mars) < cfg["cost"] + book["production"]["mars_crop_operating_cost"] + mandatory:
        return 0
    ref = f"solar:mars-refurbish:{day}"
    ledger.transfer(j, ref, mars, WORKSHOP, cfg["cost"], minute,
                    "Белый Сад: оплачен ремонт одного восстановленного тепличного узла", ref)
    st["mars_scrap"] -= 1
    st["mars_parts"] += 1
    count(m, "refurbished_mars_parts", 1)
    return cfg["cost"]


def check(s, m):
    cfg = m["cfg"].get(KEY)
    if cfg is None:
        return {}
    j = s.economic_ledger
    return {"mars_refurbish_payments": ledger.balance(j, WORKSHOP)
            == cfg["cost"] * m["totals"].get("refurbished_mars_parts", 0)}
