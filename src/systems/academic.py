"""NXR-01: an academic hearing on the normal campaign clock; no AI authority."""

from src.world.location import normalize_location

EPISODE = "academic_authorship"
PREFIX = "Мыс · "
GEO = ("Земля", "Нью-Токио", "Академический мыс")


def start(state, catalog, content, now):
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
    state.citylife["academic_case"] = {
        "id": state.id,
        "title": spec["title"],
        "rooms": venue,
        "intro": spec["intro"],
        "clerk": spec["clerk"],
        "chair": spec["chair"],
        "participants": {state.id: "trainee", spec["chair_id"]: "chair", spec["clerk_id"]: "clerk"},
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
    return spec["intro"]


def role(case, actor):
    return case["participants"].get(actor, "visitor")


def advance(state, now):
    case = state.citylife.get("academic_case")
    if not case or case["decision"] or now < case["deadline"]:
        return
    case["decision"] = {
        "author": case["submitted"],
        "signed_by": case["chair"],
        "minute": case["deadline"],
    }
    case["revision"] += 1


def view(state, now):
    case = state.citylife.get("academic_case")
    if not case:
        return None
    loc = state.current_location
    local = tuple(loc.get(k) for k in ("planet", "city", "district")) == GEO
    participation = role(case, state.id)
    private = participation == "trainee"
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
                      access=access, practical=case["practical"], clerk=case["clerk"])
    else:
        result["hearing_closed"] = bool(decision)
    return result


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
    if op == "practical":
        case["practical"] = True
        return "Тебя включили в практическую группу. В журнале обсерватории появилась первая завершённая смена под твоим именем.", minutes
    return "Наступил срок слушания. Решение опубликовано в карточке дела.", minutes
