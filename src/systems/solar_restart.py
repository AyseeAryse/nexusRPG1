"""One finite joint restart: physically reserved food, parts, and working cash."""

from . import economic_ledger as ledger, freight_tender as tender, mineral_market

KEY = "restart_compact"
ESCROW = "Solar:restart_working_cash_escrow"


def install(s, m):
    cfg = m["cfg"].get(KEY)
    if not cfg:
        return
    if (cfg["lots"] != 2 or not 0 < cfg["repay_pct"] <= 25
            or type(cfg["reserve_below_ore"]) is not int or cfg["reserve_below_ore"] < 0
            or not cfg["basis"] or cfg["reserve_meals"] != m["cfg"]["production"]["belt_food_to_run"]):
        raise ValueError("Invalid restart compact")
    ledger.open_account(s.economic_ledger, ESCROW, 0, cfg["basis"])
    m[KEY] = {"reserved": 0, "used": 0, "contract": None}


def unreserved_food(m):
    return m["stock"]["belt_food"] - m.get(KEY, {}).get("reserved", 0)


def no_parts_en_route(m):
    return not any(o["destination"] == "mars" and o["cargo"] == "parts" for o in m["orders"])


def crisis(m, belt_unfed):
    p, st = m["cfg"]["production"], m["stock"]
    return (m["mars_unfed"] > 0 and not st["mars_parts"] and no_parts_en_route(m)
            and (belt_unfed > p["belt_local_food"] - p["belt_food_to_run"]))


def meals(m, available):
    """Draw from real inventory only for a feasible cold-start shift."""
    r = m.get(KEY)
    if r is None or r["contract"]:
        return 0
    st, p = m["stock"], m["cfg"]["production"]
    r["trigger"] = crisis(m, p["belt_local_food"] - available)
    if not r["trigger"]:
        return 0
    if not r.get("prepared") or st["belt_parts"] >= m["cfg"][KEY]["lots"]:
        return 0
    required = max(0, p["belt_food_to_run"] - available)
    if r["reserved"] < required:
        return 0
    r["reserved"] -= required
    r["used"] += required
    return required


def reserve(m, food_shortage):
    r = m.get(KEY)
    if r is None or r["contract"] or food_shortage or m["stock"]["belt_ore"] > m["cfg"][KEY]["reserve_below_ore"]:
        return
    p = m["cfg"]["production"]
    surplus = max(0, unreserved_food(m) - p["belt_local_food"])
    r["reserved"] += min(surplus, m["cfg"][KEY]["reserve_meals"] - r["reserved"])


def proposal(s, m, cost, ore, safety_cash, day):
    """No draw on the protected meal stock without a funded material pathway."""
    r = m.get(KEY)
    if r is None:
        return
    cfg, st = m["cfg"], m["stock"]
    belt = cfg["operating_accounts"]["belt"]
    unit_cost = max(cfg["production"]["belt_reclaim_work_cost"], cfg["production"]["belt_ore_work_cost"])
    span = day - m["epoch"]
    service = cfg["maintenance"][tender.ROUTE]
    available = (m["wear"][tender.ROUTE] < service["wear_limit"]
                 and not any(route == tender.ROUTE and start <= span < end for route,start,end in cfg["closures"])
                 and tender.capacity(cfg, tender.ROUTE, span) >= cfg[KEY]["lots"])
    r["prepared"] = (available and ore + st["belt_scrap"] >= cfg[KEY]["lots"]
                     and ledger.balance(s.economic_ledger, belt) >= safety_cash + cost + unit_cost * cfg[KEY]["lots"])


def dispatch(s, m, cap, day, minute, parts_markup, maintenance_floor):
    r = m.get(KEY)
    if not r or r["contract"] or not r.get("trigger") or not no_parts_en_route(m):
        return None
    cfg = m["cfg"]
    num = cfg[KEY]["lots"]
    if cap < num or m["stock"]["belt_parts"] < num:
        return None
    # Never use the emergency agreement while a responsible operator's actual
    # overdue route maintenance is still open.
    if any(m["wear"][route] >= rule["wear_limit"] for route,rule in cfg["maintenance"].items()
           if rule["operator"] == "belt"):
        return None
    lane = next(x for x in cfg["lanes"] if x["route"] == tender.ROUTE and x["cargo"] == "parts")
    belt, mars = (cfg["operating_accounts"][key] for key in ("belt","mars"))
    harvest = cfg["production"]["mars_crop_operating_cost"]
    j = s.economic_ledger
    advance = max(0, harvest * 2 - ledger.balance(j, mars))
    if ledger.balance(j, belt) < maintenance_floor + advance:
        return None
    ref = f"solar:restart:{day}"
    claim = (lane["unit_price"] + parts_markup) * num + lane["freight"] + advance
    if advance:
        ledger.transfer(j, ref + ":hold", belt, ESCROW, advance, minute,
                        "Зарезервирован оборотный аванс под фактическую доставку пусковых деталей", ref)
    r["reserved"] = 0  # rejoin physical free inventory; do not discard it
    r["contract"] = {"ref": ref, "remaining": claim, "principal": claim, "advance": advance,
                     "started": day, "accepted": None, "paid": 0}
    m["stock"]["belt_parts"] -= num
    return {"id":ref, "seller":belt, "buyer":mars, "route":tender.ROUTE,
            "origin":"belt", "destination":"mars", "cargo":"parts", "qty":num,
            "sent":day, "due":day + lane["days"], "value":0, "freight":0,
            "restart":True, "handler":belt}


def accept(s, m, row, minute):
    c = m[KEY]["contract"]
    if c["ref"] != row["id"] or c["accepted"] is not None:
        raise ValueError("Invalid emergency acceptance")
    if c["advance"]:
        ledger.transfer(s.economic_ledger, row["id"] + ":advance", ESCROW, row["buyer"], c["advance"], minute,
                        "Перечислен аванс по принятому комплекту перезапуска", row["id"])
    c["accepted"] = row["due"]


def protected_working_cash(m):
    """Keep one financed growing cycle, an actually needed part, and overdue route service."""
    cfg = m["cfg"]
    protection = cfg["production"]["mars_crop_operating_cost"]
    if not m["stock"]["mars_parts"] and no_parts_en_route(m):
        lane = next(lane for lane in cfg["lanes"] if lane["route"] == tender.ROUTE and lane["cargo"] == "parts")
        ceiling = cfg.get("freight_tender", {}).get("premium_per_lot", {}).get(lane["id"], 0)
        protection += lane["unit_price"] + mineral_market.mark_up(m) + lane["freight"] + ceiling
    protection += sum(rule["service_cost"] for route, rule in cfg["maintenance"].items()
                      if rule["operator"] == "mars" and
                      m["wear"][route] >= rule["wear_limit"])
    return protection


def collect(s, m, row, minute):
    if KEY not in m or (row["origin"], row["destination"], row["cargo"]) != ("mars","belt","food"):
        return
    c = m[KEY]["contract"]
    if not c or c["accepted"] is None or row["sent"] < c["accepted"] or not c["remaining"]:
        return
    cfg = m["cfg"][KEY]
    scheduled = min(c["remaining"], row["value"] * cfg["repay_pct"] // 100)
    paid = scheduled
    floor = protected_working_cash(m) if cfg.get("protect_working_cash") else 0
    decision = None
    petition = c.get("petition")
    if floor and petition and petition["status"] == "filed" and minute >= petition["at"]:
        if minute >= petition["expires"]:
            petition["status"] = "expired"
        elif scheduled:
            if m["stock"]["mars_parts"] <= 1 or m["mars_unfed"]:
                petition["status"] = "approved"
                floor += m["cfg"]["production"]["mars_crop_operating_cost"]
            else:
                petition["status"] = "declined"
            petition["decided"] = minute
        if petition["status"] != "filed":
            decision = petition["status"]
    if floor:
        pay_capacity = max(0, ledger.balance(s.economic_ledger, row["seller"]) - floor)
        paid = min(scheduled, pay_capacity)
    if paid:
        ledger.transfer(s.economic_ledger, row["id"] + ":restart-setoff", row["seller"], row["buyer"], paid,
                        minute, "Погашение аванса из выручки за принятое продовольствие", c["ref"])
        c["remaining"] -= paid
        c["paid"] += paid
    if scheduled:
        if scheduled > paid:
            c["last_deferred"] = {"ref":row["id"], "minute":minute}
        return {"paid": paid, "deferred": scheduled - paid, "remaining": c["remaining"],
                **({"petition":decision} if decision else {})}
    return None


def check(s, m):
    r = m.get(KEY)
    if r is None:
        return {}
    c, j = r["contract"], s.economic_ledger
    pending = [row for row in m["orders"] if row.get("restart")]
    in_transit = c is not None and c["accepted"] is None
    held = c["advance"] if in_transit else 0
    paid = sum(row["amount"] for row in j["entries"].values()
               if c and row["reference"] == c["ref"] and row["id"].endswith(":restart-setoff"))
    return {"solar_restart_meals": 0 <= r["reserved"] <= min(m["stock"]["belt_food"],m["cfg"][KEY]["reserve_meals"]),
            "solar_restart_contract": ledger.balance(j, ESCROW) == held
            and len(pending) == int(in_transit)
            and (not c or c["principal"] == paid + c["remaining"] and c["paid"] == paid and c["remaining"] >= 0)}
