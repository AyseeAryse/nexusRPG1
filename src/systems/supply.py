"""One Tokyo food contract. All quantities are lots, all money integer credits.
Only the small local contractors can fail, never the parent organizations.
"""

from . import economic_scale as econ, corridor, market_network, ration_finance as finance, solar_exchange

# Both public panels use the canonical settlement ledger, not simulated headlines.
BLOCK = 5
RECEIPTS = 4
SOURCE = "Хозяйственная сводка Нью-Токио"


def data(kb, name):
    raw = kb.get_file(name + ".json") or {}
    return raw.get("data", raw)


def install(engine, day):
    s = engine.state
    if "ind" not in s.citylife.get("districts", {}):
        return
    cfg = econ.shape(s, "tokyo", data(engine.kb, "citylife_2387").get("orbit"))
    if not cfg:
        return
    if s.orbit:
        finance.install(s, cfg.get("finance"))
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
        "unit": cfg.get("unit", max(1, resource["base_price"] * cfg["kg_per_lot"] // 1000)),
        "margin": cfg.get("tender_margin",8),
        "retail": {k:cfg[k] for k in ("pack_price","packs_per_lot") if k in cfg},
        "item": cfg["item"],
        "stock": 12,
        "import_day": travel,
        "travel": travel,
        "route": route["name"],
        "news": [],
        "delay_queue": cfg.get("delay_queue", 12),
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
    finance.install(s, cfg.get("finance"))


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


def ration_price(o, base_price):
    return max(1, o.get("retail", {}).get("pack_price",base_price) * tariff(o) // 100)


def offers(s, items, base_prices):
    if not local(s):
        return items
    o = s.orbit
    retail = o.get("retail",{})
    available = econ.retail_count(o["stock"], retail.get("loose",0), econ.size(retail))
    for i in items:
        if i["id"] == o["item"]:
            if not available:
                return [it for it in items if it["id"] != o["item"]]
            # This managed market follows settled stock, not global per-turn
            # random headline inflation. Reputation can still change a quote.
            i["price"] = ration_price(o, base_prices[i["id"]])
            i["stock"] = available
            if retail:
                i["base_price"] = retail["pack_price"]
                i["stats"] = "Один индивидуальный паёк на трое суток"
    return items


def sale(s, item, minute):
    """Return true only if the managed market posted the wallet debit."""
    if local(s) and item["id"] == s.orbit["item"]:
        o = s.orbit
        tracked = finance.active(s)
        retail = o.get("retail", {})
        seq = f"pack:{retail.get('sold_packs',0) + 1}" if retail else o["sold"] + 1
        if tracked:
            finance.receipt(s, "retail", seq, "hero:wallet", finance.KITCHEN,
                            item["price"], minute, "Продажа районного рациона", wallet=s.character)
        o["stock"], loose, opened = econ.open_and_sell(o["stock"],retail.get("loose",0),econ.size(retail))
        o["sold"] += int(opened)
        if retail:
            retail["loose"] = loose
            retail["sold_packs"] = retail.get("sold_packs",0) + 1
        o["revision"] += 1
        remember(
            s,
            "purchase",
            f"Касса · куплен рацион за {item['price']} ₡. Остаток индивидуальных пайков — {econ.retail_count(o['stock'],loose,econ.size(retail))}.",
        )
        return tracked
    return False


def extra(state, zone, index):
    o = state.orbit
    if not o or zone["key"] != "ind":
        return 0
    return 20 if o.get("hiring") == index else 0


def preparation_site(s, zone):
    o = s.orbit
    if zone["key"] != "ind" or not o:
        return None
    contract = o["contract"]
    if not contract or contract.get("delayed"):
        return None
    site = o["groups"][contract["owner"]]["site"]
    firm = s.citylife["districts"]["ind"]["firms"][site]
    return site if firm["queue"] >= o.get("delay_queue", 12) else None


def suspended(s, key, index):
    return key == "ind" and any(
        g["site"] == index and g["until"] > s.orbit["period"]
        for g in s.orbit.get("groups", [])
    )


def settle(s, day, extra_shift=False):
    o = s.orbit
    if not o or day < o["next"]:
        return
    o["next"] += BLOCK
    o["period"] += 1
    n = o["period"]
    area = s.citylife["districts"]["ind"]
    firms = area["firms"]
    groups = o["groups"]
    tracked = finance.active(s)
    minute = day * 1440 + 480
    # The kitchen pays on delivery. Previous loads cannot be sold twice.
    inbound = o["contract"]
    delivered = imported = meal_recipients = 0
    carrier = groups[inbound["owner"]] if inbound else None
    delayed = dock_delayed = False
    old_stock = o["stock"]
    old_tariff = tariff(o)
    if inbound and day >= inbound["due"]:
        inbound.setdefault("first_due", inbound["due"])
        firm = firms[carrier["site"]]
        # One overdue period at most. Ordinary completed jobs at this same
        # firm (including district work) reduce the actual preparation load.
        load = max(0, firm["queue"] - 2 * firm["jobs"] - 2 * extra_shift)
        delayed = not inbound.get("delayed") and load >= o.get("delay_queue", 12)
        if delayed:
            inbound.update(delayed=True, due=o["next"])
        elif market_network.food_timeout(s, day, inbound):
            if tracked and inbound.get("escrowed"):
                finance.receipt(s, "return", inbound["placed"], finance.ESCROW, finance.KITCHEN,
                                inbound["payment"], minute, "Оплата возвращена при истечении заказа")
            o["cancelled"] = o.get("cancelled", 0) + inbound["qty"]
            post(o, "Истёк заказ столовой. Партия остаётся у поставщика; оплата не перечислена.")
            inbound = None
            o["contract"] = None
        elif not market_network.accept_food(s, day, inbound["qty"]):
            dock_delayed = delayed = True
            inbound.update(due=o["next"])
        else:
            o["contract"] = None
    if inbound and o["contract"] is None:
        seller = carrier
        delivered = inbound["qty"]
        if tracked:
            source = finance.ESCROW if inbound.get("escrowed") else finance.KITCHEN
            finance.receipt(s, "delivery", inbound["placed"], source, finance.account_for(seller),
                            inbound["payment"], minute, "Поставку приняли у районной столовой")
            seller["budget"] = finance.balance(s, finance.account_for(seller))
        else:
            seller["budget"] += inbound["payment"]
        o["stock"] += delivered
        o["delivered"] += delivered
        # Household allocations are part of demand, never a second sale.
        if inbound.get("backed"):
            remember(
                s,
                "tender",
                f"{seller['name']} · принято {delivered} партий. Поставку оплатили.",
            )
        if seller["id"] == "NF8":
            poorest = sorted(area["homes"], key=lambda h: h["cash"])[
                : min(2, delivered)
            ]
            meal_recipients = len(poorest)
            for home in poorest:
                home["meal_credit"] = o["unit"]
            post(o, f"OPA · продуктовых зачётов семьям: {meal_recipients}.")
        post(
            o,
            f"{seller['name']} · принято {delivered} партий; поставка оплачена.",
        )
    import_cost = 8 * o["unit"]
    if day - o["start"] >= o["import_day"] and (not tracked or finance.balance(s, finance.KITCHEN) >= import_cost):
        if tracked:
            finance.receipt(s, "import", n, finance.KITCHEN, finance.IMPORTER,
                            import_cost, minute, "Приняты партии по устоявшемуся маршруту")
        o["import_day"] += o["travel"]
        imported = 8
        o["stock"] += imported
        o["imports"] += imported
        post(o, f"Пришло 8 партий · {o['route']}.")
    from_mars = solar_exchange.ration_import(s)
    if from_mars:
        imported += from_mars
        o["stock"] += from_mars
        o["imports"] += from_mars
        post(o, f"По рейсу с Марса пришло партий: {from_mars}.")
    demand = len(area["homes"]) + int(firms[3]["queue"] >= 6) + (n % 3 == 1)
    used = min(demand, o["stock"])
    o["used"] += used
    o["stock"] -= used
    o["short"] = demand - used
    m = market_network.active(s, day)
    if tracked and m:
        # Household allocations are already counted in "used"; bill those
        # servings from the existing grocery allowance, not as a retail sale.
        homes = area["homes"]
        direction = (n - 1) % len(homes)
        for i, home in enumerate(homes):
            if (i - direction) % len(homes) < min(used, len(homes)):
                home["food_charge"] = m["policy"]["food_household_rate_per_lot"] * tariff(o) // 100
    reserve_cost = o["short"] * max(1, o["unit"] // 2)
    if reserve_cost:
        firms[3]["lost"] += 1
        # Households buy replacement meals, not these nonexistent lots. The
        # levy is distributed once in the same settlement as income and bills.
        part, rem = divmod(reserve_cost, len(area["homes"]))
        for i, home in enumerate(area["homes"]):
            home["meal_reserve"] = part + (i < rem)
        post(o, f"Столовая недополучила {o['short']} партий. Семьи переходят на замещающие закупки.")
    # Every active office pays overhead, including the losing bidder.
    bids = []
    for i, g in enumerate(groups):
        if g["until"] > n:
            continue
        if g["until"]:
            if tracked:
                if not finance.restart(s, g, n, minute):
                    g["until"] = n + 1
                    post(o, g["name"] + " · фонд не оплатил открытие участка.")
                    continue
                g["until"] = 0
            else:
                # A legacy mode may still advance without retroactive balances,
                # but does not get a synthetic restart grant.
                if g["budget"] < 4 * o["unit"] + g["levy"]:
                    continue
                g["until"] = 0
            post(o, g["name"] + " · местный участок снова открыт.")
        if tracked:
            account = finance.account_for(g)
            paid = min(g["levy"], finance.balance(s, account))
            finance.receipt(s, "overhead", f"{n}:{g['id']}", account, finance.WORK,
                            paid, minute, "Оплата текущих расходов участка")
            g["budget"] = finance.balance(s, account)
        else:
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
        if o["contract"]:
            continue  # One slot: do not award or pay for the same truck twice.
        score = 2 * (i == n % 2) + min(4, g["losses"]) + int(g["term"] % 2 == 1)
        score += 6 * (o["support"] == g["id"]) + min(2, firms[g["site"]]["jobs"])
        score += int((i == 0 and o["stock"] < 4) or (i == 1 and o["stock"] >= 4))
        # A new delegate can negotiate one priority slot. A player recommendation
        # changes the bid but cannot guarantee a permanent monopoly.
        if g.pop("priority", False):
            score += 8
        bids.append((score, i))
    o["hiring"] = None
    if o["contract"]:
        why = "нет места в грузовой смене" if dock_delayed else "участок не успел отгрузить"
        post(o, f"{carrier['name']} · перенос приёмки на следующую сверку: {why}.")
    elif bids and (not tracked or finance.balance(s, finance.KITCHEN) >= 4 * (o["unit"] + o.get("margin",8))):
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
        handling_limit = market_network.food_limit(s, day + BLOCK)
        if handling_limit is not None:
            quantity = min(quantity, handling_limit)
        if tracked:
            quantity = min(quantity, finance.balance(s, finance.KITCHEN) // (o["unit"] + o.get("margin",8)))
            finance.receipt(s, "escrow", n, finance.KITCHEN, finance.ESCROW,
                            quantity * (o["unit"] + o.get("margin",8)), minute, "Резерв оплаты под заказ столовой")
            account = finance.account_for(g)
            finance.receipt(s, "materials", n, account, finance.PRODUCER,
                            quantity * o["unit"], minute, "Оплачены ингредиенты и упаковка")
            g["budget"] = finance.balance(s, account)
        else:
            g["budget"] -= quantity * o["unit"]
        g["wins"] += 1
        g["losses"] = 0
        # Public kitchen order, costs paid up front. Unsold capacity has no value.
        o["contract"] = {
            "placed": n,
            "owner": idx,
            "backed": bool(o["support"]),
            "qty": quantity,
            "payment": quantity * (o["unit"] + o.get("margin",8)),
            "due": o["next"], "first_due": o["next"],
        }
        if tracked:
            o["contract"]["escrowed"] = True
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
        post(o, "В смете столовой не хватило оплаты нового заказа." if bids
             else "Нет заявок. Поставки остановлены до открытия нового участка.")
    o["summary"] = (
        f"Склад · поступило от участков {delivered}, выдано {used} из {demand}. Остаток {o['stock']}."
    )
    # Pending recommendations/equipment are inputs to the next open tender,
    # not discarded when no trucks are available at this settlement.
    o["revision"] += 1
    if not o["contract"] or bids:
        o.update(boost=0, support="")
    return {
        "period": n, "day": day, "stock_before": old_stock, "stock": o["stock"],
        "tariff_before": old_tariff, "tariff": tariff(o),
        "used": used, "short": o["short"], "reserve_cost": reserve_cost,
        "delivered": delivered, "imported": imported, "imported_from_mars": from_mars,
        "meal_recipients": meal_recipients,
        "carrier": inbound["owner"] if inbound else None, "delayed": bool(delayed),
        "dock_delayed": bool(dock_delayed),
        "extra_shift": bool(extra_shift),
    }


def record_projection(state, zone, snapshot, bonus):
    if not snapshot:
        return
    o = state.orbit
    area = state.citylife["districts"][zone["key"]]
    snapshot["kitchen_queue"] = area["firms"][3]["queue"]
    if area.get("meal_settlement"):
        snapshot["meal_cash_paid"] = area["meal_settlement"]["paid"]
        snapshot["meal_arrears"] = area["meal_settlement"]["arrears"]
        snapshot["kitchen_cash_paid"] = area["meal_settlement"]["kitchen_paid"]
        snapshot["kitchen_arrears"] = area["meal_settlement"]["kitchen_arrears"]
    snapshot["kitchen_bonus"] = bonus(state, zone, 3)
    contract = o["contract"]
    snapshot["next_qty"] = contract["qty"] if contract else 0
    snapshot["next_carrier"] = contract["owner"] if contract else None
    o["receipts"] = (o.get("receipts", []) + [snapshot])[-RECEIPTS:]


def lots(n, accusative=False):
    forms = ("партию" if accusative else "партия", "партии", "партий")
    last = n % 10
    index = 2 if 11 <= n % 100 <= 14 else 0 if last == 1 else 1 if 2 <= last <= 4 else 2
    return f"{n} {forms[index]}"


def report(o, r):
    parts = []
    tag = "inventory"
    if r["delayed"]:
        tag = "delay"
        if r.get("dock_delayed"):
            parts.append("Грузовой терминал не принял партию рационов. Приёмку перенесли на пять суток.")
        else:
            parts.append(f"{o['groups'][r['carrier']]['name']} не успела отгрузить партию. Приёмку перенесли на пять суток.")
    elif r["delivered"]:
        tag = "delivery"
        parts.append(f"{o['groups'][r['carrier']]['name']} · принято {lots(r['delivered'], True)}.")
    if r.get("extra_shift"):
        parts.append("Совет мастерских утвердил дополнительную смену.")
    if r["imported"]:
        mars = r.get("imported_from_mars", 0)
        if r["imported"] - mars:
            parts.append(f"По маршруту «{o['route']}» пришло {lots(r['imported'] - mars)}.")
        if mars:
            parts.append(f"Из Белого Сада доставлено: {lots(mars)}.")
    parts.append(f"Склад: {r['stock_before']} → {r['stock']}. Столовой выдали {lots(r['used'], True)}.")
    if r["short"]:
        parts.append(f"Не хватило партий: {r['short']}. На замещающие рационы начислено {r['reserve_cost']} ₡.")
    if r.get("meal_cash_paid") or r.get("meal_arrears"):
        parts.append(f"Семьи оплатили замену: {r['meal_cash_paid']} ₡ за сверку; непогашено {r['meal_arrears']} ₡.")
    if r["meal_recipients"]:
        parts.append(f"Продовольственный зачёт получили семьи: {r['meal_recipients']}.")
    if r["tariff"] != r["tariff_before"]:
        parts.append(f"К базовой цене: {r['tariff_before'] - 100:+}% → {r['tariff'] - 100:+}%.")
    if r["next_qty"] and not r["delayed"]:
        parts.append(f"Следующая партия · {o['groups'][r['next_carrier']]['name']}, груз {r['next_qty']}.")
    return {**r, "id": f"food:tokyo:{r['period']}", "kind": tag, "source": SOURCE, "text": " ".join(parts)}


def feed(s):
    if not local(s):
        return []
    return [report(s.orbit, r) for r in s.orbit.get("receipts", ())]


def prompt(s):
    if not local(s):
        return []
    o = s.orbit
    reports = feed(s)
    facts = [SOURCE + " · подтверждено", f"Сейчас на складе: {lots(o['stock'])}."]
    if reports:
        facts.append("На момент последней сверки: " + reports[-1]["text"])
    contract = o["contract"]
    if contract:
        status = "перенесена, ещё не принята" if contract.get("delayed") else "в пути, ещё не принята"
        facts.append(f"Партия {contract['qty']} · {status}.")
    else:
        facts.append("Поставки в пути нет.")
    facts.append("Единица поставки — партия. Это не люди в очереди и не число семей. "
                 "Цена кассы и складской итог — разные факты. "
                 "Не выдавай план за прибытие, не меняй цену, груз, помощь семьям или доступ. "
                 "Если нужны числа, цитируй сводку с исходными единицами, а не пересказывай. "
                 "Не превращай сводку в обязательную миссию.")
    return facts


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
