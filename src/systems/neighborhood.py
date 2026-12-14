"""Optional 2387 playtest. Local shifts, mutual aid and district stocks."""

from . import corridor

GOODS = {"food": "обеды", "parts": "детали"}
OPENING = {"Земля": (6, 4), "Луна": (3, 2), "Марс": (4, 5)}
FIELDS = ("planet", "city", "district")
VISIT = "Войти · "


def install(run):
    # Old saves start observing the market today. No retroactive debts or contacts.
    if run and "network" not in run:
        run["network"] = dict(
            closed=run["day"] - 1,
            promise=None,
            outcomes={},
            traded=0,
            stock={k: dict(zip(GOODS, v)) for k, v in OPENING.items()},
            relief={},
            notices={},
        )


def where(data, key):
    return data["outposts"].get(key) or {**corridor.BASE, **data["rooms"][key]}


def full_address(data, key):
    room = where(data, key)
    return " › ".join([room[k] for k in FIELDS] + [corridor.address(room)])


def same_district(state, room):
    return all(state.current_location.get(k) == room[k] for k in FIELDS)


def remember(state, data, npc, text, delta):
    reg = state.npc_registry
    reg.npcs.setdefault(
        npc["name"],
        dict(
            name=npc["name"],
            role=npc["role"],
            appearance=[npc["look"]],
            faction=npc["group"],
            planet=where(data, npc["morning"])["planet"],
            importance="notable",
            speech_style="разговорный",
            met_count=0,
            disposition="нейтральный",
            notes=[],
        ),
    )
    reg.record_encounter(
        npc["name"],
        turn=state.world_sim.turn_count,
        context=text,
        note=text,
        disposition_change=delta,
    )


def advance(state, data):
    run = state.corridor
    net = run["network"]
    while net["closed"] < run["day"] - 1:
        net["closed"] += 1
        day = net["closed"]
        p = net["promise"]
        if p and p["due"] <= day:
            npc = data["people"][p["id"]]
            net["outcomes"][p["id"]] = "missed"
            net["promise"] = None
            remember(state, data, npc, npc["missed"], -1)
            notice = f"День {day + 1} · {npc['name']} · {npc['missed']}"
            run["journal"] = (run["journal"] + [notice])[-24:]
        for index, planet in enumerate(OPENING):
            stocks = net["stock"][planet]
            # A double consumption day, a periodic delivery, then a voluntary shift.
            for i, item in enumerate(GOODS):
                phase = day + 2 * index + i
                delivery = 3 if phase % 3 == 0 else 0
                stocks[item] = max(
                    0, min(10, stocks[item] + delivery - 1 - (phase % 4 == 0))
                )
            helpers = [
                k
                for k, n in data["people"].items()
                if where(data, n["morning"])["planet"] == planet
                and stocks[n["need"]] < 3
            ]
            net["relief"][planet] = None
            net["notices"][planet] = "Обе смены идут по обычному расписанию."
            if helpers:
                key = helpers[day % len(helpers)]
                npc = data["people"][key]
                net["relief"][planet] = key
                stocks[npc["need"]] += 1
                net["notices"][planet] = (
                    f"{npc['name']} берёт дежурство, на складе +1 ({GOODS[npc['need']]}). "
                    "До полуночи остаётся на утреннем месте."
                )


def rate(stocks, item):
    return (30 if item == "food" else 48) + max(0, 5 - stocks[item]) * 8


def view(state, data, now):
    run = state.corridor
    net = run["network"]
    day = run["day"]
    elapsed = (now - run["since"]) % corridor.DAY
    planet = state.current_location.get("planet")
    room = corridor.position(state, data)
    people, buttons = [], []
    p = net["promise"]
    task = ""
    if p:
        npc = data["people"][p["id"]]
        task = (
            f"{npc['name']} · {npc['action']} · {full_address(data, npc['to'])}. "
            f"До 08:00 дня {p['due'] + 1} · {p['pay']} ₡."
        )
    result = dict(
        task=task,
        people=people,
        actions=buttons,
        market="",
        notice="",
        look="",
        place="",
        location_id=None,
        present=[],
    )
    if planet not in OPENING:
        return result

    def add(label, minutes, op, key=""):
        buttons.append(
            dict(label=corridor.PREFIX + label, minutes=minutes, op=op, key=key)
        )

    reachable = corridor.paths(run, data, room) if room else {}
    for key, r in data["outposts"].items():
        if same_district(state, r):
            if state.current_location.get("place") == corridor.address(r):
                room = key
                result["look"] = r["look"]
            else:
                add(VISIT + corridor.address(r), 5, "visit", key)
    if not (room or buttons):
        return result

    result["location_id"] = room
    stocks = net["stock"][planet]
    result["place"] = state.current_location["district"]
    result["market"] = " · ".join(
        f"{name} × {stocks[item]} по {rate(stocks, item)} ₡"
        for item, name in GOODS.items()
    )
    result["notice"] = net["notices"].get(planet, "Смена началась в 08:00.")
    if planet != "Земля":
        add("Дождаться утра", corridor.DAY - elapsed, "wait")
    if elapsed < 480:
        add("Дождаться вечерней смены", 480 - elapsed, "wait")
    origin = state.character.get("origin") or ""
    for key, n in data["people"].items():
        at = (
            n["morning"]
            if elapsed < 480 or net["relief"].get(planet) == key
            else n["evening"]
        )
        # School funding changes the evening address after the public decision.
        season = run.get("season")
        if key == "sae" and season and season["closed"] >= 35 and elapsed >= 480:
            if "diner" in season["flags"]:
                at = "cafe"
            elif "class" not in season["flags"]:
                continue
        site = where(data, at)
        if elapsed >= 960 or not same_district(state, site):
            continue
        here = at == room
        line = n["name"] + " · " + n["role"] + " · " + site["name"]
        if here:
            result["present"].append({"id": key, "name": n["name"], "role": n["role"]})
            line += " · " + n["look"]
            outcome = net["outcomes"].get(key)
            if outcome:
                line += " " + n["familiar" if outcome == "done" else "missed"]
            elif not p:
                line += " «" + n["ask"] + "»"
                pay = rate(stocks, n["need"]) + 25
                add(f"Обещать помощь · {n['name']} · {pay} ₡", 10, "accept", key)
                line += " Куда идти — " + full_address(data, n["to"])
        elif at in reachable and elapsed + reachable[at][0] < (
            480 if elapsed < 480 else 960
        ):
            add("Найти · " + n["name"], reachable[at][0], "walk", at)
        people.append(line)
    if elapsed >= 960:
        result["notice"] = (
            "Ночная смена закрыта для посетителей. Жители вернутся в 08:00."
        )
    if p and room:
        npc = data["people"][p["id"]]
        dest = npc["to"]
        if room == dest or dest in reachable:
            local = (
                planet == "Земля"
                and origin == "ORIGIN_EARTH_SLUMS"
                or planet == "Марс"
                and origin.startswith("ORIGIN_MARS_")
                or planet == "Луна"
                and origin.startswith(("ORIGIN_LUNA_", "ORIGIN_MOON_"))
            )
            duration = (35 if local else 60) + (
                0 if dest == room else reachable[dest][0]
            )
            if local:
                result["task"] += (
                    " Знакомые порядки по месту происхождения экономят 25 минут."
                )
            if duration <= (p["due"] - day + 1) * corridor.DAY - elapsed:
                add(npc["action"], duration, "finish", p["id"])
    if (
        room in ("depot", "stores", "garage", "permit", "kitchen")
        and day != net["traded"]
    ):
        for item, name in GOODS.items():
            price = rate(stocks, item)
            if stocks[item] < 10 and state.character["credits"] >= price:
                add(f"Пополнить запас · {name} · −{price} ₡", 20, "stock", item)
    return result


def act(state, data, now, text):
    action = next(
        (a for a in view(state, data, now)["actions"] if a["label"] == text), None
    )
    if not action:
        return None
    run = state.corridor
    net = run["network"]
    run["revision"] += 1
    planet = state.current_location["planet"]
    stocks = net["stock"][planet]
    op, key, minutes = action["op"], action["key"], action["minutes"]
    if op == "wait":
        return "На доске появилось новое расписание.", minutes
    if op == "visit":
        room = data["outposts"][key]
        state.current_location["place"] = corridor.address(room)
        return room["look"], minutes
    if op == "walk":
        corridor.enter(state, data, key)
        return data["rooms"][key]["look"], minutes
    if op == "stock":
        price = rate(stocks, key)
        state.character["credits"] -= price
        if run.get("season") and run["day"] <= 90:
            run["season"]["cost"] += price
        stocks[key] = min(10, stocks[key] + 2)
        net["traded"] = run["day"]
        msg = f"Взнос принят. Местный запас ({GOODS[key]}) теперь {stocks[key]}."
    else:
        npc = data["people"][key]
        need = npc["need"]
        if op == "accept":
            net["promise"] = dict(
                id=key, due=run["day"] + 1, pay=rate(stocks, need) + 25
            )
            msg = f"{npc['name']} · {npc['title']}. Договорились. {full_address(data, npc['to'])}."
            remember(state, data, npc, msg, 0)
        else:
            if planet == "Земля":
                corridor.enter(state, data, npc["to"])
            pay = net["promise"]["pay"]
            state.character["credits"] += pay
            if run.get("season") and run["day"] <= 90:
                run["season"]["income"] += pay
            stocks[need] = min(10, stocks[need] + 2)
            net["outcomes"][key] = "done"
            net["promise"] = None
            msg = f"{npc['result']} +{pay} ₡."
            remember(state, data, npc, msg, 1)
    if state.orbit and planet == "Земля" and op != "accept" and (key if op == "stock" else need) == "food":
        state.orbit["boost"] = min(5, state.orbit["boost"] + 1)
        msg += " Столовая освободила место для следующей партии."
    corridor.record(run, msg)
    return msg, minutes
