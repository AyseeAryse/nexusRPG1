"""First-week story: character roots change the route to a consent decision.

Local playtest canon only. No patron grants clearance outside their remit.
"""

from . import corridor, mvp_sample

TITLE = "Девять секунд"
DEADLINE = 9
OPEN = "Прочитать записку вечерней школы"
PRIVATE = "Оставить голос только у Ито"
SHARE = "Передать согласие на закрытый разбор"
PASS = "Не участвовать в разборе"

ROLE = {
    "home": ("waiting", "Ито", "Попросить Ито объяснить границы записи", 25,
             "Ито выключает служебный экран. «Лечение не зависит от согласия. У Саэ будет право только на пример шума, в пределах согласия самого пациента. Медкарта останется у меня»."),
    "tech": ("porch", "Дзюн", "Сверить шум стенда с Дзюном", 30,
             "Дзюн достаёт карту испытаний. «Стенд повторил шум без пациента. Я подпишу только это. Пусть мастерская отвечает за прибор, а школа за то, кому включат пример»."),
    "city": ("desk", "Кэн", "Проверить бланк согласия у Кэна", 20,
             "Кэн откладывает вчерашний бланк. «Согласие на девять секунд не даёт права на всю запись. Номер согласия увидит школа, но у бюро права слушать голос нет»."),
}
ROOTS = {
    "tokyo": ("hall", "Хару", "Сверить условие семьи с Хару", 10,
              "Хару узнаёт жест человека, который вырос среди общих стен: сперва прикрыть дверь. «Пациент сам поставил границу. Девять секунд и только в классе. Хоть три начальника попросят, остальное не отдаём»."),
    "luna": ("school", "Саэ", "Разобрать с Саэ лунный порядок передачи", 10,
             "Саэ разворачивает учебную копию формы из лунной клиники. Ты сразу находишь разные графы: «осмотр» и «разрешение на занятие». «Вот из-за этой второй графы Ито и не отправила дорожку вместе с актом»."),
    "mars": ("gate", "Рин", "Отделить грузовой акт от согласия у Рин", 10,
             "У Рин на стойке две версии ведомости. Марсианский формат тебе знаком: отметка перевозчика означает, что прибор приняли, а не что кто-то согласился передать голос. Рин отделяет страницу с оборудованием от закрытого вкладыша."),
}
VERBS = (OPEN, PRIVATE, SHARE, PASS, *(r[2] for r in ROLE.values()), *(r[2] for r in ROOTS.values()))
PLACES = {"waiting": "Зал ожидания", "porch": "Приёмная", "desk": "Окно 3",
          "hall": "Общая прачечная", "school": "Класс акустики", "gate": "Окно перевозчика"}
RESULT = {
    "private": "Голос остался у Ито. Саэ назначила отдельный замер: класс будет слушать прибор, не пациента.",
    "share": "Девять секунд разрешены только для закрытой группы Саэ. Остальная запись и медкарта остаются у Ито.",
    "pass": "Ты не берёшься за передачу. Ито оставляет голос в клинике; Саэ готовит отдельный замер.",
    "missed": "Согласие не передано. Ито оставила голос в клинике, школа перешла на отдельный замер.",
}
FOLLOW = {
    "private": ("school", "Проверить независимый замер", "Саэ включает две дорожки без человеческих голосов. На обеих один щелчок. Дзюн пишет на доске: «Это прибор, не пациент»."),
    "share": ("waiting", "Прочитать отчёт Ито о закрытом занятии", "Ито показывает отметку о возврате учебной копии. Девять секунд прослушали один раз; запись в школе недоступна. Основной файл остался у Ито."),
}
VERBS += tuple(v[1] for v in FOLLOW.values()) + mvp_sample.VERBS


def root_for(character):
    origin = character.get("origin") or ""
    if not isinstance(origin, str):
        return None
    if origin == "ORIGIN_EARTH_SLUMS":
        return "tokyo"
    if origin.startswith(("ORIGIN_LUNA_", "ORIGIN_MOON_")):
        return "luna"
    if origin.startswith("ORIGIN_MARS_"):
        return "mars"
    return None


def _today(m, now):
    return 1 + (now - m["start"]) // corridor.DAY


def _state(m):
    return m.get("school_case") or {}


def _routes(role, character):
    origin = ROOTS.get(root_for(character))
    return [ROLE[role], origin] if origin else [ROLE[role]]


def actions(role, character, m, now, room):
    if not room or not m["read"]:
        return []
    today = _today(m, now)
    case = _state(m)
    choice = case.get("choice")
    if choice:
        follow = FOLLOW.get(choice)
        mins_left = m["start"] + today * corridor.DAY - now
        available = mvp_sample.actions(case, room, today, mins_left)
        if follow and not case.get("seen") and today >= case["ready"] and room == follow[0]:
            available.append((follow[1], 10))
        return available
    if not 4 <= today < DEADLINE:
        return []
    if not case:
        choices = [(OPEN, 5)] if room == "school" else []
    elif "source" not in case:
        choices = [(r[2], r[3]) for r in _routes(role, character) if room == r[0]]
        if room == "school":
            choices.append((PASS, 5))
    else:
        choices = [(PRIVATE, 15), (SHARE, 35), (PASS, 5)] if room == "school" else []
    cutoff = m["start"] + (DEADLINE - 1) * corridor.DAY
    return [(verb, mins) for verb, mins in choices if now + mins < cutoff]


def view(role, character, m, now):
    if not m["read"]:
        return None
    today = _today(m, now)
    case = _state(m)
    choice = case.get("choice")
    if not case and not 4 <= today < DEADLINE:
        return None
    if choice:
        note, places = RESULT[choice], []
        if choice in FOLLOW and not case.get("seen"):
            if today >= case["ready"]:
                places = [PLACES[FOLLOW[choice][0]]]
                note += " Отчёт уже на месте."
            else:
                note += f" Отчёт будет на {case['ready']}-е утро."
        if case.get("seen"):
            note += " Итог встречи записан в журнале."
    elif not case:
        note, places = "Саэ оставила записку о разборе контрольной записи. Это отдельное дело, не часть поставки.", [PLACES["school"]]
    elif "source" not in case:
        routes = _routes(role, character)
        note = "Нужен один собеседник: " + " или ".join(f"{r[1]} ({PLACES[r[0]]}, {r[3]} мин)" for r in routes) + "."
        places = list(dict.fromkeys(PLACES[r[0]] for r in routes))
    else:
        note, places = "Ито подтвердила: пациент разрешил один закрытый разбор девяти секунд. У Саэ реши, передавать ли это согласие или обойтись новым замером. Полная запись не передаётся.", [PLACES["school"]]
    return {"title": TITLE, "note": note, "destinations": places, "choice": choice,
            "source": case.get("source"), "seen": bool(case.get("seen")),
            **({"dispatch": dispatch} if (dispatch := mvp_sample.view(case)) else {})}


def advance(run, m, now):
    case = m.get("school_case")
    if not case:
        return False
    today = _today(m, now)
    expired = not case.get("choice") and today >= DEADLINE
    if expired:
        case["choice"] = "missed"
        corridor.record(run, f"{TITLE} · {RESULT['missed']}")
    shifted = mvp_sample.advance(run, case, today)
    return expired or shifted


def apply(run, character, m, verb, now):
    # mvp.route has already restricted actions to location, role, origin and time.
    case = m.setdefault("school_case", {})
    if verb in mvp_sample.VERBS:
        return mvp_sample.apply(run, case, verb, _today(m, now))
    if verb == OPEN:
        case["opened"] = True
        msg = ("Саэ Мори придерживает учебную дверь плечом. На контрольной пробе слышен чужой голос, "
               "а за ним щелчок. Ито не отдаёт запись целиком. Дзюн хочет выяснить, стучит ли сам прибор. "
               "Саэ показывает пустой конверт: «Выясни, что мы можем разобрать с классом. Кто говорит — не наше дело».")
    elif verb in (PRIVATE, SHARE, PASS):
        choice = {PRIVATE: "private", SHARE: "share", PASS: "pass"}[verb]
        case["choice"] = choice
        if choice in FOLLOW:
            case["ready"] = _today(m, now) + (2 if choice == "private" else 1)
        msg = RESULT[choice]
    elif case.get("choice") in FOLLOW and verb == FOLLOW[case["choice"]][1]:
        case["seen"] = True
        msg = FOLLOW[case["choice"]][2]
    else:
        route = next(r for r in _routes(run["role"], character) if r[2] == verb)
        case["source"] = route[1]
        msg = route[4]
    corridor.record(run, f"{TITLE} · {msg}")
    return msg
