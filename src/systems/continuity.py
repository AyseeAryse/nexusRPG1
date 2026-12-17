"""Player employment and personal ties in the 2387 playtest.

Project actions from the current scene and execute only a fresh matching option.
Save compact career facts separately from the narrator's conversation window.
"""

from src.content.work_cases import CASES

from . import civil_role, households, local_payroll, supply

DAY = 1440
GRACE = 5
RANKS = ("стажёр", "специалист", "наставник")
PAST = ("у нас общий дом в прошлом", "мы вместе начинали", "мы прежде работали вместе")


def record(state, day, text, event="contact"):
    mem = state.citylife
    n = day - mem.get("epoch", day) + 1
    mem["diary"] = (mem.get("diary", []) + [f"День {n} · {text}"])[-24:]
    if state.orbit:
        supply.remember(state, event, f"День {n} · {text}")


def close_case(state, day, choice=None):
    job = state.citylife.get("career")
    if not job or "case" not in job:
        return
    case = job.pop("case")
    title = case["site"]
    text = CASES[title]
    firm = state.citylife["districts"][job["zone"]]["firms"][job["index"]]
    if choice is None:
        # Absent player. The supervisor clears backlogs before taking premium orders.
        team = firm["queue"] >= 5
        actor = "Сводка смены"
    else:
        team = choice == "queue"
        actor = "Твоё решение"
    firm["jobs" if team else "lost"] += 1
    result = text[2 if team else 4]
    msg = f"{title} · {actor}. {result}"
    if choice == "premium":
        if not state.citylife.get(local_payroll.KEY):
            state.character["credits"] += 60
        season = season_today(state)
        if season:
            season["income"] += 60
        msg += " +60 ₡."
    record(state, day, msg, "work_choice")
    state.citylife["notice"] = msg
    return msg


def expire_case(state, day):
    case = (state.citylife.get("career") or {}).get("case")
    if case and day >= case["deadline"]:
        close_case(state, case["deadline"])


def end_job(state, day, reason):
    close_case(state, day)
    job = state.citylife.pop("career")
    msg = f"{job['address']} · {reason}. Смен за договор — {job['shifts']}."
    if job["planet"] == "Луна":
        msg += " Постоянные жители сохраняют право жить в колонии."
    record(state, day, msg, "contract")
    state.citylife["notice"] = msg
    return msg


def advance(state, day):
    job = state.citylife.get("career")
    if job and day >= job["due"]:
        end_job(state, job["due"], "договор прекращён за пропуски")


def missed(state, npc, day):
    npc["grudge"] = True
    record(state, day, npc["name"] + " · срок сорван. Нужен личный разговор.")


def relation(npc):
    if npc.get("grudge"):
        return "ссора"
    if npc.get("friend"):
        return "дружба"
    if npc.get("past"):
        return "старая связь"
    return "знакомство"


def rank(job):
    return int(job["shifts"] >= 3) + int(job["shifts"] >= 8)


def season_today(state):
    run = state.corridor
    if run and run.get("season") and run["day"] <= 90:
        return run["season"]
    return None


def scene(state, zone, here, present, rows, now, day, prefix):
    """No hidden household info, no assignment of backstory on read."""
    mem = state.citylife
    job = mem.get("career")
    area = households.district(state, zone) if zone else None
    out = {
        "job": "",
        "advice": [],
        "contacts": [],
        "diary": mem.get("diary", [])[-5:],
        "actions": [],
    }
    address = zone["sites"][here[0]]["rooms"][0]["address"] if here else ""
    today = day - mem.get("epoch", day) + 1

    def offer(op, text, mins, who="", **extra):
        out["actions"].append(
            dict(op=op, label=prefix + text, minutes=mins, who=who, **extra)
        )

    if job:
        level = rank(job)
        badge = RANKS[level]
        nxt = (" · повышение после 3 смен", " · повышение после 8 смен", "")[level]
        out["job"] = (
            f"{job['address']} · {badge} · смен {job['shifts']}{nxt}. "
            f"До расторжения {job['due'] - day} сут. Отсчёт в 08:00. Нужно выходить раз в пять суток."
        )
        offer("resign", "Расторгнуть договор · " + job["address"], 10)
    for name, npc in state.npc_registry.npcs.items():
        if not npc.get("resident") or not (
            npc.get("past") or npc.get("friend") or npc.get("grudge")
        ):
            continue
        out["contacts"].append(
            " · ".join(
                filter(
                    None, [name, relation(npc), npc.get("past"), npc.get("workplace")]
                )
            )
        )
    if not area:
        return out
    public = mem.get("regions", {}).get(zone["planet"], {})
    out["report"] = public.get("news", "")
    if civil_role.supervised_child(state):
        out["advice"].append(civil_role.WORK_MESSAGE)
        return out
    if not here:
        out["advice"].append(
            "Зайди на предприятие и познакомься с сотрудником. Договор добровольный."
        )
        return out
    index, _, site, _, tags, skill = here
    at_work = job and (job["zone"], job["index"]) == (zone["key"], index)
    contacts = [npc for npc in present if npc["met_count"]]
    for npc in contacts:
        name = npc["name"]
        if npc.get("grudge"):
            offer(
                "reconcile", "Отработать сорванное дело без оплаты · " + name, 60, name
            )
            continue
        if not npc.get("past"):
            for k, row in enumerate(rows):
                if row and str(k) not in mem.get("past", {}):
                    offer(
                        "past",
                        f"Вспомнить · {name} · {PAST[k]} · {row['name']}",
                        20,
                        name,
                        key=k,
                    )
        if (
            not npc.get("friend")
            and npc["completed"]
            and npc["trust"] >= max(2, npc["threshold"])
        ):
            offer("friend", "Поговорить по душам · " + name, 60, name)
        if at_work and npc.get("friend") and not job.get("cover"):
            offer(
                "cover", "Попросить о подмене один раз · +3 суток · " + name, 15, name
            )

    if not job:
        if supply.suspended(state, zone["key"], index):
            out["advice"].append(
                "Участок обанкротился. Приём новых сотрудников временно закрыт."
            )
            return out
        former = state.orbit.get("bio", {})
        returning = zone["key"] == "ind" and former.get("site") == index
        qualified = bool(tags or skill >= 2 or returning)
        if returning:
            out["advice"].append(
                "Прежний работодатель подтвердил стаж. Для нового договора поговори с сотрудником."
            )
        reference = any(n["trust"] >= 2 and not n.get("grudge") for n in contacts)
        if (
            contacts
            and (qualified or reference)
            and any(not n.get("grudge") for n in contacts)
        ):
            offer(
                "hire",
                f"Подписать договор · {address} · минимум смена за 5 суток",
                30,
                index=index,
            )
        else:
            out["advice"].append(
                "Для найма нужен знакомый на месте и профиль по биографии, навык от 2 или доверие сотрудника от 2. Помоги с делом или вспомни общее прошлое."
            )
        return out
    if not at_work:
        out["advice"].append(
            "Смена доступна по адресу договора. Для перехода на другое место сначала уволься."
        )
        return out
    payroll = local_payroll.employer(state, zone["key"], index)
    case = job.get("case")
    if case:
        content = CASES[case["site"]]
        left = case["deadline"] * DAY + 480 - now
        out["case"] = f"{content[0]} До решения смены {left // 60} ч {left % 60} мин."
        if left >= 60:
            offer("queue", content[1] + " · к очереди −2 при расчёте", 60)
            if local_payroll.can_pay(state, payroll, 60):
                offer("premium", content[3] + " · +60 ₡ · к очереди +2 при расчёте", 60)
            else:
                out["advice"].append("Подрядчик не подтвердил бюджет премиального заказа.")
    if not job.get("cover"):
        out["advice"].append(
            "Друг с этого предприятия может один раз продлить срок на 3 суток."
        )
    season = season_today(state)
    worked = mem.get("worked") == day or (
        season and season["worked"] == state.corridor["day"]
    )
    if not worked and 480 <= now % DAY <= 960:
        firm = area["firms"][index]
        pay = (
            firm["wage"]
            + 35
            + rank(job) * 25
            + min(skill, 5) * 3
            + households.bonus(state, zone, index)
        )
        if local_payroll.can_pay(state, payroll, pay):
            offer("shift", f"Смена · {site['name']} · день {today} · {pay} ₡", 480, pay=pay)
        else:
            out["advice"].append("Оплачиваемая смена недоступна: подрядчик сохранил резерв на ближайшую поставку.")
            if "downtime" not in job:
                offer("downtime", "Зафиксировать простой работодателя · +1 сутки к сроку", 10, pay=pay)
    else:
        out["advice"].append(
            "Полная смена сегодня уже оплачена."
            if worked
            else "Начало смены с 08:00 до 16:00."
        )
    offer(
        "morning",
        f"Дождаться 08:00 · день {today + 1} · счета и сроки действуют",
        (day + 1) * DAY + 480 - now,
    )
    return out


def act(state, zone, day, rows, option, add_xp, *, minute=None):
    if civil_role.supervised_child(state) and option["op"] in {"hire", "shift", "queue", "premium", "reconcile", "downtime"}:
        return None
    mem = state.citylife
    job = mem.get("career")
    op, name = option["op"], option["who"]
    if op in ("shift", "premium"):
        payroll = local_payroll.employer(state, zone["key"], job["index"])
        if payroll and (minute is None or not local_payroll.fund(
                state, payroll, option["pay"] if op == "shift" else 60, minute, op)):
            return None
    if op == "downtime":
        payroll = local_payroll.employer(state, zone["key"], job["index"])
        if not payroll or "downtime" in job or local_payroll.can_pay(state, payroll, option["pay"]):
            return None
        job["downtime"] = day
        job["due"] += 1
        msg = "На месте подтверждён простой участка. Срок договора продлён на сутки один раз; смены и выплаты нет."
        record(state, day, msg, "employer_downtime")
        mem["notice"] = msg
        return msg, option["minutes"]
    if op in ("queue", "premium"):
        return close_case(state, day, op), option["minutes"]
    if op == "resign":
        return end_job(state, day, "увольнение по собственному желанию"), option[
            "minutes"
        ]
    if op == "morning":
        return "До утра. Расчёты и договоры продолжают действовать.", option["minutes"]
    milestone = True
    if op == "hire":
        i = option["index"]
        site = zone["sites"][i]
        location = state.current_location
        address = " › ".join(
            [
                location["planet"],
                location["city"],
                location["district"],
                site["rooms"][0]["address"],
            ]
        )
        mem["career"] = {
            "zone": zone["key"],
            "index": i,
            "address": address,
            "planet": zone["planet"],
            "shifts": 0,
            "due": day + GRACE,
        }
        msg = f"{address} · договор подписан. Хотя бы одна смена каждые пять суток до 08:00."
    elif op == "shift":
        pay = option["pay"]
        if not mem.get(local_payroll.KEY):
            state.character["credits"] += pay
        season = season_today(state)
        if season:
            season["income"] += pay
            season["worked"] = state.corridor["day"]
            season["shifts"] += 1
        mem["worked"] = day
        prev = rank(job)
        job.update(shifts=job["shifts"] + 1, due=max(job["due"], day + GRACE))
        households.district(state, zone)["firms"][job["index"]]["jobs"] += 1
        msg = (
            f"{zone['sites'][job['index']]['name']} · смена {job['shifts']}. +{pay} ₡."
        )
        site = zone["sites"][job["index"]]["name"]
        if job["shifts"] == 2 and site in CASES:
            job["case"] = {"site": site, "deadline": day + 2}
            msg += " Бригадир просит выбрать заказ в разделе «Работа и связи». Через два утра смена решит сама."
        levels = add_xp(40)
        msg += " +40 опыта."
        for level_up in levels:
            msg += f" Уровень {level_up['new_level']}. Очков навыков +{level_up['skill_points']}."
        milestone = prev != rank(job) or bool(levels)
        if prev != rank(job):
            msg += f" Повышение · {RANKS[rank(job)]}. Следующая ставка выше на 25 ₡."
    else:
        npc = state.npc_registry.npcs[name]
        if op == "past":
            k = option["key"]
            npc["past"] = PAST[k] + " · " + rows[k]["name"]
            mem.setdefault("past", {})[str(k)] = name
            npc["trust"] = min(5, npc["trust"] + 1)
            msg = f"{name} · {npc['past']}. «Теперь помню. Можешь сослаться на меня при найме»."
        elif op == "friend":
            npc["friend"] = True
            npc["bonded"] = day
            msg = f"{name} · дружба. «Если понадобится подмена, найди меня на работе»."
        elif op == "reconcile":
            npc.pop("grudge")
            npc["bonded"] = day
            npc["trust"] = min(5, npc["trust"] + 1)
            msg = f"{name} · дело исправлено. Ссора позади."
        elif op == "cover":
            job["cover"] = name
            job["due"] += 3
            msg = (
                f"{name} · согласие на подмену. Срок продлён на трое суток без оплаты."
            )
        else:
            raise ValueError(op)
        state.npc_registry.record_encounter(
            name,
            state.world_sim.turn_count,
            context=msg,
            note=msg,
            disposition_change=int(op != "cover"),
        )
    if milestone:
        record(state, day, msg, "contract" if op == "hire" else op)
    mem["notice"] = msg
    return msg, option["minutes"]
