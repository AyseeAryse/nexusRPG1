"""Operational lunar reserve fed by the existing critical shipment and workshops."""

from . import charter_budget, economic_scale, critical_shipment, market_network, polar_procurement, solar_exchange, supply, lunar_service_review, lunar_recovery

KEY = "lunar_filters"
SOURCE = "Резерв фильтров · Южнополярная колония"
QUESTIONS = {"что с фильтрами", "сколько фильтров", "сколько фильтров в резерве",
             "прочитать сводку фильтров", "посмотреть запас фильтров"}


def install(e, day):
    s = e.state
    if KEY in s.citylife or (s.corridor or {}).get("mvp"):
        return
    catalog = supply.data(e.kb, "citylife_2387")
    cfg = economic_scale.shape(s, "lunar", catalog.get(KEY))
    content = e.kb.get_file(critical_shipment.CONTENT_FILE)
    districts = s.citylife.get("districts", {})
    if not cfg or not content or not all(u["zone"] in districts for u in cfg["users"]) or cfg["hub"] not in districts:
        return
    start = content["initial_reserve"]
    # Old slots have no historical ledger. An already-arrived story shipment
    # predates this reserve and must not be issued again.
    old = s.critical_shipment or {}
    if old.get("stage") == "arrived" and "opened_minute" not in old:
        # A completed standalone episode hands off its real closing reserve
        # when free play begins, but never imports its delivery a second time.
        start = critical_shipment.player_view(old, content)["reserve"]
    district_names = {u["zone"]: catalog["zones"][u["zone"]]["district"] for u in cfg["users"]}
    s.citylife[KEY] = {
        **cfg, "district_names": district_names, "stock": start, "initial": start, "opened_day": day,
        "remanufactured": 0, "received": 0, "issued": 0,
        "registered": old.get("stage") == "arrived",
        "reports": [],
    }


def hull_capacity(firm):
    return max(1, 3 - firm["queue"] // 5)


def preparation_site(s, zone):
    w = s.citylife.get(KEY)
    if not w or zone["key"] != w["hub"]:
        return None
    firm = s.citylife["districts"][w["hub"]]["firms"][w["workshop"]]
    if firm["queue"] >= 6 and w["stock"] + hull_capacity(firm) < len(w["users"]):
        return w["workshop"]
    return None


def inbound(s, w, content, cutoff):
    p = s.critical_shipment or {}
    if w["registered"] or not content or "opened_minute" not in p or p.get("stage") != "arrived":
        return 0
    route = content["routes"][p["route"]]
    arrived = p["opened_minute"] + (
        critical_shipment.dispatch_days(p, route) + content["voyage_days"]
    ) * critical_shipment.MINUTES_PER_DAY
    # Catch-up can see the final story stage while settling earlier mornings.
    # Use the actual arrival date, not the stage alone, at each historical cutoff.
    if arrived > cutoff:
        return 0
    w["registered"] = True
    w["story_receipt"] = {"day": cutoff // critical_shipment.MINUTES_PER_DAY, "units": route["delivered"]}
    return route["delivered"]


def settle(s, day, block, content=None, extra_shift=False):
    w = s.citylife.get(KEY)
    if not w or day - w["opened_day"] < supply.BLOCK:
        return
    districts = s.citylife["districts"]
    b = districts[w["hub"]]["firms"][w["workshop"]]
    old = w["stock"]
    delivered = inbound(s, w, content, day * critical_shipment.MINUTES_PER_DAY + 480)
    delivered += market_network.received_filters(s, day)
    stock = old + delivered
    requested = min(max(0, w["reserve_target"] - stock),
                   hull_capacity(b) + min(2, b["jobs"]) + int(extra_shift))
    sorted_lot = lunar_recovery.fund(s, s.solar_exchange, day,
                                   day * critical_shipment.MINUTES_PER_DAY + 480,
                                   min(requested, max(0, len(w["users"]) - stock)))
    feasible = solar_exchange.repair_capacity(s, requested)
    repaired = polar_procurement.repair(s, feasible, day * critical_shipment.MINUTES_PER_DAY + 480, block)
    solar_exchange.repairs(s, repaired)
    stock += repaired
    # Fixed maintenance in existing districts; alternating order avoids a
    # permanent rich/poor district from a simple iteration artifact.
    users = w["users"]
    shift = (block - 1) % len(users)
    issued = min(stock, len(users))
    unserved = []
    queue = users[shift:] + users[:shift]
    queue, decision = lunar_service_review.settle(w, queue, issued, block, day * critical_shipment.MINUTES_PER_DAY + 480)
    commerce = market_network.active(s, day)
    if commerce and s.citylife.get(polar_procurement.KEY):
        co_pay = commerce["policy"]["lunar"]["maintenance_co_pay_per_issued"]
        for u in queue[:issued]:
            homes = districts[u["zone"]]["homes"]
            cost, rest = divmod(co_pay, len(homes))
            for i, h in enumerate(homes):
                h["filter_charge"] = cost + ((i - block) % len(homes) < rest)
    for u in queue[issued:]:
        area = districts[u["zone"]]
        area["firms"][u["site"]]["lost"] += 1
        base, rem = divmod(w["emergency_cost"], len(area["homes"]))
        for i, h in enumerate(area["homes"]):
            h["filter_emergency"] = base + (i < rem)
        unserved.append(u["zone"])
    w["received"] += delivered
    w["remanufactured"] += repaired
    w["issued"] += issued
    w["stock"] = stock - issued
    row = {
        "block": block, "day": day, "before": old, "stock": w["stock"],
        "received": delivered, "repaired": repaired, "issued": issued,
        "unserved": unserved, "affected": [w["district_names"][d] for d in unserved], "cost": len(unserved) * w["emergency_cost"],
        "extra_shift": bool(extra_shift),
    }
    if decision:
        row["civil_review"] = decision
    if sorted_lot:
        row["lunar_recovery"] = sorted_lot
    funding = s.citylife.get(polar_procurement.KEY, {}).get("repair_orders", {}).get(f"{polar_procurement.KEY}:repair:{block}", {})
    if funding.get("missed_assessments"):
        row["missed_assessments"] = funding["missed_assessments"]
    if funding.get("charter_arrears_paid"):
        row["charter_arrears_paid"] = funding["charter_arrears_paid"]
    if funding.get("base_appropriation_closed"):
        row["base_appropriation_closed"] = True
    if funding.get("reallocated"):
        row["charter_reallocation"] = True
    if requested > feasible:
        row["missing_repair_inputs"] = requested - feasible
    if feasible > repaired:
        row["unfunded_repairs"] = feasible - repaired
    w["reports"] = (w["reports"] + [row])[-supply.RECEIPTS:]


def visible(s):
    w = s.citylife.get(KEY)
    loc = s.current_location
    return bool(w and loc.get("planet") == "Луна" and loc.get("city") == w["city"])


def report(row):
    text = []
    tag = "inventory"
    if row["received"]:
        tag = "delivery"
        text.append(f"Из земного рейса зачислено в резерв: {row['received']}.")
    text.append(f"Восстановлено: {row['repaired']}. Выдано на плановые замены: {row['issued']}. Резерв: {row['before']} → {row['stock']}.")
    if row["unserved"]:
        if not row["received"]:
            tag = "delay"
        text.append(f"Отложено замен: {len(row['unserved'])} ({', '.join(row['affected'])}). "
                    f"Стоимость аварийного обслуживания: {row['cost']} ₡ до зачётов.")
    if row.get("household_paid") or row.get("household_arrears"):
        text.append(f"Аварийное обслуживание: оплачено {row['household_paid']} ₡; долг {row['household_arrears']} ₡.")
    if row.get("maintenance_paid") or row.get("maintenance_arrears"):
        text.append(f"Плановое обслуживание: в резерв поступило {row['maintenance_paid']} ₡; долг {row['maintenance_arrears']} ₡.")
    if row.get("missed_assessments"):
        text.append(f"Взносов по хартии не поступило вовремя: {row['missed_assessments']}.")
    if row.get("charter_arrears_paid"):
        text.append(f"Подписанты погасили просроченные целевые взносы: {row['charter_arrears_paid']} ₡. "
                    "Деньги зачислены на обслуживание, не на фрахт.")
    if row.get("civil_review"):
        text.append(lunar_service_review.statement(row["civil_review"]))
    if row.get("base_appropriation_closed"):
        text.append("Срок базовых взносов закончился. Старые обязательства не отменены; остаток на обслуживание сохраняется.")
    if row.get("charter_reallocation"):
        text.append("По мандату часть свободной сметы фрахта перенесли на обслуживание.")
    if salvage := row.get("lunar_recovery"):
        text.append(f"Мастерская оплатила сертификацию: {salvage['paid']} ₡ за одну партию лома. "
                    f"Сертифицировано ремонтных операций: {salvage['certified_operations']}; это не готовые модули.")
    if row.get("missing_repair_inputs"):
        text.append(f"Не хватило деталей для восстановления: {row['missing_repair_inputs']} мод.")
    if row.get("unfunded_repairs"):
        text.append(f"Целевая смета не покрыла восстановление: {row['unfunded_repairs']} мод.")
    if row["extra_shift"]:
        text.append("На восстановление выделили дополнительную смену.")
    return {**row, "id": f"lunar:filters:{row['block']}", "kind": tag, "source": SOURCE, "text": " ".join(text)}


def feed(s):
    return [report(row) for row in s.citylife[KEY]["reports"]] if visible(s) else []


def civil_review_notice(s):
    if not visible(s):
        return None
    w = s.citylife[KEY]
    request = w.get(lunar_service_review.KEY)
    if not request:
        return None
    district = w["district_names"][request["zone"]]
    return (f"Заявка района «{district}» принята к ближайшей гражданской сверке; "
            "распределение ещё не изменилось.")


def view(s):
    if not visible(s):
        return None
    w = s.citylife[KEY]
    text = f"Сменных модулей в резерве: {w['stock']}. Плановые замены сверяют каждые пять суток."
    if (s.critical_shipment or {}).get("stage") == "arrived" and not w["registered"]:
        text += " Земной рейс принят, но груз ещё не зачислен в резерв."
    if notice := civil_review_notice(s):
        text += " " + notice
    sponsors = charter_budget.public_sponsors(s)
    if sponsors:
        text += (f"Дополнительная программа подписантов: получено {sponsors['paid']} из "
                 f"{sponsors['assessed']} ₡, просрочка {sponsors['arrears']} ₡.")
    base_close = s.citylife.get(charter_budget.KEY, {}).get("base_closed_on")
    if base_close is not None:
        text += f" Срок базовых взносов окончен (день {base_close}); новый взнос не начисляется."
    return {"stock": w["stock"], "reports": feed(s), "text": text,
            **({"additional_charter_funding": sponsors} if sponsors else {})}


def prompt(s):
    v = view(s)
    if not v:
        return []
    rows = [SOURCE + " · подтверждено. " + v["text"]]
    if v["reports"]:
        latest = v["reports"][-1]
        rows.append(latest["text"])
        if not latest["received"]:
            last_arrival = next((r for r in reversed(v["reports"][:-1]) if r["received"]), None)
            if last_arrival is not None:
                age = latest["day"] - last_arrival["day"]
                rows.append(
                    f"История, не новая поставка: за {age} сут. до текущей сводки. "
                    f"Из земного рейса зачислено в резерв: {last_arrival['received']}."
                )
    if v.get("additional_charter_funding"):
        rows.append("Просрочка сама не отключает жизнеобеспечение. Не трактуй обещание денег как оплату; "
                    "погашение взноса не означает, что детали уже поступили или ремонт выполнен.")
    rows.append("Фильтры здесь — модули жизнеобеспечения, не рационы. "
                "Не придумывай прибытия и не называй задержку замен аварией всей колонии.")
    return rows
