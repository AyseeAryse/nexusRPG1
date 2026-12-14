"""Rules for the first Tokyo–Moon episode. Its dialogue lives in active game data."""
EPISODE_ID = "critical_shipment"
CONTENT_FILE = "critical_shipment.json"
MINUTES_PER_DAY = 24 * 60

STAGES = {
    "briefing": ("Заказ открыт", ("inspect", "decline")),
    "reviewed": ("Акт изучен", ("report", "rework", "decline")),
    "scheduled": ("Рейс назначен", ("dispatch",)),
    "in_transit": ("В пути", ("arrival",)),
    "arrived": ("Поставка принята", ()),
}


def player_view(progress, content):
    status, _ = STAGES[progress["stage"]]
    route = content["routes"].get(progress["route"])
    days = 0
    delivered = 0
    if progress["stage"] in ("in_transit", "arrived"):
        days = dispatch_days(progress, route)
    if progress["stage"] == "arrived":
        days += content["voyage_days"]
        delivered = route["delivered"]
    return {
        "title": content["title"],
        "stage": progress["stage"],
        "status": status,
        "destination": content["destination"],
        "day": days,
        "reserve": max(0, content["initial_reserve"] - days) + delivered,
        "delivered": delivered,
        "actions": [content["actions"][action] for action in available_actions(progress)],
    }


def available_actions(progress):
    _, actions = STAGES[progress["stage"]]
    if progress["stage"] == "reviewed" and "measurement" not in progress:
        return (*actions, "measure")
    return actions


def dispatch_days(progress, route):
    if progress.get("measurement"):
        return route.get("early_dispatch_days", route["dispatch_days"])
    return route["dispatch_days"]


def play_action(progress, content, text, check_measurement):
    """Resolve a legal action. Return the narration and elapsed in-game minutes."""
    allowed = available_actions(progress)
    choice = text.strip().casefold().rstrip(".!?")
    action = next((key for index, key in enumerate(allowed, start=1)
                   if choice in (str(index), content["actions"][key].casefold())), None)
    if action is None:
        return None
    if action == "inspect":
        progress["stage"] = "reviewed"
        return {"narrative": content["inspection"], "minutes": 45}
    if action == "measure":
        dice = check_measurement()
        progress["measurement"] = dice["success"]
        outcome = "success" if dice["success"] else "failure"
        return {"narrative": content["measurement"][outcome], "minutes": 60, "dice_results": dice}
    if action in content["routes"]:
        progress.update(stage="scheduled", route=action)
        if "opened_minute" in progress:
            progress["participation"] = "declined" if action == "decline" else "helped"
        route = content["routes"][action]
        decision = route.get("early_decision", route["decision"]) if progress.get("measurement") else route["decision"]
        return {"narrative": decision, "minutes": 15}

    route = content["routes"][progress["route"]]
    if action == "dispatch":
        progress["stage"] = "in_transit"
        narration = (f"В доках закрывают ведомость. Годных модулей в рейсе — "
                     f"{route['delivered']}. TerraLogistics подтверждает отправление к Луне.")
        return {"narrative": narration, "minutes": dispatch_days(progress, route) * MINUTES_PER_DAY}

    progress["stage"] = "arrived"
    arrival = route.get("early_arrival", route["arrival"]) if progress.get("measurement") else route["arrival"]
    return {"narrative": arrival, "minutes": content["voyage_days"] * MINUTES_PER_DAY}

def update_timetable(progress, content, minute):
    """Advance this single shipment from its absolute campaign deadlines."""
    if progress["stage"] == "arrived":
        return False
    elapsed = minute - progress["opened_minute"]
    if progress["route"] is None:
        if elapsed < MINUTES_PER_DAY:
            return False
        # The workshop takes over when the first booking closes.
        progress.update(route="decline", participation="unanswered", stage="scheduled")
    route = content["routes"][progress["route"]]
    departure = dispatch_days(progress, route) * MINUTES_PER_DAY
    if elapsed < departure:
        return False
    if elapsed < departure + content["voyage_days"] * MINUTES_PER_DAY:
        progress["stage"] = "in_transit"
        return False
    progress["stage"] = "arrived"
    return True
