"""A funded emergency workshop process, not an alternative primary ore source."""

from . import economic_ledger as ledger, polar_procurement as polar

KEY = "lunar_recovery"
FLAG = "NEXUS_LUNAR_RECOVERY_PILOT"
SERVICE = "L01:certified_scrap_sorting_receipts"
PREFIX = "solar:lunar-recovery:"
EXPORT = "moon_to_belt_reclaim"


def install(s, m):
    cfg = m["cfg"].get(KEY)
    if cfg is None:
        return
    if (not all(type(cfg[k]) is int and cfg[k] > 0
                for k in ("cost", "slots", "export_floor", "days", "workshop_floor"))
            or cfg["slots"] >= m["cfg"]["production"]["lunar_repairs_per_part"]
            or cfg["days"] < 5 or cfg["days"] % 5 or not cfg["basis"]):
        raise ValueError("Invalid local scrap certification terms")
    if not any(lane["id"] == EXPORT and lane["from"] == "moon" and lane["cargo"] == "scrap"
               for lane in m["cfg"]["lanes"]):
        raise ValueError("Recycling must account for the existing export alternative")
    ledger.open_account(s.economic_ledger, SERVICE, 0, cfg["basis"])
    m[KEY] = {"last_day": None, "lots": 0}


def fund(s, m, day, minute, needed):
    """One uncommitted batch, cash paid before adding tested repair capacity."""
    if not m or not m["active"] or not (w := m.get(KEY)) or needed <= 0:
        return None
    cfg, st, j = m["cfg"][KEY], m["stock"], s.economic_ledger
    programme = s.citylife.get(polar.KEY)
    if not programme or polar.WORKSHOP not in j["accounts"] or polar.MAINTENANCE not in j["accounts"]:
        return None
    unit = programme["repair_unit_cost"]
    event = PREFIX + str(day)
    possible = min(needed - m["lunar_service_slots"], cfg["slots"],
                   ledger.balance(j, polar.MAINTENANCE) // unit)
    export_value = next(lane["unit_price"] for lane in m["cfg"]["lanes"] if lane["id"] == EXPORT)
    # The existing scrap quote is a conservative ceiling on foregone local
    # export income; use it even when the next freight slot is uncertain.
    if possible * unit <= cfg["cost"] + export_value:
        return None
    if (st["moon_parts"] or m["lunar_service_slots"] >= needed
            or st["moon_scrap"] <= cfg["export_floor"]
            or (w["last_day"] is not None and day < w["last_day"] + cfg["days"])
            or ledger.balance(j, polar.MAINTENANCE) < unit
            or ledger.balance(j, polar.WORKSHOP) < cfg["cost"] + cfg["workshop_floor"]
            or event in j["entries"]):
        return None
    ledger.transfer(j, event, polar.WORKSHOP, SERVICE, cfg["cost"], minute,
                    "Мастерская оплатила сортировку и испытание свободной партии лома", event)
    st["moon_scrap"] -= 1
    m["lunar_service_slots"] += cfg["slots"]
    w["last_day"] = day
    w["lots"] += 1
    return {"scrap_lots": 1, "certified_operations": cfg["slots"], "paid": cfg["cost"],
            "alternative_quote": export_value}


def lots(m):
    return m.get(KEY, {}).get("lots", 0)


def paid(m):
    return lots(m) * m["cfg"].get(KEY, {}).get("cost", 0)


def check(s, m):
    if not (r := m.get(KEY)):
        return {}
    cfg, j = m["cfg"][KEY], s.economic_ledger
    dates = []
    for key, row in j["entries"].items():
        if not key.startswith(PREFIX):
            continue
        raw = key.removeprefix(PREFIX)
        if (not raw.isascii() or not raw.isdecimal() or len(raw) > 12
                or row["id"] != key or row["reference"] != key or row["amount"] != cfg["cost"]
                or row["payer"] != polar.WORKSHOP or row["payee"] != SERVICE
                or any(row.get(k) for k in ("imported", "payer_external", "payee_external"))
                or row["minute"] != int(raw) * 1440 + 480):
            return {"lunar_recovery_payments": False}
        dates.append(int(raw))
    dates.sort()
    return {"lunar_recovery_payments": all(b-a >= cfg["days"] for a,b in zip(dates, dates[1:]))
            and len(dates) == r["lots"] and (dates[-1] if dates else None) == r["last_day"]
            and ledger.balance(j, SERVICE) == paid(m)}
