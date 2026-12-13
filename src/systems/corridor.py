"""Optional district campaign. Only player_view is supplied to the narrator/UI."""

from heapq import heappop, heappush

FILE = "corridor_2387.json"
DAY = 1440
PREFIX = "Район · "
BASE = dict(
    planet="Земля",
    country="Япония",
    city="Нью-Токио",
    district="Индустриальный коридор",
)
GROUPS = {"house": "Соседи", "shop": "Мастера", "office": "Бюро"}


def address(room):
    return " › ".join(room[k] for k in ("street", "building", "name"))


def enter(state, data, place):
    state.corridor["room"] = place
    state.current_location = {**BASE, "place": address(data["rooms"][place])}


def start(state, data, role, now):
    state.corridor = dict(
        role=role,
        since=now,
        day=1,
        done=[],
        items=[],
        trust=dict.fromkeys(GROUPS, 0),
        journal=[],
        revision=0,
    )
    hero = data["roles"][role]
    enter(state, data, hero["start"])
    return "\n\n".join(
        [hero["intro"], hero["scope"], data["rooms"][hero["start"]]["look"]]
    )


def local(state):
    return all(state.current_location.get(k) == v for k, v in BASE.items())


def position(state, data):
    room = state.corridor["room"]
    if local(state) and state.current_location.get("place") == address(
        data["rooms"][room]
    ):
        return room
    return None


def allowed(run, key):
    if key.startswith("@"):
        return run["trust"][key[1:]] >= 3
    return not key or key == run["role"] or key in run["items"]


def events(run, data):
    day = run["day"]
    for e in data["events"]:
        if e["id"] in run["done"]:
            continue
        if day <= 7 and e["day"] == day and e["role"] in ("all", run["role"]):
            yield e
        if day > 7 and e["role"] == "cycle" and (day - 8) % 12 == 2 * (e["day"] - 8):
            yield e


def record(run, message):
    run["journal"] = (run["journal"] + [f"День {run['day']} · {message}"])[-24:]


def tick(state, data, now, on_close=None):
    run = state.corridor
    target = 1 + (now - run["since"]) // DAY
    if target <= run["day"]:
        return
    # Every day in the active season has independent expenses and deadlines.
    run["revision"] += 1
    while run["day"] < target:
        for e in events(run, data):
            record(run, e["source"] + " · " + e["idle"])
        if run["day"] == 6:
            record(
                run,
                "Табло · Прямой рейс до доков "
                + (
                    "продлён на сутки."
                    if "bus" in run["items"]
                    else "снят. Обход через весовую."
                ),
            )
        if on_close and run.get("season"):
            on_close(state, data)
        run["day"] += 1
        run["done"].clear()
        if run["day"] >= (91 if run.get("season") else 8) and target - run["day"] > 52:
            run["day"] = target - 52


def roads(run, data):
    for a, b, cost in data["links"]:
        if (
            (a, b) == ("stop", "dock")
            and run["day"] >= 7
            and not run.get("season", {}).get("bus")
            and not (run["day"] == 7 and "bus" in run["items"])
        ):
            continue
        yield a, b, cost


def paths(run, data, start):
    queue, found = [(0, start, [])], {}
    while queue:
        cost, room, path = heappop(queue)
        if room in found:
            continue
        found[room] = cost, path
        for a, b, minutes in roads(run, data):
            if room not in (a, b):
                continue
            dest = b if room == a else a
            if dest not in found and allowed(run, data["rooms"][dest]["key"]):
                heappush(queue, (cost + minutes, dest, path + [dest]))
    return found


def options(state, data, now):
    """Build legal operations afresh. Do not trust travel times or rewards from clients."""
    run = state.corridor
    if not local(state):
        return
    room = position(state, data)
    remaining = run["since"] + DAY * run["day"] - now
    if not room:
        yield PREFIX + "Войти через платформу Б", 5, "stop", None, None
        return
    available = paths(run, data, room)
    for dest, (cost, path) in available.items():
        if len(path) == 1:
            yield (
                PREFIX + "Идти · " + data["rooms"][dest]["name"],
                cost,
                dest,
                None,
                None,
            )
    for e in events(run, data):
        place = e["place"]
        if place not in available:
            continue
        for choice in e["choices"]:
            minutes = choice["minutes"] + available[place][0]
            if minutes <= remaining and allowed(run, choice["need"]):
                yield PREFIX + choice["label"], minutes, place, e, choice
    yield PREFIX + "До следующего утра", remaining, None, None, None


def act(state, data, now, action):
    run = state.corridor
    for label, minutes, dest, event, choice in options(state, data, now):
        if label != action:
            continue
        run["revision"] += 1
        if not dest:
            return (
                "Наступает восемь утра. Изменения за сутки можно посмотреть в журнале района.",
                minutes,
            )
        enter(state, data, dest)
        if not event:
            return data["rooms"][dest]["look"], minutes
        group = choice["group"]
        run["trust"][group] = min(5, run["trust"][group] + 1)
        run["done"].append(event["id"])
        result = choice["result"]
        if choice["give"]:
            run["items"].append(choice["give"])
            result += " У тебя теперь есть «" + data["items"][choice["give"]] + "»."
        record(run, event["title"] + " · " + result)
        return result, minutes
    return None


def dispatch(state):
    """Communications about the shared shipment, filtered by the recipient."""
    p, run = state.critical_shipment, state.corridor
    if not p:
        return ""
    role, day = run["role"], run["day"]
    if role == "tech":
        return (
            "Мастерская · "
            + {
                "briefing": "Идёт приёмка. Акт доступен у стенда до завтра, 08:00.",
                "reviewed": "Акт открыт. Решение о допуске принимает инспектор.",
                "scheduled": "Есть бронь на отправку.",
                "in_transit": "Перевозчик подтвердил отправление.",
                "arrived": "Приёмка на Луне подтверждена.",
            }[p["stage"]]
        )
    if role == "city":
        if p["stage"] == "arrived":
            return "Сводка перевозчика · Приёмка завершена. Развозка переведена на обычный график."
        if day == 1:
            return "Бюро · Порт просит резервную машину на случай переноса окна. Акт находится у надзора."
        return (
            "Бюро · Первое окно пропущено. График портовой смены изменён."
            if p["route"] == "decline"
            else "Бюро · Машина передана по графику перевозчика."
        )
    if day == 1:
        return "Чат дома · Слух про отмену лунного рейса. Источник не указан."
    if day >= 7:
        return (
            "Сестра · «Снова пускают коротким путём. Я посплю лишних двадцать минут»."
        )
    if p["route"] == "decline":
        return "Сестра · «Ремонт отложили. К врачу теперь через школу»."
    return "Сестра · «Вижу новую дату ремонта. Попросила поменять мне смену»."


def view(state, data, now):
    run = state.corridor
    hero = data["roles"][run["role"]]
    room = position(state, data)
    choices = list(options(state, data, now))
    scenes = []
    for e in events(run, data):
        if not local(state):
            break
        key = data["rooms"][e["place"]]["key"]
        reason = ""
        if not allowed(run, key):
            reason = "Нужен документ · " + data["items"].get(key, "закрытый доступ")
        elif not room:
            reason = "Сначала войди в район через платформу."
        elif not any(item[3] == e for item in choices):
            reason = "До конца смены не хватает времени. Итог придёт в журнал."
        scenes.append(
            dict(
                title=e["title"],
                source=e["source"],
                setup=e["setup"],
                reason=reason,
                address=address(data["rooms"][e["place"]]),
                id=e["id"],
            )
        )
    return dict(
        role=hero["name"],
        day=run["day"],
        scope=hero["scope"],
        tone=hero["tone"],
        revision=run["revision"],
        dispatch=dispatch(state),
        look=data["rooms"][room]["look"]
        if room
        else "Для местных дел вернись в Индустриальный коридор.",
        scenes=scenes,
        journal=run["journal"],
        items=[hero["tool"]] + [data["items"][x] for x in run["items"]],
        trust=[f"{GROUPS[k]} {v}/5" for k, v in run["trust"].items()],
        actions=[
            dict(label=a, minutes=m, scene=e["id"] if e else None)
            for a, m, _, e, _ in choices
        ],
    )
