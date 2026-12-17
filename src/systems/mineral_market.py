"""Ceres concession procurement; finite geology and funded, dated deliveries."""

from copy import deepcopy

from . import economic_ledger as ledger

FILE = "CERES_MINERALS_2387.json"
KEY = "mineral_market"
ESCROW = "Ceres:mineral_escrow"
PERMITS = "Ceres:concession_service_receipts"
WORK = "Ceres:extraction_service_receipts"
NOTICE_LIMIT = 8


def install(m, s, cfg, day):
    if not m or KEY in m or not cfg:
        return
    limits = ("open_below_ore", "workshop_cash_reserve", "stock_target", "min_grade",
              "max_unit_bid", "max_part_markup")
    terms = ("opening", "reserve", "permit", "lot_limit", "grade", "days", "work_cost", "ask")
    for number in limits:
        if type(cfg[number]) is not int or cfg[number] <= 0:
            raise ValueError(f"Invalid mineral market limit: {number}")
    identifiers, accounts = set(), {ESCROW, PERMITS, WORK, *m["cfg"]["operating_accounts"].values()}
    for site in cfg["sites"]:
        if (any(type(site[k]) is not int or site[k] <= 0 for k in terms)
                or site["id"] in identifiers or site["account"] in accounts
                or site["days"] % 5 or site["ask"] <= site["work_cost"]
                or site["grade"] > 100 or not site["label"] or not site["capital_basis"]):
            raise ValueError("Invalid finite concession")
        identifiers.add(site["id"])
        accounts.add(site["account"])
    j = ledger.book(s)
    for key, basis in (
        (ESCROW, "Резерв покупателя под принятую к добыче, но ещё не поставленную руду."),
        (PERMITS, "Сбор за обследование и допуск на учтённом локальном участке."),
        (WORK, "Платежи подрядчиков за питание, обслуживание и добычные смены."),
    ):
        ledger.open_account(j, key, 0, basis)
    for site in cfg["sites"]:
        ledger.open_account(j, site["account"], site["opening"], site["capital_basis"])
    m[KEY] = {"cfg": deepcopy(cfg), "installed": day, "opened": None, "legacy_depleted": None,
              "orders": [], "notices": [], "ore": 0, "used": 0, "shortage_cycles": 0,
              "unit_cost": 0, "last_bought": 0, "paused_sites": [],
              "sites": {site["id"]: {"remaining": site["reserve"], "contracted": 0, "received": 0,
                                      "permitted": False} for site in cfg["sites"]}}


def notice(v, day, line):
    v["notices"] = (v["notices"] + [{"day": day, "text": line}])[-NOTICE_LIMIT:]


def receive(s, m, day, minute):
    v = m.get(KEY)
    if not v:
        return
    transit, received = [], []
    for order in v["orders"]:
        if order["due"] > day:
            transit.append(order)
            continue
        ledger.transfer(s.economic_ledger, order["id"] + ":accepted", ESCROW, order["seller"],
                        order["qty"] * order["ask"], minute,
                        "Принята фактическая поставка руды с участка", order["id"])
        received.append(order)
        v["ore"] += order["qty"]
        v["sites"][order["site"]]["received"] += order["qty"]
        notice(v, day, f"Принята руда: {order['label']}, партий {order['qty']}, цена {order['ask']} ₡ за партию.")
    v["orders"] = transit
    return received


def purchase(s, m, day, minute):
    v = m.get(KEY)
    if not v:
        return
    p = v["cfg"]
    primary = m["stock"]["belt_ore"]
    if v["opened"] is None and primary <= p["open_below_ore"]:
        v["opened"] = day
        notice(v, day, "Открыт приём заявок на руду: основная выработка близка к истощению.")
    if v["legacy_depleted"] is None and not primary:
        v["legacy_depleted"] = day
        notice(v, day, "Основная выработка исчерпана. Мастерским доступны только лом и руда по новым договорам.")
    if v["opened"] is None:
        return
    buyer = m["cfg"]["operating_accounts"]["belt"]
    j = s.economic_ledger
    underway = sum(o["qty"] for o in v["orders"])
    need = max(0, p["stock_target"] - primary - v["ore"] - m["stock"]["belt_scrap"] - underway)
    options = []
    for site in p["sites"]:
        sid = site["id"]
        rec = v["sites"][sid]
        if (not rec["remaining"] or rec.get("suspended") or sid in v["paused_sites"]
                or site["grade"] < p["min_grade"]):
            continue
        # The score is landed price plus time cost. Low on material: fast suppliers matter more.
        ask = site["ask"] + (p.get("scarcity_premium",3) if 2 * rec["remaining"] <= site["reserve"] else 0)
        stock = primary + v["ore"] + m["stock"]["belt_scrap"]
        urgency = 3 if stock < m["cfg"]["production"]["belt_batch_max"] else 1
        if ask <= p["max_unit_bid"]:
            options.append((ask + urgency * (site["days"] // 30), site["days"], sid, ask, site))
    bought, spend = 0, 0
    for _, delay, sid, ask, site in sorted(options):
        if not need:
            break
        rec = v["sites"][sid]
        seller = rec.get("owner", site["account"])
        permit = 0 if rec["permitted"] else site["permit"]
        budget = max(0, ledger.balance(j, buyer) - p["workshop_cash_reserve"])
        float_cash = max(0, ledger.balance(j, seller) - permit)
        qty = min(need, rec["remaining"], site["lot_limit"], budget // ask,
                  float_cash // site["work_cost"])
        if not qty:
            continue
        event = f"solar:mineral:{sid}:{day}"
        if permit:
            ledger.transfer(j, event + ":permit", seller, PERMITS, permit, minute,
                            "Оплачен первый допуск на конечную выработку", event)
            rec["permitted"] = True
        ledger.transfer(j, event + ":reserved", buyer, ESCROW, qty * ask, minute,
                        "Покупатель зарезервировал оплату партии руды", event)
        ledger.transfer(j, event + ":extract", seller, WORK, qty * site["work_cost"], minute,
                        "Подрядчик оплатил добычу партии", event)
        v["orders"].append({"id": event, "site": sid, "seller": seller, "qty": qty, "ask": ask,
                            "label": site["label"], "sent": day, "due": day + delay})
        rec["remaining"] -= qty
        rec["contracted"] += qty
        need -= qty
        bought += qty
        spend += qty * ask
        notice(v, day, f"Подряд получил участок «{site['label']}»: {qty} партий по {ask} ₡, срок {delay} суток.")
        if not rec["remaining"]:
            notice(v, day, f"Участок «{site['label']}» выработан. Уже заказанная руда остаётся в пути.")
    v["last_bought"] = bought
    if bought:
        v["unit_cost"] = (spend + bought - 1) // bought
    if need and not primary:
        v["shortage_cycles"] += 1
        if v["shortage_cycles"] == 1 or v["shortage_cycles"] % 6 == 0:
            notice(v, day, f"Закупка не покрыла спрос мастерских: не обеспечено партий руды — {need}.")
    else:
        v["shortage_cycles"] = 0


def mark_up(m):
    v = m.get(KEY)
    if not v or v["opened"] is None:
        return 0
    # Rising replacement cost and real stock pressure, not a random market ticker.
    pressure = max(0, 5 - m["stock"]["belt_parts"]) * m["cfg"].get("retail",{}).get("part_pressure_step",5)
    return min(v["cfg"]["max_part_markup"], v["unit_cost"] + pressure)


def overview(m):
    v = m.get(KEY)
    if not v or v["opened"] is None:
        return None
    return {"ore_in_stock": m["stock"]["belt_ore"] + v["ore"],
            "scrap_in_stock": m["stock"]["belt_scrap"],
            "inbound_ore": sum(r["qty"] for r in v["orders"]),
            "parts_markup": mark_up(m), "primary_exhausted": v["legacy_depleted"] is not None,
            "sources": [{"name": site["label"],
                         "status": ("выработан" if not v["sites"][site["id"]]["remaining"]
                                    else "приостановлен" if site["id"] in v["paused_sites"] or v["sites"][site["id"]].get("suspended")
                                    else "допущен" if v["sites"][site["id"]]["permitted"]
                                    else "не законтрактован")}
                        for site in v["cfg"]["sites"]]}


def check(s, m):
    v = m.get(KEY)
    if not v:
        return {}
    j = s.economic_ledger
    entries = j["entries"]
    return {
        "mineral_inventory": v["ore"] >= 0 and v["used"] >= 0
        and v["ore"] + v["used"] == sum(r["received"] for r in v["sites"].values()),
        "mineral_reserve": all(
            0 <= r["received"] <= r["contracted"] <= site["reserve"]
            and r["remaining"] + r["contracted"] == site["reserve"]
            and r["received"] + sum(o["qty"] for o in v["orders"] if o["site"] == site["id"]) == r["contracted"]
            for site in v["cfg"]["sites"] for r in (v["sites"][site["id"]],)),
        "mineral_escrow": ledger.balance(j, ESCROW) == sum(o["ask"] * o["qty"] for o in v["orders"])
        and len({o["id"] for o in v["orders"]}) == len(v["orders"])
        and all(o["id"] + ":accepted" not in entries
                and entries.get(o["id"] + ":reserved", {}).get("amount") == o["ask"] * o["qty"]
                and o["id"] + ":extract" in entries for o in v["orders"]),
    }
