"""One Tokyo food contract. All quantities are lots, all money integer credits.
Only the small local contractors can fail, never the parent organizations.
"""

from . import corridor


def data(kb, name):
    raw = kb.get_file(name + ".json") or {}
    return raw.get("data", raw)


def install(engine, day):
    s = engine.state
    if s.orbit or "ind" not in s.citylife.get("districts", {}):
        return
    cfg = data(engine.kb, "citylife_2387").get("orbit")
    if not cfg:
        return
    factions = {r["id"]: r for r in data(engine.kb, "FACTIONS_MASTER")["factions"]}
    resource = next(
        x
        for x in data(engine.kb, "ECONOMY")["resources"]
        if x["name"] == cfg["resource"] and x["unit"] == "т"
    )
    route = next(
        x
        for x in data(engine.kb, "TRADE_ROUTES_MASTER")["routes"]
        if x["id"] == cfg["route"]
    )
    groups = [
        dict(
            o,
            name=factions[o["id"]]["name"],
            term=0,
            losses=0,
            wins=0,
            failures=0,
            until=0,
        )
        for o in cfg["offices"]
    ]
    travel = route["base_travel_time_days"]
    s.orbit = {
        "start": day,
        "period": 0,
        "groups": groups,
        "unit": max(1, resource["base_price"] * cfg["kg_per_lot"] // 1000),
        "item": cfg["item"],
        "stock": 12,
        "import_day": travel,
        "travel": travel,
        "route": route["name"],
        "news": [],
        "memory": {},
        "contract": None,
        "support": "",
        "boost": 0,
        "short": 0,
        "delivered": 0,
        "used": 0,
        "made": 0,
        "sold": 0,
        "imports": 0,
        "revision": 0,
    }
    # A migrated slot starts now, even in the middle of a district cycle.
    s.orbit["next"] = s.citylife["epoch"] + (s.citylife["blocks"] + 1) * 5
    if s.orbit["next"] - day < 5:
        s.orbit["next"] += 5
    s.orbit["import_day"] += s.orbit["next"] - day - 5


def local(s):
    return (
        s.orbit
        and s.current_location.get("city") == corridor.BASE["city"]
        and s.current_location.get("planet") == "Земля"
    )


def remember(s, key, msg):
    m = s.orbit["memory"]
    m.pop(key, None)
    m[key] = {"period": s.orbit["period"], "text": msg[:260]}
    if len(m) > 24:
        del m[next(iter(m))]


def post(o, msg):
    o["news"] = (o["news"] + [f"Сводка №{o['period']} · {msg}"])[-8:]


def tariff(o):
    return 125 if o["stock"] <= 3 else 90 if o["stock"] >= 14 else 100


def offers(s, items):
    if not local(s):
        return items
    o = s.orbit
    for i in items:
        if i["id"] == o["item"]:
            if not o["stock"]:
                return [it for it in items if it["id"] != o["item"]]
            i["price"] = max(1, i["price"] * tariff(o) // 100)
            i["stock"] = o["stock"]
    return items


def sale(s, item):
    if local(s) and item["id"] == s.orbit["item"]:
        o = s.orbit
        o["stock"] -= 1
        o["sold"] += 1
        o["revision"] += 1
        remember(
            s,
            "purchase",
            f"Касса · куплен рацион за {item['price']} ₡. Остаток после покупки — {o['stock']}.",
        )


def extra(state, zone, index):
    o = state.orbit
    if not o or zone["key"] != "ind":
        return 0
    return 20 if o.get("hiring") == index else 0


def suspended(s, key, index):
    return key == "ind" and any(
        g["site"] == index and g["until"] > s.orbit["period"]
        for g in s.orbit.get("groups", [])
    )


def settle(s, day):
    o = s.orbit
    if not o or day < o["next"]:
        return
    o["next"] += 5
    o["period"] += 1
    n = o["period"]
    area = s.citylife["districts"]["ind"]
    firms = area["firms"]
    groups = o["groups"]
    # The kitchen pays on delivery. Previous loads cannot be sold twice.
    inbound = o["contract"]
    o["contract"] = None
    delivered = 0
    if inbound:
        seller = groups[inbound["owner"]]
        delivered = inbound["qty"]
        seller["budget"] += inbound["payment"]
        o["stock"] += delivered
        o["delivered"] += delivered
        # Household allocations are part of demand, never a second sale.
        if inbound.get("backed"):
            remember(
                s,
                "tender",
                f"Договор №{n - 1} закрыт. {seller['name']} доставила {delivered} партий.",
            )
        if seller["id"] == "NF8":
            poorest = sorted(area["homes"], key=lambda h: h["cash"])[
                : min(2, delivered)
            ]
            for home in poorest:
                home["meal_credit"] = o["unit"]
            post(o, "OPA · двум семьям зачли стоимость продуктов в расходах.")
        post(
            o,
            f"{seller['name']} доставила {delivered} партий. Договор №{n - 1} закрыт.",
        )
    if day - o["start"] >= o["import_day"]:
        o["import_day"] += o["travel"]
        o["stock"] += 8
        o["imports"] += 8
        post(o, f"Пришло 8 партий · {o['route']}.")
    demand = len(area["homes"]) + int(firms[3]["queue"] >= 6) + (n % 3 == 1)
    used = min(demand, o["stock"])
    o["used"] += used
    o["stock"] -= used
    o["short"] = demand - used
    if o["short"]:
        firms[3]["lost"] += 1
        post(o, f"Столовая недополучила {o['short']} партий. Очередь растёт.")
    # Every active office pays overhead, including the losing bidder.
    bids = []
    for i, g in enumerate(groups):
        if g["until"] > n:
            continue
        if g["until"]:
            g.update(until=0, budget=18 * o["unit"])
            post(o, g["name"] + " · новый местный подрядчик получил стартовый взнос.")
        g["budget"] -= g["levy"]
        if g["budget"] < o["unit"] * 4:
            g.update(
                until=n + 2,
                failures=g["failures"] + 1,
                term=g["term"] + 1,
                losses=0,
                budget=max(0, g["budget"]),
            )
            post(
                o,
                g["name"] + " · банкротство подрядчика. Новый найм закрыт на 10 суток.",
            )
            continue
        score = 2 * (i == n % 2) + min(4, g["losses"]) + int(g["term"] % 2 == 1)
        score += 6 * (o["support"] == g["id"]) + min(2, firms[g["site"]]["jobs"])
        score += int((i == 0 and o["stock"] < 4) or (i == 1 and o["stock"] >= 4))
        # A new delegate can negotiate one priority slot. A player recommendation
        # changes the bid but cannot guarantee a permanent monopoly.
        if g.pop("priority", False):
            score += 8
        bids.append((score, i))
    o["hiring"] = None
    if bids:
        _, idx = max(bids)
        g = groups[idx]
        firm = firms[g["site"]]
        bonus = (
            o["boost"]
            + min(2, firms[0]["jobs"] + firm["jobs"])
            + int(area["backed"] == 2)
        )
        quantity = min(
            g["budget"] // o["unit"],
            max(
                4,
                g["capacity"]
                + 2 * (o["stock"] <= 3 and n > 1)
                + bonus
                - min(3, firm["queue"] // 4)
                - min(2, firm["lost"]),
            ),
            max(4, 16 - o["stock"]),
        )
        g["budget"] -= quantity * o["unit"]
        g["wins"] += 1
        g["losses"] = 0
        # Public kitchen order, costs paid up front. Unsold capacity has no value.
        o["contract"] = {
            "owner": idx,
            "backed": bool(o["support"]),
            "qty": quantity,
            "payment": quantity * (o["unit"] + 8),
            "due": o["next"],
        }
        o["made"] += quantity
        o["hiring"] = g["site"]
        firm["queue"] = min(14, firm["queue"] + 2)
        post(
            o,
            f"Договор №{n} · {g['name']}, в пути {quantity}. Прибавка за срочную работу +20 ₡.",
        )
        if o["support"]:
            remember(
                s,
                "tender",
                f"Договор №{n} выиграла {g['name']}. В пути {quantity} партий.",
            )
        for _, other in bids:
            if other == idx:
                continue
            runner = groups[other]
            runner["losses"] += 1
            if runner["losses"] >= 3:
                runner.update(losses=0, term=runner["term"] + 1, priority=True)
                post(
                    o,
                    runner["name"]
                    + " · смена руководителя после трёх проигрышей. Следующая заявка приоритетная.",
                )
    else:
        post(o, "Нет заявок. Поставки остановлены до открытия нового участка.")
    o["summary"] = (
        f"Склад · поступило от участков {delivered}, выдано {used} из {demand}. Остаток {o['stock']}."
    )
    o.update(boost=0, support="", revision=o["revision"] + 1)


def deadline(s, day):
    b = s.orbit.get("bio")
    if b and not b["paid"] and not b.get("late") and day >= b["due"]:
        b["late"] = True
        f = s.npc_registry.npcs[b["friend"]]
        f["friend"] = False
        f["trust"] = max(0, f["trust"] - 1)
        remember(
            s,
            "arrears",
            f"{f['name']} больше не поручается за тебя. Семья ждёт перевода.",
        )
