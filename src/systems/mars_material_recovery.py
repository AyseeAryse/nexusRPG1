"""Paid recovery from the rejected half of used White Garden modules."""

from . import economic_ledger as ledger, mars_preventive_service as preventive

KEY = "mars_material_recovery"
SHOP = "Mars:white_garden_metallurgy_receipts"


def install(s, m):
    spec = m["cfg"].get(KEY)
    if not spec:
        return
    if (type(spec["rejects_per_part"]) is not int or spec["rejects_per_part"] < 3
            or type(spec["cost"]) is not int or spec["cost"] <= 0 or not spec["basis"]):
        raise ValueError("Invalid White Garden materials contract")
    m[KEY] = {"rejects": 0, "started": 0, "certified": 0, "due": None}
    ledger.open_account(ledger.book(s), SHOP, 0, spec["basis"])


def scrap(m, count):
    # The even-numbered losses are already ordinary scrap, never also rejects.
    if KEY in m:
        m[KEY]["rejects"] += 1
        count(m, "retained_mars_rejects", 1)


def certify(m, day, count):
    state = m.get(KEY)
    if not state or state["due"] is None or day < state["due"]:
        return False
    state["due"] = None
    state["certified"] += 1
    m["stock"]["mars_parts"] += 1
    count(m, "remade_mars_parts", 1)
    return True


def start(s, m, day, minute):
    state = m.get(KEY)
    if not state or state["due"] is not None:
        return False
    st, cfg, j = m["stock"], m["cfg"], s.economic_ledger
    spec, due = cfg[KEY], day + cfg["cycle_days"]
    if (state["rejects"] < spec["rejects_per_part"] or st["mars_parts"]
            or (cfg.get("mars_reclaim") and st["mars_scrap"])
            or any(r["destination"] == "mars" and r["cargo"] == "parts" and r["due"] <= due
                   for r in m["orders"])):
        return False
    operator = cfg["operating_accounts"]["mars"]
    crop = cfg["production"]["mars_crop_operating_cost"]
    maintenance = sum(rule["service_cost"] for rule in cfg["maintenance"].values() if rule["operator"] == "mars")
    # One plant and one route service must still be payable, even after paying
    # for already booked ordinary trade. Never schedule repair for a full silo.
    p = cfg["production"]
    if (st["mars_food"] >= p["mars_storage_limit"] + p["mars_local_food"]
            or ledger.balance(j, operator) < spec["cost"] + crop + maintenance):
        return False
    ref = f"solar:mars-materials:{day}"
    ledger.transfer(j, ref, operator, SHOP, spec["cost"], minute,
                    "Белый Сад: оплачены сортировка, переплавка и испытания списанных корпусов", ref)
    state["rejects"] -= spec["rejects_per_part"]
    state["started"] += 1
    state["due"] = due
    return True


def public(m):
    if (state := m.get(KEY)) is None:
        return None
    return {"discarded_cores": state["rejects"], "certified": state["certified"],
            "inspection_day": None if state["due"] is None else state["due"] - m["epoch"]}


def check(s, m):
    if not (state := m.get(KEY)):
        return {}
    spec, t = m["cfg"][KEY], m["totals"]
    rejects = t.get("retained_mars_rejects", 0)
    used = m.get(preventive.KEY, {}).get("retired", t.get("used_mars_parts", 0))
    return {
        "mars_rejected_cores": rejects == (used + 1) // 2
        and state["rejects"] == rejects - state["started"] * spec["rejects_per_part"] >= 0,
        "mars_certified_parts": state["certified"] == t.get("remade_mars_parts", 0)
        and state["started"] == state["certified"] + int(state["due"] is not None),
        "mars_materials_paid": ledger.balance(s.economic_ledger, SHOP) == state["started"] * spec["cost"],
    }
