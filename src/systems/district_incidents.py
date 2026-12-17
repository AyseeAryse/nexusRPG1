"""Projections of the existing five-day workshop queue, not a second economy."""

from hashlib import blake2b

from . import civil_role

PREFIX = "Районная сводка · "
RECOGNIZE = {
    "прочитать районную доску": "read",
    "посмотреть очередь на доске": "read",
    "посмотреть очередь": "read",
    "разобрать часть очереди": "work",
    "помочь разобрать очередь": "work",
    "поддержать дополнительную смену": "support",
    "подать обращение за дополнительную смену": "support",
    "запросить проверку взносов": "audit",
    "помочь с очередью": "help",
    "хочу помочь с очередью": "help",
}


def clean(text):
    return " ".join(text.casefold().replace("ё", "е").strip(" .!?").split())


def requested(text):
    return text.startswith(PREFIX) or clean(text) in RECOGNIZE


def candidate(area, zone, block, deadline, supply_site=None, subject="food"):
    """Select a recipe and real employer; stable under reads, saves and profile."""
    ready = []
    for recipe in zone.get("incident_rules", ()):
        for i, firm in enumerate(area["firms"]):
            if firm["queue"] < recipe["min_queue"]:
                continue
            if recipe.get("skill") and recipe["skill"] != zone["sites"][i]["skill"]:
                continue
            score = blake2b(
                f"{area['seed']}:{block}:{recipe['id']}:{i}".encode(), digest_size=4
            ).hexdigest()
            ready.append((i == supply_site, firm["queue"], score, i, recipe))
    if not ready:
        return None
    prep, _, _, i, recipe = max(ready, key=lambda x: x[:3])
    return dict(id=f"{zone['key']}:{block}:{i}:{recipe['id']}", site=i,
                recipe=recipe["id"], min_queue=recipe["min_queue"], deadline=deadline,
                supply=prep, **({"subject": subject} if prep and subject != "food" else {}))


def seed(area, zone, block, deadline, supply_site=None, subject="food"):
    # No history or duplicated backlog; even an unseen notice is tied to this
    # period and the selected firm's authoritative state.
    area["pressure_incident"] = candidate(area, zone, block, deadline, supply_site, subject)


def view(state, zone, area, here, present, now, bonus):
    committed = area.get("pressure_incident")
    last = area.get("pressure_receipts", [])
    out = dict(current=None, receipts=[receipt_view(zone, row) for row in last], witness="", actions=[], hint="")
    if not committed or now >= committed["deadline"]:
        return out
    i = committed["site"]
    firm = area["firms"][i]
    if firm["queue"] < committed["min_queue"]:
        return out
    name = zone["sites"][i]["name"]
    recipe = next((r for r in zone["incident_rules"] if r["id"] == committed["recipe"]), None)
    if not recipe:
        return out
    notice = out["current"] = {
        "id": committed["id"], "name": name, "address": zone["sites"][i]["rooms"][0]["address"],
        "headline": recipe["headline"], "queue": firm["queue"],
        "bonus": bonus(state, zone, i), "remaining": committed["deadline"] - now,
        "public": f"{name}: очередь {firm['queue']}; надбавка к новым работам {bonus(state, zone, i)} ₡.",
        "submitted": bool(committed.get("choice")),
    }

    if committed.get("supply"):
        notice["public"] += (
            " Здесь восстанавливают фильтры для колонии. При такой очереди запас может не покрыть плановые замены."
            if committed.get("subject") == "filters"
            else " Участок готовит продуктовую поставку; при такой очереди срок под угрозой."
        )

    def option(kind, text, mins, *, token=None, **extra):
        if mins < notice["remaining"]:
            out["actions"].append(dict(kind=kind, title=text, minutes=mins,
                                      label=PREFIX+committed["id"]+" · "+(token or kind), **extra))

    if not committed.get("read"):
        option("read", "Прочитать районную доску", 5)
    if committed.get("choice"):
        out["hint"] = "Вмешательство учтено. Итог будет после общего расчёта."
        return out

    local_staff = here and here[0] == i
    job = state.citylife.get("career") or {}
    on_staff = (job.get("zone"), job.get("index")) == (zone["key"], i)
    supervisor = next((npc for npc in present if npc["met_count"] and not npc.get("grudge")), None)
    if local_staff and supervisor:
        out["witness"] = (
            f"{supervisor['name']} · слова дежурного: «Заявки накопились; "
            "что именно смена успеет закрыть, станет ясно после расчёта»."
            + (" Эта смена восстанавливает фильтры." if committed.get("subject") == "filters" else
               " Это та смена, которая готовит отправку партии." if committed.get("supply") else "")
        )
    # Background/training/profession contribute to these same established skill
    # checks, but neither a title nor a skill creates a work-site invitation.
    time_left_in_shift = 480 - (now - 480) % 480
    adult = not civil_role.supervised_child(state)
    if adult and local_staff and supervisor and time_left_in_shift >= 55 and (
        on_staff or here[5] >= 2 or (here[4] and here[5] >= 1)
    ):
        option("work", "Разобрать часть очереди вместе со сменой", 55)

    # Reuse the canonical resident-invitation and once-a-period petition guard.
    from . import households
    connections = any(households.invited(state, zone))
    mem = state.citylife
    if committed.get("subject") == "filters":
        from . import charter_budget, polar_procurement, solar_exchange
        summary = charter_budget.public_sponsors(state)
        if summary is not None and summary["arrears"]:
            notice["public"] += f" Просрочка целевых взносов: {summary['arrears']} ₡."
            if connections and not committed.get("audit"):
                option("audit", "Запросить публичную сверку взносов", 20)
        quote = polar_procurement.voluntary_quote(state)
        if quote and solar_exchange.repair_capacity(state, 1):
            notice["public"] += " Сейчас в смете не хватает средств даже на один плановый ремонт."
            if adult and connections and state.character["credits"] >= quote:
                # Bind the action to the amount displayed. A changed balance
                # produces a different label and rejects an outdated click.
                option("fund", f"Внести {quote} ₡ на ремонт без привилегий", 20,
                       token=f"fund:{quote}", quote=quote)
    if connections and area["backed"] is None and mem.get("petition") != mem["blocks"]:
        option("support", "Поддержать дополнительную смену", 30)
    if not any(o["kind"] != "read" for o in out["actions"]):
        out["hint"] = ("Для работы нужны подходящий навык и знакомый дежурный на месте. "
                       "Для обращения нужна связь с жильцом района. Можно дождаться решения без тебя.")
    return out


def matching(projected, text):
    options = projected.get("actions", ())
    if text.startswith(PREFIX):
        return next((o for o in options if o["label"] == text), None)
    kind = RECOGNIZE.get(clean(text))
    return next((o for o in options if o["kind"] == kind), None)


def apply(state, zone, area, option, diary, day, *, minute=None):
    record = area["pressure_incident"]
    firm = area["firms"][record["site"]]
    name = zone["sites"][record["site"]]["name"]
    kind = option["kind"]
    if kind in ("work", "fund") and civil_role.supervised_child(state):
        return None
    if kind == "read":
        record["read"] = True
        text = f"На районной доске: «{name}», открыто заявок {firm['queue']}. Итог после расчёта."
    elif kind == "audit":
        record["audit"] = True
        text = ("Запрос к администрации принят. После общей сверки в журнале будет ответ: "
                "сколько действительно поступило и что осталось в просрочке.")
    elif kind == "fund":
        from . import polar_procurement
        quote = option["quote"]
        if minute is None or not polar_procurement.accept_voluntary_funds(state, record["id"], quote, minute):
            return None
        record["choice"] = "fund"
        text = (f"{quote} ₡ зачислены в смету планового обслуживания. "
                "Взнос не даёт права назначать смену, менять очередь или распоряжаться чужими бюджетами. "
                "Ремонт засчитают после работы и при наличии деталей.")
    elif kind == "work":
        # Identical input to an ordinary completed workshop job. Settlement
        # consumes it once; no independent balance, payout or surprise stock.
        firm["jobs"] += 1
        record["choice"] = "work"
        text = f"{name}: смена отметила выполненную работу. При расчёте она снимет до двух заявок из очереди. Оплаты за добровольную помощь нет."
    elif kind == "support":
        from . import households
        # Same limit and vote as the existing board option.
        households.act(
            state, zone, 0, dict(op="support", who=1, minutes=option["minutes"]), None,
        )
        record["choice"] = "support"
        text = f"{name}: обращение учтено. Дополнительная смена получает голоса, но её назначат только по итогам голосования."
        if record.get("supply"):
            text += (" Если выделят смену, она поможет восстановить фильтры."
                     if record.get("subject") == "filters" else " Если выделят смену, она также поможет приготовить груз.")
    else:
        raise ValueError("Unknown allowed action")
    diary(state, day, text)
    return text, option["minutes"]


def receipt_view(zone, record):
    block, i, recipe, before, after, old_bonus, bonus, extra = record
    name = zone["sites"][i]["name"]
    text = (f"{name}: после расчёта очередь {before} → {after}, "
            f"надбавка к новым работам {old_bonus} → {bonus} ₡. "
            + ("Одобрена дополнительная смена." if extra else "Дополнительную смену не одобрили."))
    return dict(id=f"{zone['key']}:{block - 1}:{i}:{recipe}", block=block, text=text,
                before=before, after=after, extra=bool(extra), previous_bonus=old_bonus,
                bonus=bonus, source="Районная доска")


def after_settlement(state, zone, area, old, before, previous_bonus, block, bonus):
    i = old["site"]
    # Save facts, not duplicated prose or the entire report of each period.
    new = [
        block, i, old["recipe"], before, area["firms"][i]["queue"],
        previous_bonus, bonus(state, zone, i), int(area["measure"] == 1),
    ]
    area["pressure_receipts"] = (area.get("pressure_receipts", []) + [new])[-2:]
    if old.get("read") or old.get("choice") or old.get("audit"):
        involvement = {"work":"Ты помог смене делом.", "support":"Ты подал обращение.",
                       "fund":"Твой взнос зачислен в целевую смету."}.get(
            old.get("choice"), "Ты не вмешался.")
        return receipt_view(zone, new)["text"] + " " + involvement
    return None
