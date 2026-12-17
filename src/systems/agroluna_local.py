"""Experimental NF31 refit from paid lunar returns, not independent new raw matter."""

from . import economic_ledger as ledger, polar_procurement as polar

KEY = "agroluna_local_refit"
FLAG = "NEXUS_AGROLUNA_LOCAL_REFIT_PILOT"
SERVICE = "NF31:lunar_refit_service"
PREFIX = "solar:nf31-local-refit:"
EXPORT = "moon_to_belt_reclaim"


def install(s, m):
    from .agroluna import KEY as farm

    plan = m["cfg"].get(KEY)
    if not plan:
        return
    if (farm not in m or any(type(plan[k]) is not int or plan[k] <= 0
                            for k in ("cost", "scrap_lots", "export_floor", "cycles", "restart_floor"))
            or not 0 < plan["cycles"] < m["cfg"][farm]["kit_life"]
            or plan["restart_floor"] < plan["cycles"] or not plan["basis"]
            or not any(lane["id"] == EXPORT for lane in m["cfg"]["lanes"])):
        raise ValueError("Invalid NF31 local refit programme")
    ledger.open_account(s.economic_ledger, SERVICE, 0, plan["basis"])
    m[KEY] = {"started": 0, "due": None, "ready": 0, "used": 0}


def certify(m, day):
    r = m.get(KEY)
    if not r or r["due"] is None or day < r["due"]:
        return False
    r["due"] = None
    r["ready"] += 1
    return True


def ready(m):
    return m.get(KEY, {}).get("ready", 0)


def use(m):
    if not ready(m):
        return 0
    r = m[KEY]
    r["ready"] -= 1
    r["used"] += 1
    return m["cfg"][KEY]["cycles"]


def scrap_used(m):
    return m.get(KEY, {}).get("started", 0) * m["cfg"].get(KEY, {}).get("scrap_lots", 0)


def replacement(m):
    """Use the real alternative scrap quote to pay the same owner."""
    lane = next(x for x in m["cfg"]["lanes"] if x["id"] == EXPORT)
    return lane["unit_price"] * m["cfg"][KEY]["scrap_lots"]


def fund(s, m, day, minute):
    from .agroluna import FARM, KEY as farm

    r = m.get(KEY)
    if r is None or r["due"] is not None or r["ready"] or m[farm]["opened"] is None:
        return None
    cfg, st, j = m["cfg"], m["stock"], s.economic_ledger
    plan = cfg[KEY]
    if (m[farm]["charges"] or st["moon_farm_kits"] or not st["moon_parts"] or not m["belt_unfed"]
            or st["moon_scrap"] - plan["scrap_lots"] < plan["export_floor"]):
        return None
    due = day + cfg["cycle_days"]
    if any(o["cargo"] == "farm_kits" and o["destination"] == "moon" and o["due"] <= due for o in m["orders"]):
        return None
    material, service = replacement(m), plan["cost"]
    floor = plan["restart_floor"] * cfg[farm]["cost"]
    if ledger.balance(j, FARM) < floor + material + service:
        return None
    ref = PREFIX + str(day)
    ledger.transfer(j, ref + ":material", FARM, polar.MAINTENANCE, material, minute,
                    "NF31 выкупил совместимый возвратный лом у прежнего поставщика", ref)
    ledger.transfer(j, ref + ":refit", FARM, SERVICE, service, minute,
                    "NF31 оплатил калибровку, работу и испытание лунной оснастки", ref)
    r["started"] += 1
    r["due"] = due
    st["moon_scrap"] -= plan["scrap_lots"]
    return {"paid": material + service, "scrap_lots": plan["scrap_lots"],
            "due": due - m["epoch"]}


def public(m):
    if r := m.get(KEY):
        return {"paid_refits": r["started"], "fitted": r["used"], "ready": r["ready"],
                "scrap_lots": scrap_used(m),
                "due": None if r["due"] is None else r["due"] - m["epoch"]}
    return None


def check(s, m):
    from .agroluna import FARM

    r = m.get(KEY)
    if r is None:
        return {}
    spec, j = m["cfg"][KEY], s.economic_ledger
    paid = {}
    for key, row in j["entries"].items():
        if not key.startswith(PREFIX):
            continue
        ref, kind = key.rsplit(":", 1)
        day = ref.removeprefix(PREFIX)
        if (not day.isascii() or not day.isdecimal() or len(day) > 12
                or kind not in ("material", "refit") or row["id"] != key
                or row["reference"] != ref or row["payer"] != FARM
                or row["minute"] != int(day) * 1440 + 480
                or any(row.get(k) for k in ("imported", "payer_external", "payee_external"))):
            return {"nf31_local_refit": False}
        target = (polar.MAINTENANCE, replacement(m)) if kind == "material" else (SERVICE, spec["cost"])
        if (row["payee"], row["amount"]) != target:
            return {"nf31_local_refit": False}
        paid.setdefault(int(day), set()).add(kind)
    return {"nf31_local_refit": len(paid) == r["started"] == r["ready"] + r["used"] + int(r["due"] is not None)
            and all(kinds == {"refit", "material"} for kinds in paid.values())
            and (r["due"] is None or bool(paid) and r["due"] == max(paid) + m["cfg"]["cycle_days"])
            and 0 <= r["ready"] <= 1 and r["used"] >= 0
            and ledger.balance(j,SERVICE) == r["started"] * spec["cost"]}
