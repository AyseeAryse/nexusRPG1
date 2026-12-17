"""Paid one-cycle servicing of a fitted White Garden module; no inventory output."""

from . import economic_ledger as ledger

KEY = "mars_preventive_service"
SHOP = "Mars:white_garden_test_bench"
PRESERVE_FLAG = "NEXUS_MARS_SPARE_PRESERVATION_PILOT"


def install(s, m):
    cfg = m["cfg"].get(KEY)
    if not cfg:
        return
    if (type(cfg["cost"]) is not int or cfg["cost"] <= 0 or not cfg["basis"]
            or type(cfg.get("hold_spares", 0)) is not int or cfg.get("hold_spares", 0) not in (0, 1)):
        raise ValueError("Invalid White Garden preventive service terms")
    ledger.open_account(ledger.book(s), SHOP, 0, cfg["basis"])
    m[KEY] = {"due": None, "paid": 0, "reused": 0, "expired": 0, "retired": 0}


def available(m, day):
    return KEY in m and m[KEY]["due"] == day


def book(s, m, day, minute):
    """The previous harvest paid for one installation; at most one spare may be held."""
    if KEY not in m:
        return False
    book, cfg = m[KEY], m["cfg"]
    if book["due"] is not None or m["totals"].get("used_mars_parts", 0) != book["retired"] + 1:
        return False
    due = day + cfg["cycle_days"]
    if m["stock"]["mars_parts"] > cfg[KEY].get("hold_spares", 0) or any(r["destination"] == "mars" and r["cargo"] == "parts"
                                      and r["due"] <= due for r in m["orders"]):
        return False
    cost = cfg[KEY]["cost"]
    buyer = cfg["operating_accounts"]["mars"]
    keep = cfg["production"]["mars_crop_operating_cost"] + sum(
        row["service_cost"] for row in cfg["maintenance"].values() if row["operator"] == "mars")
    if ledger.balance(s.economic_ledger, buyer) < cost + keep:
        return False
    ref = f"solar:mars-preventive:{day}"
    ledger.transfer(s.economic_ledger, ref, buyer, SHOP, cost, minute,
                    "Белый Сад: контроль износа и повторная калибровка установленного узла", ref)
    book["due"] = due
    book["paid"] += 1
    return True


def close(m, day, reused):
    book = m.get(KEY)
    if not book or book["due"] is None or book["due"] > day:
        return False
    assert not reused or book["due"] == day
    book["due"] = None
    book["reused" if reused else "expired"] += 1
    return True


def public(m):
    if (book := m.get(KEY)) is None:
        return None
    return {"cost": m["cfg"][KEY]["cost"], "reused": book["reused"], "expired": book["expired"],
            "hold_spares": m["cfg"][KEY].get("hold_spares", 0),
            "next_cycle": None if book["due"] is None else book["due"] - m["epoch"]}


def check(s, m):
    if not (book := m.get(KEY)):
        return {}
    pending = int(book["due"] is not None)
    used = m["totals"].get("used_mars_parts", 0)
    reused = book["reused"]
    return {
        "mars_service_physical": used == book["retired"] + pending
        and book["paid"] == reused + book["expired"] + pending <= used
        and m["totals"].get("recovered_mars_scrap", 0) == book["retired"] // 2,
        "mars_service_paid": ledger.balance(s.economic_ledger, SHOP) == book["paid"] * m["cfg"][KEY]["cost"],
    }
