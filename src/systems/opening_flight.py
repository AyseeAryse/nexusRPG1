"""One opt-in opening opportunity composed from a real profession and map route."""

from . import citylife, continuity, district_incidents, supply
from src.world.location import planet_arrival

KEY = "opening_flight"
PREFIX = "Бортовая вахта · "
VERBS = {
    "запросить условия рейса": "read",
    "занять место второго пилота": "fly",
    "отказаться от места на рейсе": "pass",
}


def cfg(e):
    return supply.data(e.kb, citylife.FILE).get(KEY)


def install(e):
    s = e.state
    c = s.character
    template = cfg(e)
    if (not template or c.get("specialization") != template["specialization"]
            or c.get("age", 30) < 18 or c.get("skills", {}).get("piloting", 0) < template["skill"]
            or (s.current_location.get("planet"), s.current_location.get("city")) != ("Земля", "Нью-Токио")):
        return None
    origin = next(((geo, z) for geo, z in e.streets.items() if z["key"] == template["start"]), None)
    target = next((geo for geo,z in e.streets.items() if z["key"] == template["destination"]),None)
    if not origin or not target:
        return None
    arrival = planet_arrival(e.galaxy_map, s.current_location["planet"], *target)
    if not arrival:
        return None
    geo, zone = origin
    e._set_local_start(geo, zone["sites"][template["site"]]["rooms"][0]["address"])
    s.citylife[KEY] = {
        "until": e._campaign_minute() + template["window"], "start": list(geo),
        "destination": list(target), "contract": "open",
        "quote": template["wage"],
    }
    bay = e.state.current_location["district"]
    return (
        f"{bay}. На табло ещё стоит имя пилота, которого сняла медслужба. "
        "Без второго пилота рейс в Южнополярную колонию не выпустят. Диспетчер сверяет твой допуск "
        "и предлагает временное место. Если не подпишешь, к следующему окну вызовут запасного.\n\n"
        "На борту ты отвечаешь за свою вахту, но не владеешь судном и не выбираешь маршрут. "
        "Решение о вылете за тобой. Можешь остаться в городе и заняться своим делом."
    )


def advance(s, now):
    offer = s.citylife.get(KEY)
    if offer and offer["contract"] == "open" and now >= offer["until"]:
        offer["contract"] = "expired"


def view(e):
    s = e.state
    offer = s.citylife.get(KEY)
    if (not offer or offer["contract"] != "open" or s.phase != "playing" or e.combat_engine.in_combat
            or list(s.current_location.get(k) for k in citylife.GEO) != offer["start"]):
        return None
    cfg_now = cfg(e)
    if not cfg_now:
        return None
    zone = next((z for z in e.streets.values() if z["key"] == cfg_now["start"]), None)
    if not zone:
        return None
    gate = zone["sites"][cfg_now["site"]]["rooms"][0]["address"]
    remaining = offer["until"] - e._campaign_minute()
    if remaining <= 0:
        return None
    actions = []

    def option(kind, title, minutes):
        if minutes <= remaining:
            actions.append({"kind":kind, "title":title, "minutes":minutes, "label":PREFIX+kind})

    remaining_minutes = f"{remaining // 60} ч {remaining % 60} мин"
    msg = (f"Резервное место второго пилота. До закрытия ведомости {remaining_minutes}. "
           f"При подтверждённом прибытии заплатят {offer['quote']} ₡.")
    if s.current_location.get("place") == gate:
        if not offer.get("read"):
            option("read", "Запросить условия рейса", 15)
        if offer.get("read"):
            option("fly", "Занять место второго пилота", 20)
        option("pass", "Отказаться от места на рейсе", 5)
    else:
        msg += " Подтвердить можно только у диспетчерской: " + gate + "."
    return {"title":"Вакантная вахта", "text":msg,"actions":actions}


def route(e, text):
    plain = district_incidents.clean(text)
    if not (text.startswith(PREFIX) or plain in VERBS):
        return None
    show = view(e)
    matched = next((x for x in (show or {}).get("actions", ()) if x["label"] == text or x["kind"] == VERBS.get(plain)), None)
    if not matched:
        return {"error":"Это действие пока недоступно. Проверь условия, место и срок рейса.",
                "game_state":e._get_client_state()}
    s = e.state
    offer = s.citylife[KEY]
    kind = matched["kind"]
    minutes = matched["minutes"]
    if kind == "read":
        spec = planet_arrival(e.galaxy_map, s.current_location["planet"], *offer["destination"])
        if not spec:
            return {"error":"Маршрут больше не доступен.","game_state":e._get_client_state()}
        offer["read"] = True
        _, flight_hours = spec
        msg = (f"Диспетчер показывает условия: разовая вахта, перелёт {flight_hours} ч. "
               f"Оплата {offer['quote']} ₡ по прибытии. Борт и груз остаются у TerraLogistics.")
    elif kind == "pass":
        offer["contract"] = "passed"
        msg = "Диспетчер освобождает место для запасного. Ты остаёшься в Нью-Токио."
    else:
        spec = planet_arrival(e.galaxy_map, s.current_location["planet"], *offer["destination"])
        if not spec or s.character.get("skills", {}).get("piloting", 0) < cfg(e)["skill"]:
            return {"error":"Нет подтверждённого маршрута или действующего допуска.",
                    "game_state":e._get_client_state()}
        loc, flight_hours = spec
        # No extra information, earned wage or ship is granted by narration.
        offer["contract"] = "arrived"
        s.current_location = loc
        minutes += flight_hours * 60
        s.character["credits"] += offer["quote"]
        msg = (f"Порт закрыл ведомость. Через {flight_hours} ч корабль сел в Южнополярной колонии. "
               f"Вахта закрыта: +{offer['quote']} ₡. Дальше ты свободен.")
    s.conversation_history.append({"role":"user","content":matched["title"]})
    result = e._finish_timed_action(matched["title"],msg,minutes)
    continuity.record(s, citylife.day_at(e._campaign_minute()), msg, "opening_flight")
    result["game_state"] = e._get_client_state()
    return result
