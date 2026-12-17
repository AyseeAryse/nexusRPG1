"""A public procurement docket, not permission to touch the buyer's funds."""

from . import citylife, earth_spares, economic_ledger as ledger

KEY = "garden_docket"
PREFIX = "Закупки Белого Сада · "
WINDOW = 120
MINUTES = 30
TERMINAL = {"accepted", "declined", "expired"}
MESSAGES = {
    "covered": "Поставка не требуется: есть узлы на складе или принятый к перевозке заказ.",
    "depot_empty": "Земной резерв исчерпан; новый заказ не оформлен.",
    "window_closed": "Нет доступного окна Земля ↔ Марс; новый заказ не оформлен.",
    "slots_taken": "Доступные места Земля ↔ Марс уже заняты первичными грузами; новый заказ не оформлен.",
    "service_due": "Маршрут ждёт оплаченного обслуживания; новый заказ не оформлен.",
    "working_floor": "Доступной сметы не хватает после защиты двух урожаев и обслуживания; новый заказ не оформлен.",
    "shipped": "Совместимые узлы отправлены. Это не приёмка и не новый урожай.",
}
DECISIONS = {
    "open": "Комиссия принимает предложения по размеру ближайшего заказа.",
    "filed": "Предложение зарегистрировано; порядок перевозок пока не изменился.",
    "accepted": "Комиссия ограничила одну отправку одной партией: остаток оборотки не ушёл за вторую.",
    "declined": "Комиссия сохранила две партии: продовольственного запаса не хватало ещё на один цикл.",
    "expired": "Разбор закрыт без изменения договора: до срока не было подходящего заказа на две партии.",
}


def status(s, m, lane, capacity, closed, quote):
    st = m["stock"]
    if st["mars_parts"] or any(o["destination"] == "mars" and o["cargo"] == "parts" for o in m["orders"]):
        return "covered"
    if not st["earth_parts"]:
        return "depot_empty"
    if closed:
        return "window_closed"
    terms = earth_spares.terms(m)
    if terms is None:
        return "service_due"
    if capacity <= 0:
        return "slots_taken"
    _, _, buyer, _, floor = terms
    if (ledger.balance(s.economic_ledger, buyer) < floor + lane["unit_price"] + lane["freight"]
            and quote(m, s, lane, capacity) is None):
        return "working_floor"
    return "eligible"


def cycle(s, m, lane, day, capacity, closed, quote, dispatch):
    """Repeat the normal quote on this tick; at most one actual order can change."""
    book = m.setdefault(KEY, {"last": None, "review": None})
    review = book["review"]
    reason = status(s, m, lane, capacity, closed, quote)
    changed = None
    if review and review["status"] not in TERMINAL and day >= review["deadline"]:
        review.update(status="expired", decided=day)
        changed = "expired"
    # Emerges from real shortage/offer, at most one case per window. A case
    # opening never blocks or delays the normal order.
    if (reason in {"eligible", "window_closed", "slots_taken", "working_floor", "service_due"}
            and (review is None or day >= review["deadline"] + m["cfg"]["cycle_days"])):
        review = {"id": day, "deadline": day + WINDOW, "status": "open"}
        book["review"] = review
        changed = "open"
    row = None
    if reason == "eligible":
        offered = quote(m, s, lane, capacity)
        if offered is None:
            raise ValueError("Unpriced eligible greenhouse order")
        if (review and review["status"] == "filed" and review["filed_minute"] <= day * 1440 + 480
                and offered["qty"] > 1):
            has_food = m["stock"]["mars_food"] >= m["cfg"]["production"]["mars_local_food"]
            changed = "accepted" if has_food else "declined"
            if has_food:
                capacity = min(capacity, 1)
            row = dispatch(m, s, lane, day, capacity)
            review.update(status=changed, decided=day, order=row["id"])
        else:
            row = dispatch(m, s, lane, day, capacity)
        reason = "shipped"
    event = None
    if book["last"] is None or book["last"]["reason"] != reason or changed:
        event = {"day": day, "reason": reason}
        if changed:
            event["decision"] = changed
        book["last"] = event
    return row, event


def access(e):
    s = e.state
    if (s.phase != "playing" or not s.solar_exchange or e.combat_engine.in_combat
            or s.character.get("age", 30) < 18):
        return False
    zone = e.streets.get(tuple(s.current_location.get(k) for k in citylife.GEO))
    if not zone or zone["key"] != s.solar_exchange["cfg"]["districts"]["mars"]:
        return False
    return any(n.get("resident","").rsplit("-",2)[0] == zone["key"]
               and n.get("trust",0) >= 2 and not n.get("grudge")
               for n in s.npc_registry.npcs.values())


def options(e):
    m = e.state.solar_exchange
    review = m.get(KEY, {}).get("review")
    if (not review or review["status"] != "open" or not access(e)
            or e._campaign_minute() + MINUTES >= review["deadline"] * 1440 + 480):
        return []
    return [{"title": "Предложить одну партию вместо двух в ближайшей закупке",
             "action": PREFIX + str(review["id"])}]


def route(e, action):
    if not action.startswith(PREFIX):
        return None
    match = next((choice for choice in options(e) if choice["action"] == action), None)
    if not match:
        return {"error":"Нет открытого разбора закупки или доверенного поручителя в Белом Саду.",
                "game_state":e._get_client_state()}
    s = e.state
    review = s.solar_exchange[KEY]["review"]
    review.update(status="filed", filed_minute=e._campaign_minute() + MINUTES)
    s.conversation_history.append({"role":"user","content":match["title"]})
    return e._finish_timed_action(match["title"],
        "Комиссия зарегистрировала предложение. Уже оформленные грузы не меняются; деньги не списаны этим действием.",
        MINUTES)


def public(m):
    book = m.get(KEY)
    if not book:
        return None
    review = book["review"]
    event = book["last"]
    return {"day": event["day"] - m["epoch"], "reason": MESSAGES[event["reason"]],
            "review": DECISIONS[review["status"]] if review else None,
            "deadline": review["deadline"] - m["epoch"] if review and review["status"] not in TERMINAL else None}
