"""Street directory and repeatable civilian encounters. Identities depend on
campaign id and address, never on visit order or the global random stream."""

from random import Random

from src.world.npc_registry import NPCRegistry
from . import civil_role, corridor, households, continuity, lifetimes, district_incidents, local_payroll

FILE = "citylife_2387.json"
PREFIX = "Город · "
GEO = ("planet", "city", "district")
# Only everyday motives suitable for the current setting. The catalogue also
# contains supernatural creatures and conflicting versions of some archetypes.
CIVIL = {
    1,
    2,
    3,
    4,
    5,
    6,
    8,
    10,
    11,
    16,
    18,
    21,
    24,
    25,
    26,
    29,
    31,
    32,
    34,
    36,
    37,
    40,
    41,
    43,
    45,
    47,
    54,
    55,
    56,
    58,
}
FIRST = "Аки Нана Сора Хана Рэй Ая Кота Рику Эми Ян Юн Тао Фэй Чэнь Самир Нила Инес Алекс Эли Руан Рада Юна Эрик Джо Лео Мэй Нора Дана Ноа Амира Оскар Рен".split()
LAST = "Араи Икэда Мацуи Кондо Огава Суда Накамура Хосино Хаяси Фудзи Рэйес Дас Аббас Като Шах Ким Ван Гао Ли Лю Сингх Вега Коста Круз Моро Чо Пак Накаи Рой Чан Лан Сато".split()
# Greeting, first response to a missed deadline, and trust required for joint work.
TRAITS = [
    (
        "Педантичность",
        "Сначала запишем, кто за что отвечает.",
        "Срок вышел. В журнале уже стоит моя подпись.",
        2,
    ),
    (
        "Отзывчивость",
        "Вам налить чаю? До перерыва есть время.",
        "Ничего, соседи помогли. Попробуем ещё раз?",
        1,
    ),
    (
        "Осторожность",
        "От кого вы? Я здесь недавно.",
        "Зря я отдал очередь. В другой раз начнём с малого.",
        3,
    ),
    (
        "Прямота",
        "Если по делу, проходите.",
        "Пришлось заканчивать самим. Время потеряли оба.",
        1,
    ),
    (
        "Ирония",
        "У нас всё по графику. Когда-нибудь и график появится.",
        "Дело сделано. В следующий раз запишу вас в зрители.",
        2,
    ),
    (
        "Честолюбие",
        "Сегодня есть шанс сделать лучше, чем вчера.",
        "Первое место теперь у соседней смены.",
        2,
    ),
    (
        "Сдержанность",
        "Давайте без долгих речей. Я слушаю.",
        "Справились. Было непросто.",
        2,
    ),
    (
        "Любопытство",
        "Вы здесь впервые? Покажу, как всё устроено.",
        "Мы нашли свой способ. А вы что придумали?",
        1,
    ),
]
ALIASES = {
    "ORIGIN_CERES_MINER": "ORIGIN_BELT_MINER",
    "ORIGIN_GANYMEDE_SCIENTIST": "ORIGIN_OUTER_GANYMEDE",
    "FY_DISASTER_SURVIVOR": "FY_COSMIC_CATASTROPHE",
    "FY_HACKER_PRODIGY": "FY_YOUNG_HACKER",
}


def profile_ids(char):
    result = []
    for key, prefix in (
        ("origin", "ORIGIN_"),
        ("formative_years", "FY_"),
        ("specialization", "SPEC_"),
    ):
        value = char.get(key) if isinstance(char.get(key), str) else ""
        value = value if value.startswith(prefix) else prefix + value
        result.append(ALIASES.get(value, value))
    return result


def profile(char, creation):
    rows = []
    for key, tag in zip(
        ("origins", "formative_years", "specializations"), profile_ids(char)
    ):
        rows.append(next((x for x in creation[key] if x["id"] == tag), {}))
    return rows


def build(galaxy, data, archetypes):
    if not data or not archetypes:
        return {}
    catalog = {}
    available = [a for a in archetypes["archetypes"] if a["id"] in CIVIL]
    for key, z in data["zones"].items():
        geo = tuple(z[f] for f in GEO)
        cities = galaxy.map[z["planet"]]["cities"]
        districts = cities.setdefault(
            z["city"], dict(description=z["look"], districts={})
        )["districts"]
        entry = districts.setdefault(
            z["district"],
            dict(
                type="Город",
                security="Средний",
                income="Средний",
                factions=[],
                description=z["look"],
                establishments=[],
            ),
        )
        sites = []
        for i, kind in enumerate(z["sites"]):
            building = data["buildings"][kind]
            street = z["streets"][i // 2]
            rooms = []
            for j, room in enumerate(building["rooms"]):
                address = corridor.address(
                    dict(street=street, building=building["name"], name=room["name"])
                )
                rooms.append({**room, "address": address, "id": f"{key}-{i}-{j}"})
                entry["establishments"].append(
                    dict(
                        type="public",
                        name=address,
                        services=["Местные жители"],
                        citylife=True,
                    )
                )
            sites.append(
                dict(
                    name=building["name"],
                    street=street,
                    roles=building["roles"],
                    skill=building["skill"],
                    rooms=rooms,
                )
            )
        catalog[geo] = dict(
            index=z["index"],
            key=key,
            planet=z["planet"],
            look=z["look"],
            sites=sites,
            archetypes=available,
            incident_rules=data.get("incident_rules", []),
            stories=[
                s for s in data["households"] if s["region"] in ("Все", z["planet"])
            ],
        )
    # Keep legacy lunar saves playable in free mode, with arrivals at the polar colony.
    cities = galaxy.map["Луна"]["cities"]
    polar = "Южнополярная колония"
    if polar in cities:
        galaxy.map["Луна"]["cities"] = {polar: cities[polar], **cities}
    return catalog


def citizen(state, zone, i, slot):
    """Four residents per building. Materialise a registry entry only on meeting."""
    uid = f"{zone['key']}-{i}-{slot}"
    rng = Random(f"{state.id}|{uid}|v1")
    index = zone["index"] * 16 + i * 4 + slot
    # A permutation of the 32x32 name space avoids collisions and numbered clones.
    names = Random("names:" + state.id)
    serial = (index * names.randrange(1, 1024, 2) + names.randrange(1024)) % 1024
    name = FIRST[serial // 32] + " " + LAST[serial % 32]
    known = state.npc_registry.npcs
    while name in known and known[name].get("resident") != uid:
        name += " · " + zone["sites"][i]["name"]
    if name in known:
        return known[name]
    site = zone["sites"][i]
    archetype = rng.choice(zone["archetypes"])
    trait, greeting, miss, threshold = rng.choice(TRAITS)
    npc = NPCRegistry().generate_npc(
        planet=zone["planet"],
        name=name,
        faction=site["name"],
        importance="notable",
        rng=rng,
        template={
            "role": site["roles"][slot],
            "motive": archetype["motive"],
            "function": "Сосед по району",
        },
    )
    npc.update(
        resident=uid,
        archetype=archetype["name"],
        personality=trait,
        greeting=greeting,
        miss=miss,
        threshold=threshold,
        trust=0,
        disposition="нейтральный",
        given=-1,
        spoke=-1,
        completed=0,
    )
    return npc


def day_at(now):
    return (now - 480) // 1440


def expire(state, now):
    continuity.expire_case(state, day_at(now))
    task = state.citylife.get("task")
    if task and now >= task["deadline"]:
        reservation = task.get(local_payroll.ASSIGNMENT)
        if reservation:
            local_payroll.refund_assignment(state, reservation)
        npc = state.npc_registry.npcs[task["name"]]
        households.register_job(state, npc, False)
        continuity.missed(state, npc, day_at(task["deadline"]))
        npc["trust"] = max(0, npc["trust"] - 1)
        notice = f"{npc['name']} · {npc['miss']}"
        if reservation:
            notice += " Бронь оплаты возвращена подрядчику."
        state.citylife.update(task=None, notice=notice)
        state.npc_registry.record_encounter(
            npc["name"],
            state.world_sim.turn_count,
            context=notice,
            note=notice,
            disposition_change=-1,
        )


def benefits(char, rows, skill):
    # Map profile history to a relevant workplace. No biography grants a licence.
    tags = []
    for row in rows:
        if row.get("skill_mods", {}).get(skill, 0) > 0:
            tags.append(row["name"])
    rank = min(5, max(0, char.get("skills", {}).get(skill, 0)))
    return tags, rank


def assignment_quote(state, zone, i, site, tags, rank, team):
    duration = (135 if team else 90) - 5 * rank - 10 * len(tags)
    pay = (80 if team else 45) + 3 * rank + households.bonus(state, zone, i)
    rates = state.economic_scale.get("benchmarks")
    if rates:
        shift = rates["technician_shift"] if site["skill"] == "engineering" else rates["district_day_wage"]
        pay = (max(shift // 4, (shift * duration + 479) // 480)) * (2 if team else 1) + 3 * rank + households.bonus(state, zone, i)
    return duration, pay


def view(state, catalog, creation, now):
    loc = state.current_location
    zone = catalog.get(tuple(loc.get(f) for f in GEO))
    day = day_at(now)
    phase = ((now - 480) % 1440) // 480
    memory = state.citylife
    task = memory.get("task")
    rows = profile(state.character, creation)
    result = dict(
        shift=("08–16", "16–00", "00–08")[phase],
        zone=loc.get("district"),
        look="",
        rooms=[],
        people=[],
        actions=[],
        notice=memory.get("notice", ""),
        task="",
        profile=" · ".join(x["name"] for x in rows if x),
    )

    def button(label, op, mins, who=""):
        result["actions"].append(
            dict(label=PREFIX + label, minutes=mins, op=op, who=who)
        )

    if task:
        result["task"] = (
            f"{task['name']} · {task['job']} · {task['dest']} · {task['pay']} ₡ · осталось {task['deadline'] - now} мин"
        )
    result["referrals"] = []
    for ref in memory.get("referrals", {}).values():
        if zone and zone["key"] == ref["zone"]:
            site = zone["sites"][ref["site"]]
            room = site["rooms"][(ref["slot"] + phase + day) % 2]
            when = (
                room["address"]
                if phase != 2 or ref["slot"] == (day + ref["site"]) % 4
                else "Следующая встреча после 08:00"
            )
            result["referrals"].append(
                f"{ref['from']} рекомендует тебя · {ref['name']} · {when}"
            )
    if not zone:
        result["life"] = continuity.scene(state, None, None, [], rows, now, day, PREFIX)
        return result
    result["look"] = zone["look"]
    here = None
    for i, site in enumerate(zone["sites"]):
        tags, rank = benefits(state.character, rows, site["skill"])
        for j, r in enumerate(site["rooms"]):
            current = loc.get("place") == r["address"]
            title = creation["skill_names"].get(site["skill"], site["skill"])
            result["rooms"].append(
                dict(
                    address=r["address"],
                    current=current,
                    skill=title,
                    match=tags,
                    rank=rank,
                    label=PREFIX + "Зайти · " + r["address"],
                    minutes=8,
                )
            )
            if current:
                result["look"] += " " + r["look"]
                here = i, j, site, r, tags, rank
    if not here:
        result["life"] = continuity.scene(state, zone, None, [], rows, now, day, PREFIX)
        households.household_view(state, zone, now, day, result, button, citizen)
        area = households.district(state, zone)
        if area:
            result["incident"] = district_incidents.view(state, zone, area, None, [], now, households.bonus)
        return result
    i, j, site, r, tags, rank = here
    if (
        task
        and not civil_role.supervised_child(state)
        and task["dest"] == full_address(loc, r)
        and now + task["duration"] <= task["deadline"]
    ):
        button(
            task["job"] + f" · {task['pay']} ₡",
            "finish",
            task["duration"],
            task["name"],
        )
    # Two people in each room during the day. Each worker moves at shift change.
    # At night only one rotating duty worker remains in each building.
    present = []
    employer = local_payroll.employer(state, zone["key"], i)
    blocked_quote = False
    for slot in range(4):
        if phase == 2 and slot != (day + i) % 4:
            continue
        if (slot + phase + day) % 2 != j:
            continue
        npc = citizen(state, zone, i, slot)
        present.append(npc)
        name = npc["name"]
        line = f"{name} · {npc['role']} · {npc['appearance'][0]}"
        known = npc["met_count"] > 0
        if known:
            home = households.accounts(
                state, zone, households.household_number(i, slot)
            )
            line += " · " + lifetimes.profile(state, npc, day)
            line += " · " + households.LEVELS[home["ranks"][i // 2]]
            line += f" · {npc['personality']}, речь — {npc['speech_style']}. Доверие {npc['trust']}/5."
            line += " " + continuity.relation(npc) + "."
            if npc.get("past"):
                line += " " + npc["past"] + "."
            if npc["notes"]:
                line += " " + npc["notes"][-1]
        result["people"].append(line)
        if npc["spoke"] != day:
            button(
                ("Поговорить · " if known else "Познакомиться · ") + name,
                "talk",
                10,
                name,
            )
        elif (
            not civil_role.supervised_child(state)
            and not npc.get("grudge")
            and not task
            and npc["given"] != day
            and memory.get("paid") != day
        ):
            target = site["rooms"][1 - j]
            _, pay = assignment_quote(state, zone, i, site, tags, rank, False)
            if local_payroll.can_pay(state, employer, pay):
                button(f"Взять подработку · {name} · {target['job']}", "take", 5, name)
            else:
                blocked_quote = True
            if npc["trust"] >= npc["threshold"] and (rank >= 2 or tags):
                _, pay = assignment_quote(state, zone, i, site, tags, rank, True)
                if local_payroll.can_pay(state, employer, pay):
                    button(f"Вместе со сменой · {name} · {target['job']}", "team", 10, name)
    if blocked_quote:
        result["look"] += " Подрядчик пока не финансирует новый разовый наряд."
    result["life"] = continuity.scene(
        state, zone, here, present, rows, now, day, PREFIX
    )
    households.household_view(state, zone, now, day, result, button, citizen)
    area = households.district(state, zone)
    if area:
        result["incident"] = district_incidents.view(state, zone, area, here, present, now, households.bonus)
    return result


def full_address(loc, room):
    return " › ".join([loc[f] for f in GEO] + [room["address"]])


def act(state, catalog, creation, now, text, add_xp):
    current = view(state, catalog, creation, now)
    loc = state.current_location
    for entry in current["rooms"]:
        if not entry["current"] and entry["label"] == text:
            loc["place"] = entry["address"]
            return view(state, catalog, creation, now)["look"], entry["minutes"]
    for option in current["life"]["actions"]:
        if option["label"] == text:
            zone = catalog.get(tuple(loc.get(f) for f in GEO))
            return continuity.act(
                state,
                zone,
                day_at(now),
                profile(state.character, creation),
                option,
                add_xp,
                minute=now,
            )
    a = next((b for b in current["actions"] if b["label"] == text), None)
    if not a or (civil_role.supervised_child(state) and a["op"] in ("take", "team", "finish")):
        return None
    zone = catalog[tuple(loc[f] for f in GEO)]
    if a["op"] in ("support", "visit", "leave", "help", "fund", "introduce", "skip"):
        return households.act(state, zone, now, a, citizen)
    i, j, site = next(
        (i, j, site)
        for i, site in enumerate(zone["sites"])
        for j, r in enumerate(site["rooms"])
        if r["address"] == loc["place"]
    )
    memory = state.citylife
    day = day_at(now)
    name = a["who"]
    reg = state.npc_registry
    if a["op"] == "finish":
        npc = reg.npcs[name]
        task = memory["task"]
        pay = task["pay"]
        reservation = task.get(local_payroll.ASSIGNMENT)
        if reservation:
            memory[local_payroll.COMPLETED] = reservation
        else:
            state.character["credits"] += pay
        if (
            state.corridor
            and state.corridor.get("season")
            and state.corridor["day"] <= 90
        ):
            state.corridor["season"]["income"] += pay
        npc["trust"] = min(5, npc["trust"] + 1)
        npc["completed"] += 1
        households.register_job(state, npc, True, legacy_fee=not reservation)
        msg = f"{name} · «{task['job']}» — принято. +{pay} ₡. Совместных дел — {npc['completed']}."
        memory.update(task=None, paid=day)
        # Personal introductions cross the street. Do not register a stranger as met.
        if npc["completed"] == 1:
            other = (i + 2) % 4
            slot = (int(npc["resident"].split("-")[-1]) + 1) % 4
            contact = citizen(state, zone, other, slot)
            if contact["name"] not in reg.npcs:
                memory.setdefault("referrals", {})[contact["resident"]] = {
                    "from": name,
                    "name": contact["name"],
                    "zone": zone["key"],
                    "site": other,
                    "slot": slot,
                }
                msg += f" «Скажи, что от меня. Тебя ждёт {contact['name']}»."

        change = 1
    else:
        npc = next(
            n
            for n in (citizen(state, zone, i, s) for s in range(4))
            if n["name"] == name
        )
        reg.register(npc)
        change = 0
        if a["op"] == "talk":
            npc["spoke"] = day
            ref = memory.get("referrals", {}).pop(npc["resident"], None)
            npc["trust"] = min(5, npc["trust"] + (2 if ref else 1))
            if ref:
                change = 1
                msg = f"{name} · «Мне уже передали, кто вас направил. Проходите». Рекомендация от {ref['from']}."
            elif not npc["met_count"]:
                msg = f"{name} · «{npc['greeting']}» {npc['personality']}. {npc['speech_info']['style']}"
            else:
                msg = f"{name} · {zone['look']} Личная цель — {npc['motive'].lower()}."
            npc["workplace"] = " › ".join(
                [loc[f] for f in GEO] + [site["street"], site["name"]]
            )
        else:
            target = site["rooms"][1 - j]
            tags, rank = benefits(
                state.character, profile(state.character, creation), site["skill"]
            )
            team = a["op"] == "team"
            duration, pay = assignment_quote(state, zone, i, site, tags, rank, team)
            deadline = (day + 2) * 1440 + 480
            employer = local_payroll.employer(state, zone["key"], i)
            if employer:
                reservation = local_payroll.reserve_assignment(state, employer, pay, now, deadline)
                if not reservation:
                    return None
            memory["task"] = dict(
                name=name,
                dest=full_address(loc, target),
                deadline=deadline,
                job=target["job"],
                duration=duration,
                pay=pay,
            )
            npc["given"] = day
            msg = f"{name} · {target['job']}. В соседней комнате «{target['name']}». Работа займёт {duration} мин, оплата {pay} ₡."
            if employer:
                memory["task"][local_payroll.ASSIGNMENT] = reservation
                msg += " Оплата зарезервирована подрядчиком."
    memory["notice"] = msg
    reg.record_encounter(
        name,
        state.world_sim.turn_count,
        context=msg,
        note=msg,
        disposition_change=change,
    )
    return msg, a["minutes"]
