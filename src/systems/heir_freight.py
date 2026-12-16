"""A corporate opening that books the existing Earth–Moon filter shipment."""

from . import citylife, critical_shipment, economic_scale, economic_ledger as ledger

KEY = "heir_freight"
EPISODE = KEY
PREFIX = "Совет · "
ORIGIN = "ORIGIN_EARTH_CORP_HEIR"
DAY = critical_shipment.MINUTES_PER_DAY
RESERVE = "sponsor:polar_filter_freight_reserve"
CARRIER = "SC9:polar_filter_freight_receipts"
WALLET = "hero:wallet"
PAYMENT = "polar_filter_freight:booking"
REFERENCE = "polar_filter_freight"
PURPOSE = "Бронь грузового окна Земля — Южнополярная колония"


def eligible(character):
    return character.get("origin") == ORIGIN and character.get("age", 30) >= 18


def install(e, now):
    content = e.kb.get_file(critical_shipment.CONTENT_FILE) or {}
    catalog = e.kb.get_file(citylife.FILE) or {}
    spec = economic_scale.shape(e.state, "heir", catalog.get(KEY))
    if not eligible(e.state.character) or not spec or not {"report", "rework", "decline"} <= content.get("routes", {}).keys():
        return None
    found = next(((geo, z) for geo, z in e.streets.items() if z["key"] == spec["zone"]), None)
    if not found:
        return None
    geo, zone = found
    room = next((r["address"] for site in zone["sites"] for r in site["rooms"] if r["id"] == spec["room"]), None)
    if not room:
        return None
    e._set_local_start(geo, room)
    c = e.state
    c.citylife[KEY] = {
        "version": 2, "owner": c.id, "minute": now, "expires": now + DAY,
        "geo": list(geo), "room": room, "mandate": None, "revision": 0,
        "cap": spec["mandate_cap"],
        "company_cost": spec["company_cost"], "personal_cost": spec["personal_cost"],
        "order": None, "notice": spec["notice"],
    }
    open_books(c, spec["company_reserve"], spec["reserve_basis"])
    c.critical_shipment = {"stage": "briefing", "route": None, "opened_minute": now, "broker": KEY}
    return spec["intro"]


def open_books(state, opening, basis):
    journal = ledger.book(state)
    ledger.open_account(journal, RESERVE, opening, basis)
    ledger.open_account(journal, CARRIER, 0, "Новые поступления TerraLogistics по этой броне; не касса всей компании.")
    return journal


def restore_books(state):
    """Import old NXR-03 openings, without recharging a saved wallet."""
    case = state.citylife.get(KEY)
    if not case or case["version"] >= 2:
        return
    order = case["order"] or {}
    amount = order.get("amount", 0)
    company = order.get("source") == "company"
    journal = open_books(state, case["cash"] + (amount if company else 0),
                         "Входящий остаток целевого резерва из старого сохранения NXR-03.")
    if amount and order.get("source") in {"company", "personal"}:
        payment = ledger.transfer(journal, PAYMENT, RESERVE if company else WALLET, CARRIER,
                                  amount, order["booked_minute"], PURPOSE, REFERENCE,
                                  imported_wallet_payment=not company)
        order.update(receipt_id=payment["id"])
    case["version"] = 2
    del case["cash"]


def active_order(state):
    case = state.citylife.get(KEY)
    p = state.critical_shipment
    return case, p if p and p.get("broker") == KEY else None


def view(e, now):
    s = e.state
    c, p = active_order(s)
    if not c or not p or c["owner"] != s.id:
        return None
    content = e.kb.get_file(critical_shipment.CONTENT_FILE)
    local = list(s.current_location.get(x) for x in citylife.GEO) == c["geo"] and s.current_location.get("place") == c["room"]
    actions = []
    pending = not p["route"] and now < c["expires"]
    mandate = c["mandate"]
    delegated = bool(mandate and mandate["scope"] == KEY and not mandate.get("used") and now < mandate["expires"])
    quote = c["company_cost"]
    journal = s.economic_ledger
    cash = ledger.balance(journal, RESERVE)
    receipt = journal["entries"].get(PAYMENT)
    opening = journal["accounts"][RESERVE]["basis"]

    def offer(op, label, minutes):
        if now + minutes <= c["expires"]:
            actions.append({"action": f"{PREFIX}{label} [{s.id}:{c['revision']}]", "label": label,
                            "op": op, "minutes": minutes})

    if pending and local and not e.combat_engine.in_combat and s.phase == "playing":
        if s.character.get("credits", 0) >= c["personal_cost"]:
            offer("personal", f"Оплатить первое окно из личных средств ({c['personal_cost']} ₡)", 10)
        if not mandate and now + 30 <= c["expires"] and cash >= quote and quote <= c["cap"]:
            offer("mandate", "Получить разовый мандат на перевозку", 20)
        if delegated and cash >= quote and quote <= mandate["cap"]:
            offer("company", f"Оплатить перевозку из бюджета компании ({quote} ₡)", 10)
    if pending and not e.combat_engine.in_combat and s.phase == "playing":
        offer("wait", "Не вмешиваться до закрытия брони", c["expires"] - now)
    route = content["routes"].get(p["route"]) if content else None
    reserve = s.citylife.get("lunar_filters", {})
    registered = reserve.get("story_receipt")
    reserve_receipt = None
    if registered:
        reserve_receipt = {"day": registered["day"] - citylife.day_at(c["minute"]), "units": registered["units"]}
    return {
        "title": "Чужая подпись", "actions": actions, "minutes_left": max(0, c["expires"] - now),
        "personal_cash": s.character.get("credits", 0), "company_cash": cash,
        "reserve_basis": opening, "receipt": dict(receipt) if receipt else None,
        "scope": "использован" if mandate and mandate.get("used") else "действует" if delegated and pending else "нет",
        "order": c["order"], "stage": p["stage"], "notice": c["notice"] if local and pending else None,
        "units": route["delivered"] if route else None,
        "reserve_receipt": reserve_receipt,
        "reserve_status": ("recorded" if reserve_receipt else "historical"
                           if reserve.get("registered") or not reserve else "pending"),
        "arrival_days": critical_shipment.dispatch_days(p, route) + content["voyage_days"] if route else None,
    }


def act(e, now, action):
    s = e.state
    current = view(e, now)
    choice = next((a for a in current["actions"] if a["action"] == action), None) if current else None
    if not choice:
        return None
    c, p = active_order(s)
    c["revision"] += 1
    op, duration = choice["op"], choice["minutes"]
    if op == "wait":
        return "Окно закрывается. Без распоряжения инспекция и диспетчер ведут партию обычным порядком.", duration
    if op == "mandate":
        c["mandate"] = {"cap": c["cap"], "expires": c["expires"], "scope": KEY, "used": False}
        return "Правление выдало право ровно на одну оплату этого рейса. Допуск модулей остаётся у инспектора.", duration
    if op == "personal":
        amount = c["personal_cost"]
        route, source = "report", "personal"
        text = "Ты оплатил первое окно из своего кошелька. Инспектор выпускает три годных модуля; четвёртый остаётся в карантине."
    else:
        amount = c["company_cost"]
        route, source = "rework", "company"
        text = "Мандат использован. Компания оплачивает следующее окно, чтобы инспектор успел принять исправную замену. Личный кошелёк не списан."
    payment = ledger.transfer(s.economic_ledger, PAYMENT,
                              WALLET if op == "personal" else RESERVE, CARRIER,
                              amount, now + duration, PURPOSE, REFERENCE,
                              wallet=s.character if op == "personal" else None)
    if op == "company":
        c["mandate"]["used"] = True
    c["order"] = {"source": source, "amount": amount, "booked_minute": now + duration,
                  "receipt_id": payment["id"]}
    p.update(route=route, participation="sponsored", stage="scheduled")
    return text, duration


def notice(state):
    """Bookkeeping for a board that closed without exercise of the mandate."""
    case, p = active_order(state)
    if case and p and p["route"] == "decline" and not case["order"]:
        case["order"] = {"source": "regular", "amount": 0, "booked_minute": case["expires"]}
        case["revision"] += 1


def facts(v):
    text = (f"Личный баланс: {v['personal_cash']} ₡. Резерв компании на этот рейс: {v['company_cash']} ₡. "
            f"Мандат: {v['scope']}. Допуск подписывает инспектор.")
    if v["order"]:
        source = {"personal": "личная оплата", "company": "оплата компанией", "regular": "штатная приёмка без доплаты"}
        text += f" Бронь: {source[v['order']['source']]}; модулей в рейсе: {v['units']}."
        text += (f" Рейс прибыл на {v['arrival_days']}-е сутки от начала дела." if v["stage"] == "arrived"
                 else f" Рейс ожидается на {v['arrival_days']}-е сутки от начала дела.")
        if v["reserve_receipt"]:
            receipt = v["reserve_receipt"]
            text += f" Зачислено в лунный резерв: {receipt['units']}, на {receipt['day']}-е сутки от начала дела."
        elif v["stage"] == "arrived" and v["reserve_status"] == "pending":
            text += " Зачисление в лунный резерв ещё не зарегистрировано."
        elif v["stage"] == "arrived":
            text += " Дата зачисления в лунный резерв не подтверждена."
    return text
