"""Playable free-play variant of SQ_SPEC_ENGINEER in the Tokyo repair shop."""

from . import corridor

SOURCE = "SQ_SPEC_ENGINEER"
PREFIX = "Заявка · "
RESULTS = (
    "Дежурная сверила журнал. У сектора не совпадают показания двух смен. Нужна замена.",
    "Кладовщик отдал списанный блок. На стойке осталась твоя расписка.",
    "Бригада приняла замену на стенде. Осталось согласовать пуск с диспетчером.",
    "На табло вернулся обычный график. Жители сектора могут вернуться домой.",
)


def active(state):
    return next((q for q in state.active_quests if q.get("source_id") == SOURCE), None)


def view(state, streets, now):
    quest = active(state)
    if not quest:
        return None
    zone = streets.get(tuple(corridor.BASE[k] for k in ("planet", "city", "district")))
    if not zone:
        return None
    site = next((s for s in zone["sites"] if s["name"] == "Дом ремонта"), None)
    if not site:
        return None
    stage = quest["current_stage"]
    address = site["rooms"][(0, 1, 1, 0)[stage]]["address"]
    loc = state.current_location
    local = all(loc.get(k) == corridor.BASE[k] for k in ("planet", "city", "district"))
    remaining = quest["deadline"] - now if "deadline" in quest else None
    result = {
        "title": quest["title"],
        "step": quest["stages"][stage],
        "address": "Нью-Токио › Индустриальный коридор › " + address,
        "minutes_left": remaining,
        "actions": [],
        "local": local,
    }
    if local and loc.get("place") == address:
        offers = [(quest["stages"][stage], (35, 70, 65, 30)[stage], 0)]
        if stage == 1:
            offers.append(("Взять резервный блок", 15, 120))
        for text, minutes, price in offers:
            if remaining is not None and remaining < minutes:
                continue
            if price > state.character["credits"]:
                continue
            label = (
                PREFIX
                + text
                + f" · {minutes} мин"
                + (f" · −{price} ₡" if price else "")
            )
            result["actions"].append(
                {"label": label, "minutes": minutes, "price": price}
            )
    elif local:
        result["move"] = "Город · Зайти · " + address
    return result


def act(engine, text):
    state = engine.state
    now = engine._campaign_minute()
    card = view(state, engine.streets, now)
    item = (
        next((a for a in card["actions"] if a["label"] == text), None) if card else None
    )
    if not item:
        return None
    quest = active(state)
    quest.setdefault("deadline", now + 240)
    stage = quest["current_stage"]
    state.character["credits"] -= item["price"]
    result = (
        RESULTS[stage]
        if not item["price"]
        else "Склад выдал резервный блок. Из кошелька списано 120 ₡."
    )
    if stage == len(RESULTS) - 1:
        # Legacy tracker completes on entry to the last stage. Call only on actual handover.
        engine.advance_quest(quest)
        result += (
            f" Начислено {quest['reward_credits']} ₡ и {quest['reward_xp']} опыта."
        )
        state.citylife["dispatch"] = result
    else:
        quest["current_stage"] += 1
        quest["status"] = "in_progress"
    return result, item["minutes"]


def expire(state, now):
    q = active(state)
    if q and "deadline" in q and now >= q["deadline"]:
        state.active_quests.remove(q)
        state.citylife["dispatch"] = (
            q["title"]
            + " · четыре часа истекли. Дежурная смена закрыла заявку без выплаты герою."
        )
