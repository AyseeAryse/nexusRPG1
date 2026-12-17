"""A military character can document an unmet civic replacement, not order it."""

from . import citylife, economic_scale, supply

KEY = "civil_review"
PREFIX = "Гражданская сверка Луны · "
MINUTES = 30
DAY = 1440


def _wait(reports, zone, block):
    """Only consecutive confirmed misses count; a missing row proves nothing."""
    waited = 0
    for row in reversed(reports):
        if row["block"] != block or zone not in row["unserved"]:
            break
        waited += 1
        block -= 1
    return waited


def _available(e):
    s = e.state
    w = s.citylife.get("lunar_filters")
    c = s.character
    if (not w or not w["reports"] or w.get(KEY) or s.phase != "playing"
            or e.combat_engine.in_combat or c.get("age", 0) < 18
            or c.get("specialization") != "SPEC_SOLDIER"
            or s.economic_scale.get("preset", {}).get("id") != economic_scale.LIVING_PROFILE):
        return None
    loc = s.current_location
    zone = e.streets.get(tuple(loc.get(k) for k in citylife.GEO))
    if (not zone or zone["key"] != w["hub"] or loc.get("planet") != "Луна"
            or loc.get("city") != w["city"]
            or loc.get("place") not in {r["address"] for r in zone["sites"][w["workshop"]]["rooms"]}):
        return None
    last = w["reports"][-1]
    cutoff = (last["day"] + supply.BLOCK) * DAY + 480
    if (not last["unserved"] or last["block"] != s.citylife["blocks"]
            or e._campaign_minute() + MINUTES >= cutoff):
        return None
    return w, last, cutoff


def options(e):
    available = _available(e)
    if not available:
        return []
    w, last, cutoff = available
    return [{
        "title": f"Подать подтверждение задержки: {w['district_names'][zone]} · {MINUTES} мин",
        "action": f"{PREFIX}{e.state.id}:{last['block']}:{zone}",
        "minutes_left": cutoff - e._campaign_minute(),
        "waiting_cycles": _wait(w["reports"], zone, last["block"]),
    } for zone in last["unserved"]]


def route(e, action):
    if not action.startswith(PREFIX):
        return None
    match = next((row for row in options(e) if row["action"] == action), None)
    if not match:
        return {"error": "Нет действующей заявки для военного специалиста в мастерской Перемычки.",
                "game_state": e._get_client_state()}
    s = e.state
    w, last, cutoff = _available(e)
    zone = action.rsplit(":", 1)[1]
    w[KEY] = {"zone": zone, "block": last["block"] + 1, "cutoff": cutoff,
              "filed_minute": e._campaign_minute() + MINUTES}
    s.conversation_history.append({"role": "user", "content": match["title"]})
    return e._finish_timed_action(match["title"], "Заявка зарегистрирована на ближайший расчёт. "
        "Гражданская смена сравнит подтверждённые задержки и фактический запас. "
        "Ты не подписываешь выдачу и не обещаешь доставку.", MINUTES)


def settle(w, queue, issued, block, cutoff):
    pending = w.get(KEY)
    if not pending or pending["block"] > block:
        return queue, None
    w.pop(KEY)
    target = pending["zone"]
    result = {"district": w["district_names"][target], "result": "expired"}
    if pending["block"] != block or pending["cutoff"] != cutoff or pending["filed_minute"] >= cutoff:
        return queue, result
    if issued == 0:
        result["result"] = "no_stock"
        return queue, result
    index = next(i for i, row in enumerate(queue) if row["zone"] == target)
    if index < issued:
        result["result"] = "standard"
        return queue, result
    displaced = queue[issued - 1]["zone"]
    if _wait(w["reports"], target, block - 1) <= _wait(w["reports"], displaced, block - 1):
        result["result"] = "no_priority"
        return queue, result
    queue = list(queue)
    queue[index], queue[issued - 1] = queue[issued - 1], queue[index]
    result.update(result="changed", deferred=w["district_names"][displaced])
    return queue, result


def statement(decision):
    case = decision["district"]
    result = decision["result"]
    if result == "changed":
        return (f"Гражданская смена дала одну замену району «{case}» за более долгую подтверждённую очередь. "
                f"«{decision['deferred']}» отложен; общий объём выдачи не вырос.")
    if result == "standard":
        return f"«{case}» обслужен по штатной очереди. Заявка не меняла распределение."
    if result == "no_priority":
        return f"Штатная очередь сохранена: у «{case}» не подтверждён строго больший срок ожидания."
    if result == "no_stock":
        return f"Заявка «{case}» закрыта: на расчёт нет ни одного годного модуля."
    return f"Срок заявки «{case}» истёк. Штатное распределение не менялось."
