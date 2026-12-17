"""Observed production interruptions, not inferred causes or private balances."""

KEY = "production_stoppage"
NAMES = {"mars": "Теплицы Белого Сада", "belt": "Мастерские Цереры"}
REASON = {
    "no_fitted_part": "на линии нет пригодной оснастки",
    "crew_unfed": "смене не хватило фактически выданных пайков",
    "no_feedstock": "нет доступного лома или принятой руды",
    "cycle_unfunded": "текущий производственный цикл не обеспечен средствами",
}


def observe(m, node, day, causes, output, *, idle=False):
    """Keep one current and one prior event. No unbounded extra timeline."""
    if idle:
        return None
    root = m.setdefault(KEY, {})
    book = root.setdefault(node, {"active": None, "previous": None})
    current = book["active"]
    if output and current:
        book["previous"] = {**current, "ended": day, "first_output": output}
        book["active"] = None
        return {"event": "resumed", **book["previous"]}
    if not causes or output:
        return None
    if current:
        if current["latest"] == causes:
            return None
        report = "changed"
        current.update(latest=causes, changed=day)
    else:
        report = "stopped"
        current = {"started": day, "initial": causes, "latest": causes, "changed": day}
        book["active"] = current
    return {"event": report, **current}


def relative(m, episode):
    return {key: (value - m["epoch"] if key in ("started", "changed", "ended") else value)
            for key, value in episode.items()}


def public(m, node):
    book = m.get(KEY, {}).get(node, {})
    if episode := book.get("active"):
        return relative(m, {"event": "active", **episode})
    if episode := book.get("previous"):
        return relative(m, {"event": "resumed", **episode})
    return None


def line(node, event):
    name = NAMES[node]
    day = event["started"]
    if event["event"] == "resumed":
        return (f"{name}: после простоя с дня {day} на день {event['ended']} "
                f"выпущено партий: {event['first_output']}.")
    reasons = "; ".join(REASON[key] for key in event["latest"])
    start = "; ".join(REASON[key] for key in event["initial"])
    return (f"{name}: простой с дня {day}. Причина на последней проверке: {reasons}."
            + (f" При остановке: {start}." if reasons != start else ""))
