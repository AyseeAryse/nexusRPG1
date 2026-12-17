"""NXR-01: an academic hearing on the normal campaign clock; no AI authority."""

from src.world.location import normalize_location
from src.ai.scene_tone import choose

EPISODE = "academic_authorship"
CLERK_EPISODE = "academic_clerk"
DAY = 1440
# One shared schedule derived from the signed decision, not another clock.
ROSTER_OPEN = 10 * DAY
ROSTER_CLOSE = 30 * DAY
PREFIX = "Мыс · "
GEO = ("Земля", "Нью-Токио", "Академический мыс")


def start(state, catalog, content, now, *, clerk=False):
    zone = catalog.get(GEO)
    spec = content.get("academic_authorship")
    if not zone or not spec:
        return None
    rooms = {room["id"]: room["address"] for site in zone["sites"] for room in site["rooms"]}
    try:
        venue = {name: rooms[id_] for name, id_ in spec["rooms"].items()}
    except KeyError:
        return None
    state.current_location = normalize_location(dict(zip(("planet", "city", "district"), GEO), place=venue["hearing"]))
    trainee_id = spec["trainee_id"] if clerk else state.id
    clerk_id = state.id if clerk else spec["clerk_id"]
    state.citylife["academic_case"] = {
        "id": state.id,
        "title": spec["title"],
        "rooms": venue,
        "clerk": spec["clerk"],
        "chair": spec["chair"],
        "participants": {trainee_id: "trainee", spec["chair_id"]: "chair", clerk_id: "clerk"},
        "packet_travel": spec["packet_travel"],
        "packet_due": None,
        "packet_delivered": False,
        "roster_signed": False,
        "previous_day_log": spec["evidence"],
        "deadline": now + spec["hearing_in"],
        "extension": spec["extension"],
        "revision": 0,
        "seen_log": False,
        "submitted": False,
        "extension_requested": False,
        "decision": None,
        "practical": False,
    }
    return spec["clerk_intro"] if clerk else spec["intro"]


def role(case, actor):
    return case["participants"].get(actor, "visitor")


def advance(state, now):
    case = state.citylife.get("academic_case")
    if not case or case["decision"]:
        return
    due = case.get("packet_due")
    if due is not None and due < case["deadline"] and due <= now and not case["packet_delivered"]:
        case["packet_delivered"] = True
        case["revision"] += 1
    if now < case["deadline"]:
        return
    case["decision"] = {
        "author": case["submitted"],
        "signed_by": case["chair"],
        "minute": case["deadline"],
    }
    case["revision"] += 1


def roster(case, now):
    decision = case["decision"]
    if not decision:
        return None
    if not decision["author"]:
        return "ineligible"
    if case.get("roster_signed"):
        return "registered"
    if now >= decision["minute"] + ROSTER_CLOSE:
        return "closed"
    if now >= decision["minute"] + ROSTER_OPEN:
        return "open"
    return "scheduled"


def view(state, now):
    case = state.citylife.get("academic_case")
    if not case:
        return None
    loc = state.current_location
    local = tuple(loc.get(k) for k in ("planet", "city", "district")) == GEO
    participation = role(case, state.id)
    private = participation == "trainee"
    clerk = participation == "clerk"
    if not private and not local:
        return None
    place = loc.get("place") if local else None
    decision = case["decision"]
    access = None if not decision else ("approved" if decision["author"] else "blocked")
    actions = []

    def offer(op, label, minutes):
        actions.append({"action": f"{PREFIX}{label} [{case['id']}:{case['revision']}]", "label": label,
                        "op": op, "minutes": minutes})

    if private and not decision:
        if place == case["rooms"]["hearing"]:
            if not case["seen_log"]:
                offer("archive", "Идти к журналу телеметрии", 8)
            if case["seen_log"] and not case["submitted"] and now + 10 <= case["deadline"]:
                offer("submit", "Подать запись телеметрии секретарю", 10)
            if not case["extension_requested"] and now + 5 < case["deadline"]:
                offer("extension", "Попросить перенести слушание", 5)
        if place == case["rooms"]["archive"] and not case["seen_log"] and now + 7 < case["deadline"]:
            offer("read", "Открыть свою запись телеметрии", 7)
        if place == case["rooms"]["archive"]:
            offer("return", "Вернуться в зал слушаний", 8)
        offer("wait", "Дать слушанию пройти" if local else "Дождаться слушания", max(1, case["deadline"] - now))
    if clerk and not decision:
        if place == case["rooms"]["hearing"]:
            if case.get("packet_due") is None and now + 5 < case["deadline"]:
                offer("request_packet", "Запросить заверенную выписку у лаборатории", 5)
            if case.get("packet_delivered") and not case["submitted"] and now + 5 <= case["deadline"]:
                offer("register_packet", "Зарегистрировать выписку в деле", 5)
            if not case["extension_requested"] and not case["submitted"] and now + 5 < case["deadline"] - 15:
                offer("clerk_extension", "Перенести слушание по регламенту", 5)
            due = case.get("packet_due")
            if due is not None and now < due < case["deadline"] and not case.get("packet_delivered"):
                offer("wait_packet", "Дождаться ответа лаборатории", due - now)
        offer("wait", "Дать слушанию пройти", max(1, case["deadline"] - now))
    enrollment = roster(case, now)
    if (local and enrollment == "open" and private and case["practical"]
            and now + 5 <= decision["minute"] + ROSTER_CLOSE):
        if place == case["rooms"]["observatory"]:
            offer("sign_roster", "Записаться на следующую смену", 5)
        else:
            offer("observatory", "Идти к списку смен обсерватории", 8)
    if local and access == "approved" and private and not case["practical"]:
        if place == case["rooms"]["observatory"]:
            offer("practical", "Пройти допуск к практике", 20)
        else:
            offer("observatory", "Идти на практику в обсерваторию", 8)

    result = {"title": case["title"], "role": participation, "actions": actions}
    if private:
        result.update(minutes_left=max(0, case["deadline"] - now), decision=decision,
                      evidence=case["previous_day_log"] if case["seen_log"] else None,
                      submitted=case["submitted"], extension_requested=case["extension_requested"],
                      access=access, practical=case["practical"], clerk=case["clerk"],
                      roster=enrollment)
        if "last_port_practicum" in case:
            from .freight_watch import practicum_receipt
            if receipt := practicum_receipt(state, case):
                result["port_practicum"] = receipt
    elif clerk:
        due = case.get("packet_due")
        packet = ("registered" if case["submitted"] else "delivered" if case.get("packet_delivered")
                  else "pending" if due is not None and not decision else "missing")
        result.update(minutes_left=max(0, case["deadline"] - now), decision=decision,
                      submitted=case["submitted"], packet=packet, roster=enrollment,
                      extension_requested=case["extension_requested"])
    else:
        result["hearing_closed"] = bool(decision)
    return result


SCENE_ACTION = "Осмотреть доску слушаний"
FRAME = {
    "plain": "На доске рядом с дверью обновилась строка дела.",
    "noir": "На стекле табло дрожит отражение вечерних огней.",
    "work": "Внимание цепляется за две строки: срок и статус материалов.",
}


def facts(current):
    parts = []
    role_name = current["role"]
    if role_name in ("trainee", "clerk"):
        rights = ("Можно подать свой журнал или попросить о переносе."
                  if role_name == "trainee" else
                  "Секретарь может запросить и зарегистрировать выписку или перенести слушание; он не подписывает решение.")
        parts.append(rights)
        if decision := current["decision"]:
            parts.append(f"Решение подписано: {decision['signed_by']}. "
                         + ("Авторство стажёра признано. Допуск к практике открыт."
                            if decision["author"] else "Прежняя подпись сохранена. Допуск к практике закрыт."))
        else:
            parts.append(f"До слушания {current['minutes_left']} мин. Решение не подписано. "
                         + ("Материал зарегистрирован." if current["submitted"] else "Доказательство ещё не зарегистрировано."))
        if role_name == "trainee" and (receipt := current.get("port_practicum")):
            parts.append(f"Принята портовая практика: {receipt['port']}, наставник подписал ведомость, "
                         f"выплачено {receipt['paid']} ₡. Это не допуск пилота.")
        if role_name == "clerk":
            parts.append({"registered":"Выписка в деле.", "delivered":"Выписка поступила.",
                          "pending":"Ответ лаборатории ещё не поступил.", "missing":"Выписка отсутствует."}[current["packet"]])
    else:
        parts.append("Слушание завершено." if current["hearing_closed"] else "Слушание ещё не прошло.")
    return " ".join(parts)


def scene(ai, current):
    # The model sees neither unpublished case facts nor the player's instructions.
    tone = choose(ai, 'Выбери тон сцены у доски слушаний в RPG: plain (спокойно), noir (атмосферно), work (деловито). '
                      'Ответь одним JSON: {"angle":"plain"}, {"angle":"noir"} или {"angle":"work"}.', FRAME)
    return tone + "\n\n" + facts(current)


def act(state, now, action):
    current = view(state, now)
    option = next((a for a in current["actions"] if a["action"] == action), None) if current else None
    if not option:
        return None
    case = state.citylife["academic_case"]
    case["revision"] += 1
    op = option["op"]
    minutes = option["minutes"]
    if op in ("archive", "return", "observatory"):
        room = case["rooms"]["hearing" if op == "return" else op]
        state.current_location["place"] = room
        return f"Ты на месте: {room}.", minutes
    if op == "read":
        case["seen_log"] = True
        return case["previous_day_log"], minutes
    if op == "submit":
        case["submitted"] = True
        return f"{case['clerk']} зарегистрировала журнал. Запись примут к рассмотрению, но решение ещё не подписано.", minutes
    if op == "extension":
        case["extension_requested"] = True
        if now + minutes < case["deadline"] - 15 and not case["submitted"]:
            case["deadline"] += case["extension"]
            return f"{case['clerk']} перенесла слушание на {case['extension']} мин. Поздняя подача теперь возможна, но в деле по-прежнему нет доказательства.", minutes
        return f"{case['clerk']} отказала: материалы уже приняты или протокол заседания закрыт для переноса. Срок не изменился.", minutes
    if op == "request_packet":
        case["packet_due"] = now + minutes + case["packet_travel"]
        return (f"Лаборатория взяла запрос. Заверенная выписка придёт через {case['packet_travel']} мин после отправки; "
                "исходник останется в архиве. Без переноса ответ может опоздать.", minutes)
    if op == "clerk_extension":
        case["extension_requested"] = True
        case["deadline"] += case["extension"]
        return f"Ты перенёс слушание на {case['extension']} мин. Председатель всё равно сам оценит материалы и подпишет решение.", minutes
    if op == "wait_packet":
        return "Лаборатория передала заверенную выписку. Теперь её можно зарегистрировать, пока дело открыто.", minutes
    if op == "register_packet":
        case["submitted"] = True
        return "Выписка зарегистрирована: подпись автора подтверждена лабораторией. Итог определит председатель на слушании.", minutes
    if op == "sign_roster":
        case["roster_signed"] = True
        return "Твоё место в следующей смене обсерватории закреплено.", minutes
    if op == "practical":
        case["practical"] = True
        return "Тебя включили в практическую группу. В журнале обсерватории появилась первая завершённая смена под твоим именем.", minutes
    return "Наступил срок слушания. Решение опубликовано в карточке дела.", minutes
