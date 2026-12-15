"""A short, optional second act for the technician's filter decision.

The follow-up is a district record, not another shipment or a new quest system.
Its facts and consequences use the same save, clock and district journal.
"""

from . import corridor

TITLE = "Строка без адреса"
OPEN = "Прочитать приписку Дзюна"
HOUSE = "Спросить Хару о третьей строке"
OFFICE = "Сверить третью строку у Кэна"
INFORMAL = "Оставить копию у соседей"
FORMAL = "Внести расхождение в журнал бюро"
DROP = "Не брать эту строку на себя"
REPLY_HOUSE = "Забрать ответ Хару"
REPLY_OFFICE = "Забрать выписку Кэна"
HANDOVER = "Отнести коробку в восьмой дом"
VERBS = (OPEN, HOUSE, OFFICE, INFORMAL, FORMAL, DROP, REPLY_HOUSE, REPLY_OFFICE, HANDOVER)
HANDOVER_MINUTES = 35
ISSUE = {
    "at_depot": "Коробка для тамбура ещё на весовой. Можешь отнести её сегодня; если не пойдёшь, завтра заберут соседи.",
    "at_office": "Кэн сверил адрес и отложил одну коробку. До утреннего обхода она в резерве бюро; из общего остатка её уже не выдадут.",
    "by_player": "Коробка в восьмом доме. Ты передал её жильцам лично; отмечать выдачу в бюро не потребовалось.",
    "by_neighbors": "Соседи сами забрали коробку с весовой утром и доставили её к тамбуру восьмого дома.",
    "by_office": "Смена бюро передала отложенную коробку по адресу из выписки. Фамилий жильцов никто не записывал.",
}

HOOK = (
    "К наряду прикреплено сообщение Дзюна: «С двумя заявками всё. "
    "Но смотри: кто-то вписал третью строку, а места для адреса так и не заполнил»."
)

HINTS = {
    "offered": "Дзюн оставил приписку к наряду. Это не обязательство: можно прочитать её или оставить как есть.",
    "investigate": "Хару знает, чей это запрос. Кэн может проверить, почему его нет в официальной очереди.",
    "house": "Хару оставит копию у себя. Соседи увидят, что строка не потеряна; официальная очередь не изменится.",
    "office": "Кэн подтвердил лишнюю строку, но без подтверждения от Хару он не знает, к какому запросу она относится.",
    "both": "Ты знаешь, чей это запрос и чего нет в реестре. Если оставить копию у Хару, жильцы заберут коробку сами; можно помочь им с переносом. Через бюро коробка пойдёт с утренним обходом. Срок поставки прежний.",
    "local_next": "Хару ответит на следующую смену в общей прачечной.",
    "formal_next": "Кэн оставит ответ на следующую смену у окна 3.",
}
RESULTS = {
    "leave": "Ты возвращаешь копию в наряд. Ни соседи, ни бюро не получили её от тебя.",
    "expired": "Партия пришла. Третью строку разобрала следующая смена: от тебя ни копии, ни отметки не поступило.",
    "local": "Копия осталась у соседей. Они договорились, кто пойдёт узнавать о строке после разгрузки. В реестре новой записи нет.",
    "formal": "В реестре есть отметка о расхождении. Бюро обязано сверить строку при выдаче. Имена жильцов в выписку не попали.",
}


def new_case():
    return {"opened": False, "house": False, "office": False, "outcome": None,
            "reply_day": None, "read_reply": False}


def record_for(run, shipment):
    if run.get("role") != "tech" or shipment.get("decision") != "helped":
        return None
    data = shipment.get("followup")
    if data is not None:
        return data
    # An existing 05 save may continue before arrival. Viewing never mutates it.
    return new_case() if not shipment.get("arrived") else None


def _today(shipment, now):
    return 1 + (now - shipment["start"]) // corridor.DAY


def _deadline(shipment):
    return shipment["start"] + (shipment["arrival_day"] - 1) * corridor.DAY


def actions(run, shipment, now, room):
    case = record_for(run, shipment)
    if not case or not room:
        return []
    outcome = case["outcome"]
    if outcome:
        available = []
        if not case["read_reply"] and _today(shipment, now) >= (case["reply_day"] or 0):
            if outcome == "local" and room == "hall":
                available.append((REPLY_HOUSE, 5))
            if outcome == "formal" and room == "desk":
                available.append((REPLY_OFFICE, 5))
        if (case.get("issuance") == "at_depot" and room == "depot"
                and shipment["filters"] > 0
                and now + HANDOVER_MINUTES < _deadline(shipment) + corridor.DAY):
            available.append((HANDOVER, HANDOVER_MINUTES))
        return available
    if shipment["arrived"]:
        return []
    if not case["opened"]:
        available = [(OPEN, 5), (DROP, 5)]
    else:
        available = []
        if room == "hall":
            if not case["house"]:
                available.append((HOUSE, 15))
            else:
                available.append((INFORMAL, 10))
        elif room == "desk":
            if not case["office"]:
                available.append((OFFICE, 15))
            elif case["house"]:
                available.append((FORMAL, 10))
        available.append((DROP, 5))
    return [(verb, mins) for verb, mins in available if now + mins < _deadline(shipment)]


def view(run, shipment, now):
    case = record_for(run, shipment)
    if not case:
        return None
    outcome = case["outcome"]
    destinations = []
    if outcome == "local" and not case["read_reply"]:
        note = (HINTS["local_next"] if _today(shipment, now) < case["reply_day"] else
                "Ответ Хару готов. Его можно забрать в общей прачечной.")
        destinations = ["Общая прачечная"]
    elif outcome == "formal" and not case["read_reply"]:
        note = (HINTS["formal_next"] if _today(shipment, now) < case["reply_day"] else
                "Кэн оставил выписку. Её можно забрать у окна 3.")
        destinations = ["Окно 3"]
    elif outcome:
        note = RESULTS[outcome]
    elif not case["opened"]:
        note = HINTS["offered"]
    else:
        key = ("both" if case["house"] and case["office"] else
               "house" if case["house"] else "office" if case["office"] else "investigate")
        note = HINTS[key]
        destinations = ["Общая прачечная", "Окно 3"]
    issuance = case.get("issuance")
    if issuance == "at_depot":
        destinations = ["Весовая", *destinations]
    return {"title": TITLE, "note": note, "outcome": outcome,
            "destinations": destinations, "read_reply": case["read_reply"],
            **({"issuance": {"status": issuance, "note": ISSUE[issuance]}} if issuance else {})}


def _issue(run, case, state):
    case["issuance"] = state
    corridor.record(run, f"Восьмой дом · {ISSUE[state]}")


def advance(run, shipment, now):
    case = shipment.get("followup")
    if not case or now < _deadline(shipment):
        return False
    if not case["outcome"]:
        case["outcome"] = "expired"
        corridor.record(run, f"{TITLE} · {RESULTS['expired']}")
        return True
    outcome = case["outcome"]
    if not shipment["arrived"] or outcome not in ("local", "formal"):
        return False
    changed = False
    if not case.get("issuance") and shipment["filters"] > 0:
        first = "at_depot" if outcome == "local" else "at_office"
        if first == "at_office":
            shipment["filters"] -= 1
        _issue(run, case, first)
        changed = True
    if now >= _deadline(shipment) + corridor.DAY:
        if case.get("issuance") == "at_depot" and shipment["filters"] > 0:
            shipment["filters"] -= 1
            _issue(run, case, "by_neighbors")
            changed = True
        elif case.get("issuance") == "at_office":
            _issue(run, case, "by_office")
            changed = True
    return changed


def apply(run, shipment, verb, now, present):
    case = shipment.setdefault("followup", new_case())
    if verb == OPEN:
        case["opened"] = True
        msg = (
            "Первые две строки перечёркнуты. Третью приписали другим почерком: «Фильтр в общий тамбур». "
            "Графа с адресом пустая. На полях Дзюн оставил два ориентира: Хару в общей прачечной и Кэн у окна 3.\n\n"
            "Мимо наряда проезжает тележка со снятыми фильтрами. Твою смену закрыли, а эту строку пока не подхватил никто."
        )
    elif verb == HOUSE:
        case["house"] = True
        voice = ("Хару завязывает концы платка в тугой узел. " if "haru" in present else
                 "На доске прачечной Хару оставила записку для смены: ")
        msg = (
            voice + "«Тамбур восьмого дома. Заявку оставили общую. Одни на ночной, другие спят. "
            "Я за всех подписываться не буду».\n\n"
            "На листе выдачи Хару оставила адрес дома, а графу с фамилиями перечеркнула."
        )
    elif verb == OFFICE:
        case["office"] = True
        voice = ("Кэн кладёт рядом твою копию и выписку из реестра. " if "ken" in present else
                 "У окна 3 рядом с пустым лотком лежит выписка Кэна. ")
        msg = (
            voice + "Две заявки закрыты в обоих списках. Третьей строки в реестре нет. "
            "На полях выписки: «На пустой адрес выдать не могу. Принесёшь адрес, отмечу расхождение. "
            "Фамилии не нужны». Ни дата поставки, ни число ящиков в выписке не меняются."
        )
    elif verb in (INFORMAL, FORMAL):
        case["outcome"] = "local" if verb == INFORMAL else "formal"
        case["reply_day"] = _today(shipment, now) + 1
        msg = (
            "Ты оставляешь копию на доске прачечной, прикрепив её за свободный угол. "
            "Завтра Хару отметит, кто из дома сможет сам подойти к выдаче. Официальная очередь остаётся прежней."
            if verb == INFORMAL else
            "В графе для примечаний появляется адрес дома, без фамилий. "
            "Кэн оставляет копию с отметкой в лотке на следующую смену. "
            "Бюро сверит строку при выдаче, но груз по-прежнему придёт в прежний срок."
        )
    elif verb == HANDOVER:
        shipment["filters"] -= 1
        _issue(run, case, "by_player")
        return (
            "Ты затягиваешь ремень на коробке и несёшь её через проход между цехами. "
            "В тамбуре восьмого дома кто-то подпёр дверь ботинком. Хару держит её, пока ты ставишь коробку. "
            "«Завтра мне не надо отпрашиваться со смены. Оставь у стены, дальше мы сами».\n\n"
            "Один фильтр выдан из партии. В общей очереди стало на один меньше."
        )
    elif verb == DROP:
        case["outcome"] = "leave"
        msg = RESULTS["leave"]
    elif verb in (REPLY_HOUSE, REPLY_OFFICE):
        case["read_reply"] = True
        group = "house" if verb == REPLY_HOUSE else "office"
        run["trust"][group] = min(5, run["trust"][group] + 1)
        msg = (
            "Под твоей копией появились две галочки: от дома пойдут вдвоём, после ночной смены. "
            "Хару оставила тебе короткое спасибо: теперь жильцам не придётся по одному выяснять, куда ушла строка. "
            "В бюро её по-прежнему нет."
            if verb == REPLY_HOUSE else
            "В лотке у окна 3 лежит выписка с отметкой о сверке. "
            "Кэн приписал: «При выдаче теперь знают, с чем сравнивать наряд. Спасибо, что принёс адрес, а не список фамилий». "
            "Выписка не ускоряет груз, но строку больше нельзя потерять при передаче смены."
        )
    else:
        raise ValueError("unknown case action")
    corridor.record(run, f"{TITLE} · {msg.split(chr(10))[0]}")
    return msg
