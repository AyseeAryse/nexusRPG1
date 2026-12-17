"""Local five-day settlements for the free game and district campaigns.

All financials live in the save. Public bulletins and invited visits are
separate projections. No unrevealed family data goes into the GM context.
"""

from random import Random
from . import district_incidents, household_charges, lifetimes, lunar_filters, market_network, ration_finance, regional_work, solar_exchange, supply

DAY = 1440
BLOCK = 5
OPEN = 18 * 60
CLOSE = 22 * 60
BODIES = ("Собрание жильцов", "Совет мастерских", "Служба перевозок")
MEASURES = ("субсидия на жильё", "дополнительная смена", "общий проездной")
BONDS = ("Родня", "Друзья детства", "Пара", "Соседи по квартире", "Близкие друзья")
LEVELS = ("стажёр", "штатный сотрудник", "наставник")


def install(state, catalog, day):
    """An old save begins accounting today, without retrospective charges."""
    if "districts" in state.citylife or not catalog:
        return
    districts = {}
    for zone in catalog.values():
        rng = Random(f"households:{state.id}:{zone['key']}")
        firms = [
            dict(queue=rng.randrange(2, 6), jobs=0, lost=0, wage=100, closed=0)
            for _ in range(4)
        ]
        homes = []
        for n in range(8):
            homes.append(
                dict(
                    cash=rng.randrange(95, 300),
                    bond=rng.randrange(4),
                    ties=rng.randrange(2, 5),
                    rent=rng.randrange(180, 321, 20),
                    done=0,
                    missed=0,
                    plan=(n + zone["index"]) % len(zone["stories"]),
                    aid="",
                    previous=None,
                    outlook="Общий бюджет открыт.",
                    ranks=[1, 1],
                    earnings=0,
                    expenses=0,
                )
            )
        districts[zone["key"]] = dict(
            firms=firms,
            homes=homes,
            seed=rng.randrange(100000),
            backed=None,
            measure=None,
            bulletin=[],
            influence=[0, 0, 0],
        )
    state.citylife.update(districts=districts, epoch=day, blocks=0)
    regional_work.install(state, catalog)


def district(state, zone):
    return state.citylife.get("districts", {}).get(zone["key"])


def household_number(site, slot):
    # Each of the two streets supplies one member of every household.
    return site % 2 * 4 + slot


def family_address(zone, n, home=None):
    if home and home.get("moved"):
        street = zone["sites"][2 * (1 - n // 4)]["street"]
        return f"{street} › Кооперативный двор › Квартира {n + 1}"
    street = zone["sites"][2 * (n // 4)]["street"]
    return f"{street} › Жилой двор {n // 4 + 1} › Квартира {n % 4 + 1}"


def accounts(state, zone, n):
    return district(state, zone)["homes"][n]


def register_job(state, npc, completed, *, legacy_fee=True):
    if "resident" not in npc or "districts" not in state.citylife:
        return
    key, site, slot = npc["resident"].rsplit("-", 2)
    area = state.citylife["districts"][key]
    firm = area["firms"][int(site)]
    firm["jobs" if completed else "lost"] += 1
    if completed and legacy_fee:
        h = area["homes"][household_number(int(site), int(slot))]
        h["cash"] += 35


def bonus(state, zone, i):
    # A backlog raises the price of help. Accepted jobs retain their quoted wage.
    area = district(state, zone)
    if not area:
        return 0
    local = min(30, max(0, area["firms"][i]["queue"] - 5) * 5)
    region = state.citylife.get("regions", {}).get(zone["planet"], {})
    return (
        local
        + supply.extra(state, zone, i)
        + (15 if region.get("target") == zone["key"] and not regional_work.enabled(state, zone["planet"]) else 0)
    )


def council(area, block):
    firms, homes = area["firms"], area["homes"]
    rng = Random(area["seed"] * 1000003 + block)
    # Freeze the public decision before using it to fund work this morning.
    # Supply and district payroll use the same vote, not two random draws.
    pressure = [
        sum(h["cash"] < 150 for h in homes),
        sum(max(0, f["queue"] - 4) for f in firms) // 2,
        sum(h["ties"] <= 2 for h in homes),
    ]
    votes = [min(4, p) + rng.randrange(3) for p in pressure]
    if area["backed"] is not None:
        votes[area["backed"]] += 4
    return max(range(3), key=lambda i: votes[i]), rng


def settle(area, zone, block, decision=None, finance_state=None, stamp=None):
    firms, homes = area["firms"], area["homes"]
    winner, rng = decision if decision is not None else council(area, block)
    area["measure"] = winner
    area["influence"][winner] += 1
    area["backed"] = None
    extra_work = []
    for i, f in enumerate(firms):
        demand = rng.randrange(11)
        load = f["queue"] + demand + 2 * f["lost"]
        base = min(load, 5 + (winner == 1) * 2)
        contracted = min(load - base, regional_work.extra(finance_state, zone, i, block))
        extra_work.append(contracted)
        filled = base + contracted
        f.update(
            queue=min(14, max(0, load - filled - 2 * f["jobs"])),
            closed=filled,
            wage=(finance_state.economic_scale.get("benchmarks", {}).get("district_day_wage",61)
                  if finance_state else 61) + base * 8 + min(12, 3 * f["jobs"]),
            jobs=0,
            lost=0,
        )
    work_pay = regional_work.close(finance_state, zone, area, block, stamp, extra_work)
    tracked_food = finance_state and zone["key"] == "ind" and ration_finance.active(finance_state)
    commerce = market_network.active(finance_state, stamp) if finance_state and stamp is not None else None
    polar_users = finance_state.citylife.get(lunar_filters.KEY, {}).get("users", ()) if commerce else ()
    tracked_filters = any(u["zone"] == zone["key"] for u in polar_users)
    meal_paid = meal_arrears = kitchen_paid = kitchen_arrears = filter_paid = filter_arrears = 0
    maintenance_paid = maintenance_arrears = 0
    for n, h in enumerate(homes):
        a = n // 4
        employers = (firms[a], firms[a + 2])
        # One member takes extra work when money is short, at a social cost.
        extra = h["cash"] < 125 and h["ties"] > 1
        savings = h["cash"] < 0
        income = (
            sum(
                5
                * (f["wage"] + (h["ranks"][i] - 1) * 12 + h.get("study", [0, 0])[i] * 4)
                for i, f in enumerate(employers)
            )
            + 100 * extra
        )
        replacement_due = h.pop("meal_reserve", 0)
        filter_due = h.pop("filter_emergency", 0)
        meal_credit = h.pop("meal_credit", 0)
        filter_credit = h.pop("filter_credit", 0)
        food_due = h.pop("food_charge", 0)
        upkeep_due = h.pop("filter_charge", 0)
        expenses = (
            690
            + h["rent"]
            + replacement_due
            - meal_credit
            + filter_due
            - filter_credit
            + rng.randrange(6) * 20
            - 90 * (winner == 0)
            - 55 * (winner == 2)
            - 110 * savings
            - (30 if h.get("discount", 0) > 0 else 0)
            + max(0, h["cash"] - 350)
            // 3  # Repairs and improvements paid out of surplus.
            - max(0, -h["cash"] - 200) // 3  # Local arrears relief.
        )
        if h.get("discount", 0) > 0:
            h["discount"] -= 1
        expenses = max(0, expenses)
        if tracked_food or tracked_filters:
            food_due = min(max(0, food_due - meal_credit), expenses)
            filter_net = min(max(0, filter_due - filter_credit), expenses) if tracked_filters else 0
            base_expenses = max(0, expenses - replacement_due - food_due - filter_net - upkeep_due)
            headroom = h["cash"] + income - base_expenses
            if tracked_food:
                paid, arrears = ration_finance.replacement(finance_state, h, f"{block}:{n}",
                                                           stamp * DAY + 480, replacement_due, headroom)
                headroom -= paid
                h["meal_arrears"] = arrears
                meal_paid += paid
                meal_arrears += arrears
                if commerce:
                    paid, arrears = household_charges.collect(finance_state, zone["key"], n, h,
                                                              "food", food_due, headroom, block, stamp)
                    headroom -= paid
                    kitchen_paid += paid
                    kitchen_arrears += arrears
            if tracked_filters:
                paid, arrears = household_charges.collect(finance_state, zone["key"], n, h,
                                                          "filters", filter_net, headroom, block, stamp)
                headroom -= paid
                filter_paid += paid
                filter_arrears += arrears
                if upkeep_due or h.get("service_debts", {}).get("maintenance"):
                    paid, arrears = household_charges.collect(finance_state, zone["key"], n, h,
                                                              "maintenance", upkeep_due, headroom, block, stamp)
                    headroom -= paid
                    maintenance_paid += paid
                    maintenance_arrears += arrears
            h["cash"] = headroom
        else:
            h["cash"] += income - expenses
        h["earnings"], h["expenses"] = income + work_pay.get(n, 0), expenses
        if extra:
            h["outlook"] = "Взяли подмену на выходных. На общий ужин снова не успели."
        elif savings:
            h["outlook"] = "Перешли на общие закупки, чтобы уменьшить долг."
        elif h["cash"] >= 400:
            h["outlook"] = "Отложили деньги на общий план."
        else:
            h["outlook"] = "Успели поужинать вместе."
        disagreement = rng.randrange(6) == 0
        strain = extra or any(f["queue"] >= 8 for f in employers) or disagreement
        if h["ties"] <= 1 and block % 3 == 2:
            strain = False
            h["outlook"] = (
                "Оставили вечер свободным. Впервые за неделю поговорили за ужином."
            )

        recovery = winner == 2 or h["ties"] <= 1 or income >= expenses
        h["ties"] = max(
            0,
            min(
                5,
                h["ties"] + int(recovery and not strain) - int(strain and winner != 2),
            ),
        )
        if block % 3 == 0:
            # Every 15 days a household finishes a plan even if never visited.
            helped = bool(h["aid"])
            ok = helped or (h["cash"] >= 275 and h["ties"] >= 2)
            outcome = h["aid"] or ("solved" if ok else "delayed")
            h["previous"] = [h["plan"], outcome, block]
            if helped:
                h["last_help"] = h["previous"]
                h["unread"] = True
                if outcome == "funded":
                    h["discount"] = 3
            h["done" if ok else "missed"] += 1
            if ok:
                if not helped:
                    h["cash"] -= 235
                    h["expenses"] += 235
                h["ties"] = min(5, h["ties"] + 1)
            else:
                h["ties"] = max(0, h["ties"] - int(h["ties"] > 1))
            h["aid"] = ""
            h["plan"] = (h["plan"] + 1) % len(zone["stories"])
            # Rotate eligibility for mentoring and retraining between housemates.
            member = (n + block // 3) % 2
            job = employers[member]
            if outcome == "helped":
                h["ranks"][member] = 2
            elif h["ranks"][member] == 0:
                h["ranks"][member] = 1  # Retraining lasts one rotation.
            elif h["ranks"][member] == 2:
                # Mentoring is a temporary assignment, not a permanent promotion.
                h["ranks"][member] = 1
            elif ok and job["closed"] >= 4:
                h["ranks"][member] = min(2, h["ranks"][member] + 1)
            elif not ok and job["closed"] <= 3:
                h["ranks"][member] = max(0, h["ranks"][member] - 1)
    lifetimes.settle(area, block)
    busy = max(range(4), key=lambda i: firms[i]["queue"])
    q = firms[busy]["queue"]
    text = f"День {block * BLOCK} · {BODIES[winner]} — {MEASURES[winner]}. "
    text += (
        f"{zone['sites'][busy]['name']} · очередь {q}." if q else "Очереди разобраны."
    )
    area["bulletin"] = (area["bulletin"] + [text])[-4:]

    if tracked_food:
        area["meal_settlement"] = {"paid": meal_paid, "arrears": meal_arrears,
                                   "kitchen_paid": kitchen_paid, "kitchen_arrears": kitchen_arrears}
    if tracked_filters:
        area["filter_settlement"] = {"paid": filter_paid, "arrears": filter_arrears,
                                     "maintenance_paid": maintenance_paid, "maintenance_arrears": maintenance_arrears}


def regional_orders(state, catalog, block):
    """Pool five-day district votes into a public priority for each region."""
    day = state.citylife["epoch"] + block * BLOCK
    groups = {}
    for geo, zone in catalog.items():
        area = district(state, zone)
        backlog = sum(f["queue"] for f in area["firms"])
        groups.setdefault(zone["planet"], []).append(
            (backlog, geo[2], zone["key"], area["measure"])
        )
    regions = state.citylife.setdefault("regions", {})
    for planet, areas in groups.items():
        worst, title, key, _ = max(areas)
        votes = [sum(a[3] == k for a in areas) for k in range(3)]
        winner = max(range(3), key=lambda k: (votes[k], (k + block) % 3))
        # One funded district. A board award binds the next period only.
        emergency = worst >= 32
        funded = emergency or (winner == 1 and worst >= 12)
        note = f"Сводка · {planet} · {BODIES[winner]} ({votes[winner]} из {len(areas)} районов). "
        managed = regional_work.enabled(state, planet)
        reporting = {}
        if managed:
            slots = regional_work.award(state, planet, key, state.citylife["districts"][key], block, day) if funded else 0
            result = regional_work.summary(state, planet, block)
            if result["used"] or result["released"]:
                note += (f"Закрыто дополнительных смен: {result['used']}, оплата {result['paid']} ₡; "
                         f"не использовано смен: {result['released']}. ")
            if result.get("contractor_shifts"):
                note += "Одну из этих смен закрыл зарегистрированный подрядчик. "
            if slots:
                note += f"{title}: резерв под дополнительные смены на пять суток: {slots}."
            elif funded:
                note += f"{title}: очередь остаётся, средств на дополнительную смену нет."
            else:
                note += "На следующие пять суток дополнительных заказов нет."
            funded = bool(slots)
            reporting = dict(ordered_shifts=slots, **result)
        elif funded:
            note += (
                "Срочная разгрузка" if emergency else "Заказ мастерских"
            ) + f" · {title}. К сменам и новым поручениям +15 ₡ на пять суток."
        else:
            note += "До следующего расчёта доплат за очередь нет."
        public = {
            "id": f"regional:{planet}:{block}", "block": block, "source": f"Региональный бюллетень · {planet}",
            "text": note, "district": title if funded else None, "bonus": 15 if funded and not managed else 0,
            **reporting,
            "votes": votes[winner], "total_votes": len(areas),
        }
        history = regions.get(planet, {}).get("reports", [])
        regions[planet] = dict(target=key if funded else None, news=note,
                               reports=(history + [public])[-3:])


def regional_feed(state):
    # Public by planet, including districts with no interactive citylife rooms.
    return state.citylife.get("regions", {}).get(
        state.current_location.get("planet"), {}
    ).get("reports", [])


def advance(state, catalog, now, day, expire, shipment_content=None):
    mem = state.citylife
    if "districts" not in mem:
        return
    target = (day - mem["epoch"]) // BLOCK
    for block in range(mem["blocks"] + 1, target + 1):
        stamp = mem["epoch"] + block * BLOCK
        pending_reports = []
        # Capture yesterday's actual public surcharge before supply, votes or
        # queues change; after settlement get the price from the same function.
        for zone in catalog.values():
            area = district(state, zone)
            old = area.get("pressure_incident")
            if old:
                i = old["site"]
                pending_reports.append((zone, area, old, area["firms"][i]["queue"], bonus(state, zone, i)))
        expire(state, stamp * DAY + 480)
        supply.deadline(state, stamp)
        industry = mem["districts"].get("ind")
        industry_vote = council(industry, block) if industry is not None and state.orbit else None
        filter_ledger = mem.get(lunar_filters.KEY)
        solar_exchange.open_day(state, stamp)
        market_network.begin(state, stamp, filter_ledger["stock"] if filter_ledger else None)
        food_report = supply.settle(state, stamp, extra_shift=bool(industry_vote and industry_vote[0] == 1))
        market_network.close(state, stamp)
        filter_hub = filter_ledger["hub"] if filter_ledger else None
        filter_vote = council(mem["districts"][filter_hub], block) if filter_hub else None
        lunar_filters.settle(state, stamp, block, shipment_content, extra_shift=bool(filter_vote and filter_vote[0] == 1))
        lifetimes.drift(state, stamp)
        for zone in catalog.values():
            area = district(state, zone)
            decision = industry_vote if zone["key"] == "ind" else filter_vote if zone["key"] == filter_hub else None
            settle(area, zone, block, decision, finance_state=state, stamp=stamp)
            filter_site = lunar_filters.preparation_site(state, zone)
            if filter_site is None:
                district_incidents.seed(area, zone, block, (stamp + BLOCK) * DAY + 480,
                                        supply.preparation_site(state, zone))
            else:
                district_incidents.seed(area, zone, block, (stamp + BLOCK) * DAY + 480,
                                        filter_site, subject="filters")
        if filter_ledger and filter_ledger["reports"] and filter_ledger["reports"][-1]["block"] == block:
            bills = [mem["districts"][u["zone"]].get("filter_settlement") for u in filter_ledger["users"]]
            if all(bills):
                filter_ledger["reports"][-1].update(
                    household_paid=sum(x["paid"] for x in bills),
                    household_arrears=sum(x["arrears"] for x in bills),
                    maintenance_paid=sum(x["maintenance_paid"] for x in bills),
                    maintenance_arrears=sum(x["maintenance_arrears"] for x in bills))
        regional_orders(state, catalog, block)
        mem["blocks"] = block
        if food_report:
            kitchen = next(zone for zone in catalog.values() if zone["key"] == "ind")
            supply.record_projection(state, kitchen, food_report, bonus)
        for zone, area, old, before, old_bonus in pending_reports:
            receipt = district_incidents.after_settlement(
                state, zone, area, old, before, old_bonus, block, bonus,
            )
            if receipt:
                # Record only an incident the player encountered; the world's
                # public board remains correct for all other districts.
                from . import continuity
                if old.get("subject") == "filters" and old.get("audit"):
                    from . import charter_budget
                    sums = charter_budget.public_sponsors(state)
                    if sums is not None:
                        receipt += (f" Ответ на запрос: получено {sums['paid']} из {sums['assessed']} ₡ "
                                    f"целевых взносов; просрочка {sums['arrears']} ₡.")
                if old.get("subject") == "filters" and old.get("choice") and filter_ledger and filter_ledger["reports"]:
                    latest = filter_ledger["reports"][-1]
                    if latest["block"] == block:
                        receipt += f" Сверка фильтров: восстановлено {latest['repaired']}; отложено замен {len(latest['unserved'])}."
                continuity.record(state, stamp, receipt, "district_result")
    guest = mem.get("guest")
    if guest and (
        now >= guest["until"] or state.current_location.get("place") != guest["address"]
    ):
        if state.current_location.get("place") == guest["address"]:
            state.current_location["place"] = ""
        mem.pop("guest", None)


def invited(state, zone):
    for npc in state.npc_registry.npcs.values():
        if not npc.get("resident") or npc["trust"] < 2 or npc.get("grudge"):
            continue
        key, i, s = npc["resident"].rsplit("-", 2)
        if key == zone["key"]:
            yield npc, household_number(int(i), int(s))


def visit_index(state, zone, now):
    g = state.citylife.get("guest")
    if (
        g
        and g["zone"] == zone["key"]
        and now < g["until"]
        and state.current_location.get("place") == g["address"]
    ):
        return g["n"]
    return None


def present_at_home(now):
    return OPEN <= now % DAY < CLOSE


def household_view(state, zone, now, day, result, button, citizen):
    area = district(state, zone)
    if not area:
        return
    mem = state.citylife
    block = mem["blocks"]
    left = (block + 1) * BLOCK + mem["epoch"] - day
    board = result["community"] = dict(
        bulletin=area["bulletin"],
        next=left,
        partners=[],
        homes=[],
        visit=[],
        firms=[],
        support=BODIES[area["backed"]] if area["backed"] is not None else "",
    )
    if visit_index(state, zone, now) is None:
        minutes = (left + day) * DAY + 480 - now
        button(f"Пропустить до расчёта №{block + 1} · без работы", "skip", minutes)
    for i, f in enumerate(area["firms"]):
        title = zone["sites"][i]["name"]
        board["firms"].append(
            f"{title} · очередь {f['queue']} · надбавка {bonus(state, zone, i)} ₡"
        )
    invites = list(invited(state, zone))
    for i, body in enumerate(BODIES):
        board["partners"].append(
            f"{body} · {MEASURES[i]} · решений {area['influence'][i]}"
        )
        if invites and area["backed"] is None and mem.get("petition") != block:
            button(f"Поддержать · {body} · период {block + 1}", "support", 30, i)
    # A visitor may stay until the end of the evening, never indefinitely.
    current = visit_index(state, zone, now)
    for npc, n in invites:
        addr = family_address(zone, n, area["homes"][n])
        pending = " · есть новости" if area["homes"][n].get("unread") else ""
        board["homes"].append(f"{npc['name']} · {addr}" + pending)
        if current != n:
            delay = (
                0
                if present_at_home(now) and now % DAY + 15 < CLOSE
                else (OPEN - now % DAY) % DAY
            )
            button(
                f"В гости · {npc['name']}" + (" · дождаться 18:00" if delay else ""),
                "visit",
                delay + 15,
                npc["name"],
            )
    if current is None:
        return
    h = area["homes"][current]
    story = zone["stories"][h["plan"]]
    guests = []
    for member in (0, 1):
        npc = citizen(state, zone, current // 4 + 2 * member, current % 4)
        guests.append(npc["name"])
        if not npc["met_count"] and now % DAY + 10 <= CLOSE:
            button(f"Представиться за ужином · {npc['name']}", "introduce", 10, member)
        result["people"].append(
            f"{npc['name']} · {npc['role']} · {LEVELS[h['ranks'][member]]} · {lifetimes.profile(state, npc, day)}"
        )
    result["look"] = family_address(zone, current, h) + " · " + BONDS[h["bond"]]
    board["visit"] = [
        h["outlook"],
        f"За пять дней · доход {h['earnings']} ₡ · расходы {h['expenses']} ₡"
        if block
        else "Первый расчёт впереди.",
        f"Общий остаток {h['cash']} ₡ · лад в доме {h['ties']}/5 · завершено {h['done']} · отложено {h['missed']}",
    ]
    for item in (
        h.get("last_help") if h.get("last_help") != h["previous"] else None,
        h["previous"],
    ):
        if not item:
            continue
        past, ending, when = item
        old = zone["stories"][past]
        board["visit"].append(f"День {when * BLOCK} · {old['title']}. {old[ending]}")
    board["visit"] += [
        f"{story['title']} · решение через {left + (2 - block % 3) * BLOCK} сут.",
        story["scene"],
    ]
    if h.get("discount", 0):
        board["visit"].append(
            f"Дом получил скидку 30 ₡. Осталось расчётов — {h['discount']}."
        )
    if h["aid"]:
        board["visit"].append(
            "Помощь уже принята. Итог узнаешь при следующей встрече после решения."
        )
    else:
        board["visit"].append(
            "Помощь делом откроет место наставника. Денежный взнос даст дому скидку 30 ₡ на три расчёта. Без тебя жильцы решат вопрос сами."
        )
        skill = story["skill"]
        duration = 100 - 10 * min(
            5, max(0, state.character.get("skills", {}).get(skill, 0))
        )
        if now % DAY + duration <= CLOSE:
            button(story["work"] + " · " + guests[0], "help", duration, current)
        if state.character["credits"] >= 120 and now % DAY + 10 <= CLOSE:
            button(story["fund"] + " · −120 ₡ · " + guests[0], "fund", 10, current)
    button("Выйти из дома", "leave", 5, current)


def act(state, zone, now, action, citizen):
    op, who, minutes = action["op"], action["who"], action["minutes"]
    mem = state.citylife
    area = district(state, zone)
    if op == "skip":
        return "Прошло время. На районной доске опубликованы итоги.", minutes
    if op == "support":
        area["backed"] = who
        mem["petition"] = mem["blocks"]
        msg = f"Подпись принята. Инициатива «{MEASURES[who]}» получит дополнительные голоса. Итог появится на районной доске."
    elif op == "visit":
        n = next(n for npc, n in invited(state, zone) if npc["name"] == who)
        address = family_address(zone, n, area["homes"][n])
        state.current_location["place"] = address
        mem["guest"] = dict(
            address=address,
            zone=zone["key"],
            n=n,
            until=(now + minutes) // DAY * DAY + CLOSE,
            host=who,
        )
        area["homes"][n]["unread"] = False
        state.npc_registry.npcs[who]["bonded"] = (now + minutes - 480) // DAY
        msg = f"{who} встречает тебя у двери. {address}. В гостях можно остаться до 22:00."
    elif op == "introduce":
        n = mem["guest"]["n"]
        site = n // 4 + 2 * who
        npc = citizen(state, zone, site, n % 4)
        npc["trust"] = 1
        npc["workplace"] = " › ".join(
            [state.current_location[f] for f in ("planet", "city", "district")]
            + [zone["sites"][site]["street"], zone["sites"][site]["name"]]
        )
        state.npc_registry.register(npc)
        msg = f"{npc['name']} · «{npc['greeting']}» Место работы — {npc['workplace']}."
        state.npc_registry.record_encounter(
            npc["name"], state.world_sim.turn_count, context=msg, note=msg
        )
        mem.get("referrals", {}).pop(npc["resident"], None)
    elif op == "leave":
        state.current_location["place"] = ""
        mem.pop("guest", None)
        msg = "Хозяева проводят тебя до выхода во двор."
    else:
        h = area["homes"][who]
        if op == "fund":
            state.character["credits"] -= 120
            if (
                state.corridor
                and state.corridor.get("season")
                and state.corridor["day"] <= 90
            ):
                state.corridor["season"]["cost"] += 120
        h["aid"] = "funded" if op == "fund" else "helped"
        host = mem["guest"]["host"]
        msg = f"{host} · «{zone['stories'][h['plan']]['title']}». Спасибо за помощь. Мы расскажем, чем всё кончилось."
        state.npc_registry.record_encounter(
            host,
            state.world_sim.turn_count,
            context=msg,
            note=msg,
            disposition_change=1,
        )
    mem["notice"] = msg
    return msg, minutes
