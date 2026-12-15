"""Opt-in, finite Tokyo season. Numbers and institutions here are playtest proposals."""

from . import corridor, supply

LAST = 90
SHIFT = 480
WORK = "Отработать смену"
PLAN = "Работать до конца пятидневки"
WAIT = "Пропустить остаток пятидневки"
PAY = "Погасить долг из кошелька"
CLASS = "Помочь Саэ на занятии · 180 ₡"


def start(state, budget):
    if budget == "season450":
        state.character["credits"] = 450
    state.corridor["season"] = {
        "opening": state.character["credits"],
        "tenure": True,
        "debt": 0,
        "income": 0,
        "cost": 0,
        "shifts": 0,
        "worked": 0,
        "taught": [],
        "relation": 0,
        "flags": [],
        "resolved": [],
        "history": [],
        "months": [],
        "closed": 0,
        "bus": False,
        "food": 24,
        "parts": 260,
        "rent": 450,
        "teacher": "Саэ",
        "luna": "Мать Мины сохраняет проживание. Идёт срок переезда из служебной квартиры.",
        "council": "Публичных решений пока нет.",
        "residence": "В архиве одна ведомость.",
        "finish": "",
    }
    return (
        "Пробный сезон · 90 суток с 08:00. В начале у тебя "
        f"{state.character['credits']} ₡. Еда и дорога оплачиваются каждый день, жильё каждые десять дней. "
        "Если денег не хватит, долг перейдёт на следующее утро. Работать и вмешиваться в события можно по желанию."
    )


def eligible(periods):
    """Intervals are start inclusive, end exclusive, relative to the application month."""
    months = set()
    for start_month, end_month in periods:
        months.update(range(max(start_month, -60), min(end_month, 0)))
    return len(months), len(months) >= 36


def vote(votes, expansion, funded):
    return votes >= (4 if expansion else 3) and (not expansion or funded)


def housing(day, exchange, appeal, income, emergency=False):
    if emergency:
        return "Аварийный перевод в безопасную комнату. Спор о проживании рассматривается отдельно."
    if appeal:
        return (
            "Выселение приостановлено комиссией. Семья остаётся до решения по жалобе."
        )
    if exchange:
        return "Согласован обмен. У семьи постоянная квартира у школы."
    if day < LAST:
        return "Идёт переходный срок. У семьи по-прежнему есть право жить в городе."
    return f"Свободных квартир нет. Город предложил временную комнату за {income // 10} ₡ в месяц. Право проживания сохранено."


def period(run):
    return (run["day"] - 1) // 5 + 1


def story(run, data):
    s = run.get("season")
    if not s or run["day"] > LAST or period(run) in s["resolved"]:
        return None
    return next(
        x
        for x in data["season"]["arcs"]
        if x["period"] == period(run) and x["role"] in ("all", run["role"])
    )


def remember(run, line):
    run["season"]["history"].append(f"День {run['day']} · {line}")
    corridor.record(run, line)


def choose(run, event, choice):
    s = run["season"]
    s["flags"].append(choice["flag"])
    s["resolved"].append(event["period"])
    if event["role"] != "all":
        s["relation"] = min(
            6,
            s["relation"]
            + (2 if choice["flag"] in ("team", "circle", "return") else 1),
        )
    remember(run, event["title"] + " · " + choice["result"])
    return choice["result"]


def job(run, data):
    return data["season"]["jobs"][run["role"]]


def rate(run, data):
    s = run["season"]
    first_week = bool(set(job(run, data)["bonus"]).intersection(run["items"]))
    return (
        job(run, data)["rate"]
        + (
            {"home": 10, "city": 5}.get(run["role"], 0)
            if s.get("tenure") and s["shifts"] >= 15
            else 0
        )
        + (10 if first_week else 0)
        + (10 if s["relation"] >= 3 else 0)
    )


def fare(s):
    if s["bus"] or ("care" in s["flags"] and s["closed"] >= 85):
        return 4
    if "escort" in s["flags"] and s["closed"] >= 15:
        return 6
    return 8


def bill(s, day):
    daily = s["food"] + fare(s)
    return (
        daily
        + (s["rent"] if day % 10 == 0 else 0)
        + (s["parts"] + 480 if day % 30 == 0 else 0)
    )


def settle(state):
    s = state.corridor["season"]
    amount = min(s["debt"], max(0, state.character["credits"]))
    state.character["credits"] -= amount
    s["debt"] -= amount
    return amount


def payday(state, data):
    run = state.corridor
    s = run["season"]
    assert run["day"] <= LAST and s["worked"] != run["day"]
    pay = rate(run, data)
    s["worked"] = run["day"]
    s["shifts"] += 1
    s["income"] += pay
    state.character["credits"] += pay
    return pay


def actions(state, data, now, paths):
    run = state.corridor
    s = run.get("season")
    if not s:
        return
    remaining = run["since"] + run["day"] * corridor.DAY - now
    if remaining >= 5 and s["debt"] and state.character["credits"] > 0:
        yield PAY, 5, None
    if run["day"] > LAST:
        return
    if (
        s["closed"] >= 65
        and {"diner", "evening"} <= set(s["flags"])
        and period(run) not in s["taught"]
        and 180 + paths["cafe"][0] <= remaining
    ):
        yield CLASS, 180 + paths["cafe"][0], "cafe"
    dest = job(run, data)["place"]
    duration = SHIFT + paths[dest][0]
    if s["worked"] != run["day"] and duration <= remaining:
        yield WORK, duration, dest
    span = (period(run) * 5 - run["day"]) * corridor.DAY + remaining
    if run["day"] > 7:
        # A plan starts immediately. At most three shifts can be booked per block.
        if s["worked"] != run["day"] and duration <= remaining and span > remaining:
            yield PLAN, span, dest
        yield WAIT, span, None
    e = story(run, data)
    if e and e["place"] in paths:
        for c in e["choices"]:
            cost = c["minutes"] + paths[e["place"]][0]
            if cost <= remaining:
                yield c["label"], cost, e["place"]


def act(state, data, now, text):
    run = state.corridor
    if not run.get("season") or not corridor.position(state, data):
        return None
    available = corridor.paths(run, data, run["room"])
    for label, mins, dest in actions(state, data, now, available):
        if label != text:
            continue
        if dest:
            corridor.enter(state, data, dest)
        run["revision"] += 1
        s = run["season"]
        if label == WORK:
            msg = f"{job(run, data)['title']} · смена окончена. Начислено {payday(state, data)} ₡."
        elif label == CLASS:
            s["taught"].append(period(run))
            state.character["credits"] += 180
            s["income"] += 180
            msg = [
                "В столовой учатся различать шум двигателя и помеху записи. Один слушатель узнаёт старую развозку.",
                "Саэ показывает на тренажёре CAD две похожие кривые. Дежурная из клиники замечает сдвиг времени.",
                "Двое подростков спрашивают, можно ли поступить без дара. Вместе вы составляете список обычных профессий лаборатории.",
                "Из Белого Сада присылают пробную запись. На листе с ответами одна и та же ошибка у землян и марсиан.",
                "Курс окончен. Хозяйка забирает последнюю анкету, вписывает своё имя и просит не убирать со стола доску.",
            ][period(run) - 14] + " За занятие начислено 180 ₡."
            remember(run, msg)
        elif label == PLAN:
            count = min(3, period(run) * 5 - run["day"] + 1)
            s["booked"] = count
            msg = f"В расписание вошло смен — {count}. Ставка за каждую {rate(run, data)} ₡. Остальные дни до конца пятидневки свободны. Итоги в журнале."
        elif label == WAIT:
            msg = "Пятидневка завершилась. Оставшиеся вопросы решали жители и службы района."
        elif label == PAY:
            msg = f"Внесено в счёт долга {settle(state)} ₡."
            if not s["debt"] and s["finish"]:
                s["finish"] = s["finish"].replace(
                    "Долг остаётся доступен для погашения.",
                    "Долг погашен после сезона.",
                )
                remember(run, msg)
        else:
            e = story(run, data)
            msg = choose(run, e, next(c for c in e["choices"] if c["label"] == label))
            if state.orbit:
                supply.remember(state, f"season{e['period']}", e["source"] + " · " + e["title"] + ". " + msg)
        return msg, mins
    return None


def consequences(state, data):
    run = state.corridor
    s = run["season"]
    flags = set(s["flags"])
    day = run["day"]

    def news(line):
        remember(run, line)

    if day == 10:
        if set(job(run, data)["bonus"]).intersection(run["items"]):
            news("В табеле учли работу первой недели. Надбавка к смене 10 ₡.")
    elif day == 15:
        s["bus"] = "survey" in flags or "bus" in run["items"]
        news(
            "Рин · "
            + (
                "Прямой рейс продлён до пересмотра. Проездной теперь дешевле."
                if s["bus"]
                else "Прямой рейс снят. Обход от платформы через весовую занимает 25 минут."
            )
        )
    elif day == 25:
        found = (
            "proof" in flags
            or ("archive" in flags and "local" in flags)
            or "old" in run["items"]
        )
        count, ok = eligible([(-42, -20)] + ([(-22, -6)] if found else []))
        s["residence"] = f"Акира · Учтено {count} мес. из 60. " + (
            "Можно подать заявление. Решение о статусе ещё впереди."
            if ok
            else "Для подачи не хватает подтверждённых месяцев."
        )
        news(s["residence"])
    elif day == 30:
        s["food"] = 20 if "food" in flags else 32
        news(f"«Отлив» · С завтрашнего утра продукты обходятся в {s['food']} ₡ в день.")
    elif day == 35:
        s["teacher"] = (
            "Саэ в классе"
            if "class" in flags
            else "Саэ в столовой"
            if "diner" in flags
            else "Только записи"
        )
        news("Вечерняя школа · " + s["teacher"] + ".")
    elif day == 40:
        s["parts"] = 200 if "parts" in flags else 380
        news(f"Клиника Ито · Следующий комплект обслуживания стоит {s['parts']} ₡.")
    elif day == 45:
        s["council"] = (
            "Общие часы в смете согласованы."
            if vote(3, False, False)
            else "Вопрос отложен."
        )
        if "clinic" in flags:
            s["parts"] = max(120, s["parts"] - 120)
            s["council"] += (
                " Клиники объединили приёмку. За комплект обслуживания теперь на 120 ₡ меньше."
            )
        news("Совет пяти · 3 из 5. " + s["council"])
    elif day == 50:
        s["rent"] = 410 if "rent" in flags else 520
        news(f"Управляющая · Следующий взнос за жильё {s['rent']} ₡.")
    elif day == 55:
        if "mars" in flags:
            news(
                "Лейла · Механик работал под наблюдением. Приёмку подписал местный специалист. Автобус вышел на школьный маршрут."
            )
        elif "marsride" in flags:
            news("Белый Сад · Проверяющий принял линию. Школа перенесла занятия.")
        else:
            news(
                "Белый Сад · Меню восстановлено после задержки. Вопрос о взаимном признании вынесен на слушание."
            )
    elif day in (60, 90):
        # This is Mina's mother's household. It is independent of the Tokyo player's wealth.
        s["luna"] = housing(day, "swap" in flags, "appeal" in flags, 1800)
        news("Мина · " + s["luna"])
    elif day == 65:
        n = 3 + int("audit" in flags)
        funded = "fund" in flags
        approved = vote(n, True, funded)
        s["council"] = (
            f"Новый стенд · {n} из 5. "
            + ("Гарантия есть. " if funded else "Гарантии нет. ")
            + (
                "Строительство согласовано."
                if approved
                else "Продолжается приёмка на Земле."
            )
        )
        if approved:
            s["parts"] = max(100, s["parts"] - 40)
            s["council"] += " Кредит поставщика снизит следующий счёт на 40 ₡."
        if {"evening", "diner"} <= flags:
            s["teacher"] = "Саэ ведёт оплачиваемый вечерний курс"
            s["council"] += (
                " Саэ получила часы для открытой группы. Раз в пять дней можно помочь с занятием за 180 ₡."
            )
        news(s["council"])
    elif day == 70:
        contact = job(run, data)["contact"]
        news(
            contact
            + (
                " предлагает вести совместные смены. У тебя есть личная рекомендация."
                if s["relation"] >= 3
                else " оставляет номер общей очереди. Личной рекомендации нет."
            )
        )
    elif day == 75:
        news(
            "«Шум» · "
            + (
                "Выпуск о Кайре вышел с оговорками."
                if "kair" in flags
                else "Опубликованы два снимка Нереи с разными поправками."
                if "nerea" in flags
                else "Рассказ о свободной продаже билетов остался слухом."
            )
        )
    elif day == 85:
        if "renew" in flags:
            s["bus"] = bool(s["bus"] or "mars" in flags)
        elif "care" in flags:
            s["bus"] = False
        news(
            "Рин · "
            + (
                "Прямая линия останется после сезона."
                if s["bus"]
                else "В доки по-прежнему идут через весовую."
            )
        )


def close_day(state, data):
    run = state.corridor
    s = run.get("season")
    day = run["day"]
    if not s or day > LAST or day <= s["closed"]:
        return
    if s.get("booked", 0):
        payday(state, data)
        s["booked"] -= 1
    due = bill(s, day)
    s["cost"] += due
    s["debt"] += due
    settle(state)
    s["closed"] = day
    if day % 5 == 0:
        event = story(run, data)
        if event:
            if event["role"] != "all":
                s["relation"] = max(-3, s["relation"] - 1)
            s["resolved"].append(event["period"])
            remember(run, event["source"] + " · " + event["idle"])
        consequences(state, data)
    if day % 30 == 0:
        prev = s["months"][-1] if s["months"] else {}
        entry = dict(
            day=day,
            cash=state.character["credits"],
            debt=s["debt"],
            income=s["income"],
            cost=s["cost"],
            shifts=s["shifts"],
            relation=s["relation"],
        )
        report = (
            f"День {day} · смен {s['shifts'] - prev.get('shifts', 0)} · заработок {s['income'] - prev.get('income', 0)} ₡ · "
            f"расходы {s['cost'] - prev.get('cost', 0)} ₡ · остаток {entry['cash']} ₡ · долг {entry['debt']} ₡"
        )
        entry["text"] = report
        s["months"].append(entry)
        corridor.record(run, report.split(" · ", 1)[1])
    if day == LAST:
        flags = set(s["flags"])
        if "public" in flags:
            remember(
                run, "Юна · Запись ушла в архив. Через месяц её услышат на занятиях."
            )
        if "private" in flags:
            remember(run, "Юна · Копия осталась у семьи. Клуб соберётся без записи.")
        who = job(run, data)["contact"]
        s["finish"] = (
            who
            + (
                " оставляет тебе именной ключ от общей смены."
                if s["relation"] >= 3
                else " продолжает общаться через бюро."
                if s["relation"] < 0
                else " ждёт твоего звонка."
            )
            + (
                " Долг остаётся доступен для погашения."
                if s["debt"]
                else " Все бытовые счета оплачены."
            )
            + " Сезон окончен. Новых начислений нет, жизнь района продолжается."
        )
        remember(run, s["finish"])


def view(state, data, now, paths):
    run = state.corridor
    s = run.get("season")
    if not s:
        return None
    role = job(run, data)
    options = list(actions(state, data, now, paths)) if paths else []
    e = story(run, data) if paths else None
    card = None
    if e:
        card = dict(
            title=e["title"],
            address=corridor.address(data["rooms"][e["place"]]),
            source=e["source"],
            setup=e["setup"],
            until=e["period"] * 5,
        )
    next_bill = bill(s, run["day"]) if run["day"] <= LAST else 0
    summary = f"{role['title']} · смен {s['shifts']} · {role['contact']} {s['relation']:+d} · долг {s['debt']} ₡"
    if not s["finish"]:
        summary += f" · ставка {rate(run, data)} ₡ · к утру {next_bill} ₡"
    line = f"Еда {s['food']} ₡/день · проезд {fare(s)} ₡/день · жильё {s['rent']} ₡ за 10 дней · комплект {s['parts']} ₡/месяц · школа — {s['teacher']}."
    return dict(
        summary=summary,
        budget=dict(
            next=next_bill,
            debt=s["debt"],
            earned=s["income"],
            spent=s["cost"],
            reserve=sum(
                bill(s, d) for d in range(run["day"], min(LAST + 1, run["day"] + 5))
            ),
            wage=rate(run, data),
            shifts=s["shifts"],
        ),
        prices=line,
        finish=s["finish"],
        history=s["history"],
        months=s["months"],
        council=s["council"],
        housing=s["luna"],
        residence=s["residence"],
        card=card,
        closed=s["closed"],
        actions=[
            dict(
                label=corridor.PREFIX + a,
                minutes=m,
                story=a not in (WORK, PLAN, WAIT, PAY, CLASS),
            )
            for a, m, _ in options
        ],
    )


def snapshot(run):
    if not run or not run.get("season") or run["day"] > LAST:
        return None
    s = run["season"]
    return s["closed"], s["income"], s["cost"], len(s["history"])


def receipt(run, before):
    """One short receipt at each time jump. Never expose future or other roles' scenes."""
    if before is None:
        return ""
    s = run["season"]
    closed, income, cost, count = before
    if closed == s["closed"]:
        return ""
    lines = [
        row for row in s["history"][count:] if row.split(" · ", 1)[1] != s.get("finish")
    ]
    if s["finish"]:
        lines.append(s["finish"])
    if (
        not lines
        and run["journal"]
        and run["journal"][-1].startswith(f"День {s['closed']} · ")
    ):
        lines = [run["journal"][-1]]
    money = f"За {s['closed'] - closed} сут. · выплаты при переходе +{s['income'] - income} ₡ · счета −{s['cost'] - cost} ₡ · долг {s['debt']} ₡."
    return "\n\n".join(lines[-3:] + [money])
