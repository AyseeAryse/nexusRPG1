"""Opt-in three-role playtest. Filters are separate from Orbit's ration market."""

from . import corridor, mvp_case, mvp_story, neighborhood

PREFIX = "Поставка · "
TITLE = "Фильтры не пришли"
DAY = corridor.DAY
ROLES = {
    "home": {
        "source": "Сообщение сестры: в доме один запасной фильтр, новый груз задерживается.",
        "detail": "Ты видишь нужды дома, но не наряд мастерской и не бюджет бюро.",
        "verb": "Раздать запас соседям",
        "minutes": 45,
        "price": 25,
        "result": "Соседи распределили резерв. Два дома сэкономят по 15 ₡ на ближайшей сверке.",
        "trust": 2,
    },
    "tech": {
        "source": "Наряд смены: поставка задержана, две заявки на замену ждут.",
        "detail": "Тебе доступен наряд на временный ремонт, но не разрешение на транспорт.",
        "verb": "Восстановить резервный фильтр",
        "minutes": 120,
        "price": 0,
        "result": "Резерв восстановлен. Две заявки сняты с очереди, смена выплатила 45 ₡.",
        "reward": 45,
        "trust": 1,
    },
    "city": {
        "source": "Запись в реестре бюро: у машины нет окна на разгрузку.",
        "detail": "Ты можешь подтвердить окно, но не распоряжаешься домашним или ремонтным резервом.",
        "verb": "Согласовать окно разгрузки",
        "minutes": 60,
        "price": 0,
        "result": "Бюро согласовало окно. Партия придёт на двое суток раньше.",
        "trust": 1,
    },
}
READ = "Проверить сводку"
FOLLOW = "Проверить изменения"
PASS = "Не вмешиваться"
WAIT = "Дождаться следующего утра"


def state_for(state):
    return (state.corridor or {}).get("mvp")


def day(m, now):
    return 1 + (now - m["start"]) // DAY


def start(state, now):
    state.corridor["mvp"] = {
        "version": 1, "start": now, "read": False, "decision": None,
        "checked": False, "arrival_day": 6, "arrived": False, "emergency": False,
        "households_helped": 0, "repairs": 0, "filters": 0, "trust": 0,
        "month": None, "revision": 0,
    }
    return (
        "Фильтры не пришли. Проверь сводку по своей роли в разделе «Сцена». "
        "Можно помочь, отказаться или просто подождать. Район продолжит работу без тебя."
    )


def advance(state, now):
    m = state_for(state)
    if not m:
        return
    today = day(m, now)
    if today >= 4 and m["decision"] is None:
        m["decision"] = "missed"
        m["revision"] += 1
    if today >= 4 and not m["emergency"] and not m["arrived"] and m["arrival_day"] > 4:
        # The district borrows a filter if the player has not secured one at home.
        m["emergency"] = not m["households_helped"] and not m["repairs"]
    if today >= m["arrival_day"] and not m["arrived"]:
        m["arrived"] = True
        m["filters"] = 6 - int(m["emergency"])
        m["revision"] += 1
    case_changed = mvp_case.advance(state.corridor, m, now)
    story_changed = mvp_story.advance(state.corridor, m, now)
    if case_changed or story_changed:
        m["revision"] += 1
    if today >= 31 and m["month"] is None:
        m["month"] = {
            k: m[k] for k in ("arrival_day", "filters", "trust", "households_helped",
                              "repairs", "emergency", "decision")
        }


def view(engine):
    s = engine.state
    m = state_for(s)
    if not m or s.phase != "playing":
        return None
    now = engine._campaign_minute()
    today = day(m, now)
    role = ROLES[s.corridor["role"]]
    local = corridor.local(s) and not engine.combat_engine.in_combat
    actions = []

    def add(verb, minutes, price=None):
        actions.append({"title": verb, "minutes": minutes, "price": price,
                        "label": f"{PREFIX}{verb} · №{m['revision']}"})

    if m["arrived"]:
        status = f"Партия принята на {m['arrival_day']}-е утро. Доступно фильтров: {m['filters']}."
        if m["emergency"]:
            status += " Один оставили в счёт аварийного займа."
    else:
        status = f"Партия задержана. Приёмка ожидается на {m['arrival_day']}-е утро."
    if m["month"]:
        note = ("На 30-й день исход остался в журнале. Помощь семьям: "
                f"{m['households_helped']}; снято заявок: {m['repairs']}; доверие: {m['trust']:+d}.")
    elif m["decision"] == "helped":
        note = role["result"]
    elif m["decision"] in ("pass", "missed"):
        note = "Герой не вмешался. Район ведёт поставку сам."
    elif today == 1:
        note = "Сегодня проверь сводку. Помочь или отказаться можно на 2–3-й день."
    elif not m["read"]:
        note = "Сначала проверь сводку: без неё нельзя принять решение."
    else:
        note = f"Решение доступно до 4-го утра. Нужно {role['minutes']} мин и {role['price']} ₡."
        if s.character["credits"] < role["price"]:
            note += " На действие сейчас не хватает денег."
    chapter = mvp_case.view(s.corridor, m, now)
    story = mvp_story.view(s.corridor["role"], s.character, m, now)
    if local:
        data = engine.kb.get_file(corridor.FILE)
        room = corridor.position(s, data)
        for verb, minutes in mvp_case.actions(s.corridor, m, now, room):
            add(verb, minutes)
        for verb, minutes in mvp_story.actions(s.corridor["role"], s.character, m, now, room):
            add(verb, minutes)
        if not m["read"]:
            add(READ, 10)
        if m["read"] and 2 <= today <= 3 and m["decision"] is None:
            remaining = m["start"] + 3 * DAY - now
            if s.character["credits"] >= role["price"] and remaining >= role["minutes"]:
                add(role["verb"], role["minutes"], role["price"])
            if remaining >= 5:
                add(PASS, 5)
        if today >= 3 and m["read"] and not m["checked"]:
            add(FOLLOW, 10)
        if not m["month"]:
            add(WAIT, today * DAY + m["start"] - now)
    else:
        note += " Для действий вернись в Индустриальный коридор вне боя."
    return {
        "title": TITLE, "day": today, "status": status, "note": note, "actions": actions,
        "role_id": s.corridor["role"], "shipment_arrived": m["arrived"],
        "reserve_repaired": bool(m["repairs"]),
        "merchant": merchant(engine),
        "source": role["source"] if m["read"] else "",
        "scope": role["detail"] if m["read"] else "",
        "month": m["month"],
        **({"followup": chapter} if chapter else {}),
        **({"school": story} if story else {}),
    }


def route(engine, text):
    s = engine.state
    m = state_for(s)
    normalized = text.casefold().strip(" .!?")
    verbs = {x.casefold() for x in (READ, FOLLOW, PASS, WAIT, *mvp_case.VERBS, *mvp_story.VERBS, *(r["verb"] for r in ROLES.values()))}
    intent = normalized[5:].strip() if normalized.startswith("хочу ") else ""
    if not (text.startswith(PREFIX) or (m and (normalized in verbs or intent in verbs))):
        return None
    v = view(engine)
    options = v["actions"] if v else []
    selected = next((a for a in options if text == a["label"] or
                     a["title"].casefold() in (normalized, intent)), None)
    if not selected:
        return {"error": "Действие недоступно: проверь роль, срок, адрес и условия в «Сцене».",
                "game_state": engine._get_client_state()}
    if intent:
        return {"narrative": "Подтверди действие. Время пока не прошло.",
                "proposals": [selected["label"]], "game_state": engine._get_client_state()}
    verb = selected["title"]
    role_key = s.corridor["role"]
    role = ROLES[role_key]
    if verb in mvp_case.VERBS:
        now = engine._campaign_minute()
        region = engine.kb.get_file(corridor.FILE)
        present = {person["id"] for person in neighborhood.view(s, region, now)["present"]}
        msg = mvp_case.apply(s.corridor, m, verb, now, present)
    elif verb in mvp_story.VERBS:
        msg = mvp_story.apply(s.corridor, s.character, m, verb, engine._campaign_minute())
    elif verb == READ:
        m["read"] = True
        msg = role["source"] + " " + role["detail"]
    elif verb == FOLLOW:
        m["checked"] = True
        msg = v["status"] + " " + v["note"]
    elif verb == WAIT:
        msg = "Наступает следующее утро."
    elif verb == PASS:
        m["decision"] = "pass"
        msg = "Герой не вмешался. Район занимается поставкой самостоятельно."
    else:
        m["decision"] = "helped"
        m["trust"] = role["trust"]
        cash = role.get("reward", 0) - role["price"]
        s.character["credits"] += cash
        season = s.corridor["season"]
        season["cost"] += role["price"]
        season["income"] += role.get("reward", 0)
        area = s.citylife["districts"]["ind"]
        group = {"home": "house", "tech": "shop", "city": "office"}[role_key]
        trust = s.corridor["trust"]
        trust[group] = min(5, trust[group] + role["trust"])
        if role_key == "home":
            poorest = sorted(area["homes"], key=lambda h: h["cash"])[:2]
            for home in poorest:
                home["filter_credit"] = home.get("filter_credit", 0) + 15
            m["households_helped"] = len(poorest)
        elif role_key == "tech":
            m["repairs"] = 2
            firm = area["firms"][0]
            firm["queue"] = max(0, firm["queue"] - 2)
        else:
            m["arrival_day"] = 4
        msg = role["result"]
        if role_key == "tech":
            m["followup"] = mvp_case.new_case()
            hours, remainder = divmod(selected["minutes"], 60)
            duration = f"{hours} ч {remainder} мин" if remainder else f"{hours} ч"
            msg = (
                "В наряде смены напротив двух заявок на замену теперь стоит отметка: "
                "«Резерв восстановлен».\n"
                f"Груз всё равно ждём к {m['arrival_day']}-му дню.\n\n"
                f"Время: {duration} · Выплата: +{cash} ₡.\n\n{mvp_case.HOOK}"
            )
    m["revision"] += 1
    s.corridor["revision"] += 1
    s.conversation_history.append({"role": "user", "content": verb})
    return engine._finish_timed_action(text, msg, selected["minutes"])


def prompt(engine):
    v = view(engine)
    if not v:
        return None
    s = engine.state
    role = {"home": "житель", "tech": "техник", "city": "сотрудник бюро"}[s.corridor["role"]]
    facts = " ".join(x for x in (v["status"], v["note"], v["source"], v["scope"],
                                v.get("followup", {}).get("note"), v.get("school", {}).get("note")) if x)
    moves = ", ".join(a["title"] for a in v["actions"])
    return (
        "Ты ведущий русскоязычной RPG Nexus. 2387 год. Опиши только видимую сцену "
        "и известные герою сведения, максимум 2–3 предложения. Не меняй состояние, "
        "не объявляй выполненные действия, не пиши STATE и не выдумывай исходы. "
        f"Герой: {s.character.get('name', '')}, роль: {role}. Место: "
        f"{s.current_location.get('place') or s.current_location.get('city', '')}. "
        f"Факты: {facts} Доступно (пока не выполнено): {moves}."
    )


TRADERS = {
    "cafe": ("Хозяйка «Отлива»", "У стойки остались порции для ночной смены.", "food", "Готовый обед"),
    "depot": ("Кладовщик кооператива", "На весовой продают годные детали из возвратной тары.", "parts", "Комплект деталей"),
}


def merchant(engine):
    """A real local counter backed by the district stock, not the global catalogue."""
    s = engine.state
    run = s.corridor or {}
    if not state_for(s) or s.phase != "playing" or engine.combat_engine.in_combat:
        return None
    data = engine.kb.get_file(corridor.FILE)
    site = corridor.position(s, data)
    if site not in TRADERS:
        return None
    title, greeting, item, name = TRADERS[site]
    stock = run["network"]["stock"]["Земля"]
    elapsed = (engine._campaign_minute() - run["since"]) % DAY
    return dict(site=site, name=title, greeting=greeting, open=elapsed < 960,
                items=[dict(id=item, name=name, stock=stock[item],
                            price=neighborhood.rate(stock, item))])


def purchase(engine, key, quote):
    s = engine.state
    trader = merchant(engine)
    if not trader or not trader["open"]:
        return ({"error": "У прилавка никого нет. Торговля доступна только на месте в рабочее время."}, 403)
    item = next((i for i in trader["items"] if i["id"] == key), None)
    if not item or not item["stock"]:
        return ({"error": "Товара нет в наличии."}, 404)
    if quote != item["price"]:
        return ({"error": "Цена изменилась. Проверь актуальную цену."}, 409)
    if s.character["credits"] < quote:
        return ({"error": "Не хватает кредитов."}, 400)
    s.corridor["network"]["stock"]["Земля"][key] -= 1
    s.character["credits"] -= quote
    season = s.corridor.get("season")
    if season and s.corridor["day"] <= 90:
        season["cost"] += quote
    s.inventory.append({"id": "district_" + key, "name": item["name"],
                        "qty": 1, "type": "misc", "stats": "", "rarity": "common"})
    text = f"{trader['name']} · куплено: {item['name']} за {quote} ₡."
    corridor.record(s.corridor, text)
    return ({"success": True, "message": text, "game_state": engine.get_full_state()}, 200)
