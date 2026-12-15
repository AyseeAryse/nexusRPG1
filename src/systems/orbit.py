"""Player-facing district decisions, filtered memories and intent proposals."""

import json
import re

from . import citylife, continuity, corridor, district_factions, engineer_job, supply

PREFIX = "Орбита · "


def config(e):
    return supply.data(e.kb, "citylife_2387")["orbit"]


def histories(e):
    rows = citylife.profile(e.state.character, e.get_creation_data())
    options = config(e)["histories"]
    return sorted(
        options,
        key=lambda x: -sum(r.get("skill_mods", {}).get(x["skill"], 0) for r in rows),
    )


def zone(e):
    return e.streets[tuple(corridor.BASE[k] for k in citylife.GEO)]


def voice(e):
    origin, _, spec = citylife.profile_ids(e.state.character)
    patterns = supply.data(e.kb, "DIALOGUE_INTEGRATED_WITH_LIFEPATH")[
        "lifepath_integration"
    ]["integration_matrix"]["CHARACTER_LIFEPATH"]["speech_patterns_by_origin"]
    tones = supply.data(e.kb, "THEME_TONE_V2_ADDITIONS")
    profile = tones["new_specializations_tone_profiles"].get(spec) or tones[
        "new_origins_tone_profiles"
    ].get(origin, {})
    role = (e.state.corridor or {}).get("role")
    accents = {
        "home": "Семейная драма. Замечай привычки близких.",
        "city": "Муниципальная драма. Покажи, кому придётся ждать.",
        "tech": "Производственный детектив. Сопоставляй отметки смен.",
    }
    lines = [accents.get(role, "Спокойное наблюдение за жизнью города.")]
    if origin in patterns:
        lines.append("Речь окружения · " + patterns[origin]["style"].lower() + ".")
    if profile.get("narrative_voice"):
        lines.append(profile["narrative_voice"])
    if e.state.character.get("specialization_name"):
        lines.append(
            "Профессиональный взгляд · " + e.state.character["specialization_name"]
        )
    return " ".join(lines)


def view(e):
    s = e.state
    o = s.orbit
    if (
        not o
        or s.phase != "playing"
        or e.critical_shipment_active()
        or e.combat_engine.in_combat
    ):
        return None
    now = e._campaign_minute()
    remaining = o["next"] * 1440 + 480 - now
    bio = o.get("bio")
    campaign_day = citylife.day_at(now) - o["start"] + 1
    result = {
        "bio": [],
        "actions": [],
        "groups": [],
        "news": [],
        "history": [
            f"Период {v['period'] + 1} · {v['text']}" for v in o["memory"].values()
        ],
        "tone": voice(e),
    }

    def add(op, label, minutes, section="trade", hint=""):
        result["actions"].append(
            {
                "op": op,
                "label": f"{PREFIX}{label} · {minutes} мин · №{o['revision']}",
                "title": label,
                "minutes": minutes,
                "section": section,
                "hint": hint,
            }
        )

    if not bio:
        result["bio"].append(
            "Выбери одно воспоминание, если оно подходит герою. Это добавит двух знакомых и семейное дело. Можно продолжать без него."
        )
        for i, row in enumerate(histories(e)):
            site = zone(e)["sites"][row["site"]]["name"]
            add(
                "past" + str(i),
                row["title"],
                10,
                "bio",
                f"{row['family']} Бывшее место работы — {site}. {row['price']} ₡ в течение 10 суток.",
            )
    else:
        f, r = [s.npc_registry.npcs[k] for k in (bio["friend"], bio["rival"])]
        result["bio"] = [
            bio["title"],
            bio["family"],
            "Прежняя работа · " + bio["employer"],
            f"{f['name']} · {continuity.relation(f)}. {bio['friend_story']}",
            f"{r['name']} · {'вражда' if r.get('grudge') else 'перемирие'}. {bio['enemy']}",
            bio["asset"]
            + (" · передано смене" if bio["spent"] else " · в собственности"),
        ]
        if not bio["paid"]:
            left = bio["due"] - citylife.day_at(now)
            result["bio"].append(
                f"{bio['favor']} · {bio['price']} ₡. "
                + (
                    f"До срока {left} сут."
                    if left > 0
                    else "Срок пропущен. Ещё можно вернуть долг."
                )
            )
            if s.character["credits"] >= bio["price"]:
                add("pay", bio["favor"] + f" · −{bio['price']} ₡", 10, "bio")
        else:
            result["bio"].append("Обязательство выполнено.")
        if r.get("grudge") and corridor.local(s):
            add(
                "peace",
                "Разобрать старый спор · " + r["name"],
                90,
                "bio",
                "Сверить старые ведомости вместе. Откроет совместную работу.",
            )
        if not bio["spent"] and corridor.local(s) and remaining >= 40:
            add(
                "asset",
                "Передать имущество смене",
                40,
                "bio",
                "Один раз. Ещё две партии к плану производства, если хватит бюджета.",
            )
    if not supply.local(s):
        result["headline"] = "Сводка доступна в Нью-Токио"
        return result
    groups = o["groups"]
    job = s.citylife.get("career")
    contract = o["contract"]
    result["headline"] = (
        f"Рационы · {o['stock']} на складе" if o["stock"] else "Рационы закончились"
    )
    result["stock"] = o["stock"]
    ration = next((x for x in district_factions.shop_offer(e)["items"]
                   if x["id"] == o["item"]), None) if o["stock"] else None
    result["ration_quote"] = ration["price"] if ration else None
    if ration and s.character["credits"] >= ration["price"]:
        add("ration", f"Купить рацион на 3 дня · −{ration['price']} ₡", 5)
    delta = supply.tariff(o) - 100
    result["market"] = (
        f"Сверка через {remaining // 1440} дн. {remaining % 1440 // 60} ч {remaining % 60} мин. "
        + (
            (f"Рацион {ration['price']} ₡ · к базовой цене {delta:+}%."
             if ration else "Рациона нет в кассе.")
            if o["stock"]
            else "Продажи приостановлены."
        )
    )
    result["shipment"] = (
        "Первый конкурс открыт. Груз придёт через пять суток после выбора поставщика."
        if not o["period"]
        else "В пути нет партий."
    )
    if contract:
        result["shipment"] = (
            f"{groups[contract['owner']]['name']} · {contract['qty']} партий. "
            + ("Срок перенесён на следующую сверку. Поставка ещё не принята."
               if contract.get("delayed") else "В пути. Приёмка при следующей сверке.")
        )
    result["news"] = o["news"][-5:]
    result["reports"] = supply.feed(s)
    if not result["reports"] and o.get("summary"):
        result["news"].append(o["summary"])  # Legacy save, until next settlement.
    result["longhaul"] = (
        f"{o['route']} · до прибытия {o['import_day'] - campaign_day + 1} сут."
    )
    if o["boost"]:
        result["news"] = result["news"] + [
            f"К плану производства +{o['boost']} в пределах бюджета."
        ]
    run = s.corridor or {}
    witness = "voices" in run.get("season", {}).get("flags", []) and not o.get(
        "witness_used"
    )
    for g in groups:
        active = g["until"] <= o["period"]
        site = zone(e)["sites"][g["site"]]["name"]
        employee = job and job["zone"] == "ind" and job["index"] == g["site"]
        manager = g["delegates"][g["term"] % len(g["delegates"])]
        line = f"{g['name']} · {manager}. {g['goal']}. {site} · договоров {g['wins']}."
        if not active:
            line += f" Банкротство. Найм через {remaining // 1440 + (g['until'] - o['period'] - 1) * 5} сут."
        elif o.get("hiring") == g["site"]:
            line += " Новые поручения и смены +20 ₡."
        if employee:
            line += f" Бюджет участка {g['budget']} ₡."
        result["groups"].append(line)
        if o["support"] == g["id"]:
            result["news"].append("Подана рекомендация · " + g["name"])
        if not active or not corridor.local(s) or o["support"] or (contract and contract.get("delayed")):
            continue
        if remaining >= 100:
            add(
                "bid" + g["id"],
                "Помочь заявке " + g["name"],
                100,
                hint="Сверить грузовые листы. Повышает шансы участка на договор.",
            )
        contact = bio and s.npc_registry.npcs[bio["friend"]]
        trusted = (
            contact
            and contact.get("friend")
            and not contact.get("grudge")
            and contact["trust"] >= 2
        )
        if remaining >= 15 and (
            witness or (trusted and bio["paid"]) or (employee and job["shifts"] >= 3)
        ):
            add(
                "fast" + g["id"],
                "Рекомендовать " + g["name"],
                15,
                hint="По записи свидетелей"
                if witness
                else "Через знакомого или по стажу",
            )
    if not corridor.local(s):
        result["news"].append("Заявки принимают в Индустриальном коридоре.")
    return result


def adopt(e, row):
    s = e.state
    z = zone(e)
    now = citylife.day_at(e._campaign_minute())
    profiles = supply.data(e.kb, "NPC_RELATIONS")["lifepath_relationship_types"][
        "relationship_categories"
    ]["professional"]
    site = row["site"]
    # Do not overwrite an existing friend, enemy, referral or explicit player history.
    candidates = [
        citylife.citizen(s, z, (site + i) % 4, j) for i in range(4) for j in range(4)
    ]
    pool = [
        x
        for x in candidates
        if not x["met_count"] and x["resident"] not in s.citylife.get("referrals", {})
    ]
    if len(pool) < 2:
        return None
    f, r = pool[:2]
    for npc, kind, story in (
        (f, "former_colleague", row["friend"]),
        (r, "competitive_rival", row["enemy"]),
    ):
        index = int(npc["resident"].split("-")[-2])
        workplace = z["sites"][index]
        npc.update(
            past=story,
            workplace=" › ".join(
                [corridor.BASE[k] for k in citylife.GEO]
                + [workplace["street"], workplace["name"]]
            ),
            bonded=now,
            trust=2 if npc is f else 0,
            friend=npc is f,
            grudge=npc is r,
            style=profiles[kind]["interaction_style"],
        )
        s.npc_registry.register(npc)
        s.npc_registry.record_encounter(
            npc["name"],
            s.world_sim.turn_count,
            note=story,
            disposition_change=1 if npc is f else -1,
        )
    s.orbit["bio"] = dict(
        row,
        employer=z["sites"][site]["name"],
        friend_story=row["friend"],
        friend=f["name"],
        rival=r["name"],
        due=now + 10,
        paid=False,
        spent=False,
    )
    return f"{row['family']} {f['name']} помнит вашу первую смену. А вот {r['name']} по-прежнему избегает встречи."


def execute(e, op):
    s = e.state
    o = s.orbit
    b = o.get("bio")
    if op.startswith("past"):
        return adopt(e, histories(e)[int(op[-1])])
    if op == "ration":
        purchase = e._handle_mechanical_action({"type": "buy", "target": o["item"]})
        if not purchase.get("success"):
            return None
        return f"Касса · {purchase['bought']}. Списано {purchase['price']} ₡. На складе осталось {o['stock']}."
    if op == "pay":
        s.character["credits"] -= b["price"]
        season = continuity.season_today(s)
        if season:
            season["cost"] += b["price"]
        b["paid"] = True
        o["memory"].pop("arrears", None)
        f = s.npc_registry.npcs[b["friend"]]
        f["trust"] = min(5, f["trust"] + 1)
        if b.get("late") and not f.get("grudge"):
            f["friend"] = True
            f["bonded"] = citylife.day_at(e._campaign_minute())
        return f"Семья получила {b['price']} ₡. {f['name']} подтверждает перевод."
    if op == "peace":
        r = s.npc_registry.npcs[b["rival"]]
        r.pop("grudge")
        r["trust"] = 1
        msg = f"{r['name']} убирает ведомости. «В следующий раз сначала поговорим». Вражда закончилась."
        s.npc_registry.record_encounter(
            r["name"], s.world_sim.turn_count, note=msg, disposition_change=1
        )
        return msg
    if op == "asset":
        b["spent"] = True
        o["boost"] += 2
        return b["asset"] + " теперь в распоряжении смены. К плану следующей партии +2."
    g = next(x for x in o["groups"] if op.endswith(x["id"]))
    o["support"] = g["id"]
    if op.startswith("fast") and "voices" in (s.corridor or {}).get("season", {}).get(
        "flags", []
    ):
        o["witness_used"] = True
    rep = s.faction_reputation
    key = next(
        (
            k
            for k in (g["name"], g["id"], g["name"].upper().replace(" ", "_"))
            if k in rep
        ),
        g["id"],
    )
    previous = rep.get(key, 0)
    rep[key] = max(previous, min(100, previous + 2))
    return f"{g['name']} приняла сверенные ведомости. Репутация +{rep[key] - previous}. Итог конкурса появится в сводке."


def prompt(e, action):
    v = view(e)
    if not v:
        return []
    parts = [
        "Манера ведущего · " + v["tone"],
        "Память героя. Не приписывай её NPC. События подтверждены движком.",
    ]
    if e.state.orbit.get("bio"):
        parts.extend(v["bio"])
        b = e.state.orbit["bio"]
        for name in (b["friend"], b["rival"]):
            npc = e.state.npc_registry.npcs[name]
            if name.casefold() in action.casefold():
                parts.append(name + " · манера разговора · " + npc["style"])
    # Retrieve facts related to this sentence even after the chat window rolls over.
    words = {w[:5] for w in re.findall(r"\w{4,}", action.casefold())}

    def relevance(entry):
        return sum(w in entry.casefold() for w in words)

    facts = sorted(v["history"], key=relevance)[-5:]
    parts.extend(facts)
    parts.extend(supply.prompt(e.state))
    if v.get("ration_quote") is not None:
        parts.append(f"Текущая цена героя у кассы: {v['ration_quote']} ₡.")
    parts.extend(
        [
            "Возможные действия. Показывай как предложения, не объявляй выполненными.",
            *[a["title"] for a in v["actions"] if not a["op"].startswith("past")][:4],
        ]
    )
    return parts


def propose(e, text, v):
    """No mutation and no clock tick. The model may suggest only a visible index."""
    street = e._city_view()
    order = engineer_job.view(e.state, e.streets, e._campaign_minute()) or {}
    labels = [
        a["label"]
        for a in v["actions"]
        + order.get("actions", [])
        + street["life"]["actions"]
        + street["actions"]
    ]
    if order.get("move"):
        labels.insert(0, order["move"])
    labels += [x["label"] for x in street["rooms"] if not x["current"]]
    labels += [x["label"] for x in (street.get("incident") or {}).get("actions", ())]
    if e.state.corridor:
        district = e._corridor_view()
        for group in (district, district["neighborhood"], district.get("season") or {}):
            labels.extend(x["label"] for x in group.get("actions", []))
    terms = set(re.findall(r"\w{3,}", text.casefold()))

    def score(line):
        return sum(w[:4] in line.casefold() for w in terms)

    labels = sorted(set(labels), key=lambda l: (-score(l), l))[:16]
    selected = None
    if not labels:
        return {
            "narrative": "Здесь пока нет доступных действий. Уточни намерение в свободной форме.",
            "proposals": [],
            "game_state": e.get_full_state(),
        }
    if not score(labels[0]) or len(labels) > 1 and score(labels[0]) == score(labels[1]):
        instructions = (
            'Сопоставь просьбу с одним пунктом. Верни только JSON {"index":0} для первого или {"index":null} при сомнении. '
            "Нумерация с нуля. Не меняй мир. Список действий "
            + json.dumps(labels, ensure_ascii=False)
        )
        try:
            raw = e.ai.generate(
                system_prompt=instructions,
                messages=[{"role": "user", "content": text[:500]}],
                temperature=0.1,
                max_tokens=24,
            )
            obj = json.loads(raw)
            if (
                isinstance(obj, dict)
                and set(obj) == {"index"}
                and type(obj["index"]) is int
                and 0 <= obj["index"] < len(labels)
            ):
                selected = labels[obj["index"]]
        except (ValueError, TypeError, TimeoutError, ConnectionError):
            pass
    else:
        selected = labels[0]
    return {
        "narrative": "Подтверди действие. Время пока не прошло."
        if selected
        else "Уточни намерение. Ближайшие доступные действия приведены ниже. Время не прошло.",
        "proposals": [selected] if selected else labels[:2],
        "game_state": e.get_full_state(),
    }


def route(e, text):
    s = e.state
    if not s.orbit or s.phase != "playing" or e.combat_engine.in_combat:
        if text.startswith(PREFIX):
            return {
                "error": "Сейчас нет доступа к делам района.",
                "game_state": e.get_full_state(),
            }
        return None
    plain = text.casefold().strip(" .!")
    asking = plain.startswith(("хочу ", "планирую ", "намерен ", "намерена "))
    aliases = {
        "помочь opa": "bidNF8",
        "помочь lunartech": "bidMC1",
        "вернуть долг семье": "pay",
        "помириться с соперником": "peace",
        "передать имущество смене": "asset",
    }
    if not (asking or text.startswith(PREFIX) or plain in aliases):
        return None
    v = view(e)
    if asking:
        return propose(e, text, v)
    option = next(
        (
            a
            for a in v["actions"]
            if text == a["label"] or aliases.get(plain) == a["op"]
        ),
        None,
    )
    if option:
        msg = execute(e, option["op"])
        if msg:
            s.orbit["revision"] += 1
            if s.corridor:
                s.corridor["revision"] += 1
            key = option["op"]
            if key != "ration":
                supply.remember(
                    s, "support" if key.startswith(("bid", "fast")) else key, msg
                )
            s.conversation_history.append({"role": "user", "content": option["title"]})
            return e._finish_timed_action(text, msg, option["minutes"])
    return {
        "error": "Действие недоступно. Проверь район, деньги, срок и уже принятые решения.",
        "game_state": e.get_full_state(),
    }
