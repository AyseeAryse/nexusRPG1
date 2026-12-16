"""One existing municipal shift can be performed by a qualified local hero."""
from . import economic_ledger as ledger

KEY = "civic_shift"
PREFIX = "Районная смена · "
WALLET = "hero:wallet"
DAY = 1440
GEO = ("planet", "city", "district")


def view(e):
    from .households import BLOCK

    s, loc = e.state, e.state.current_location
    policy = s.economic_scale.get("regional_work", {}).get(KEY)
    if not policy or s.phase != "playing" or e.combat_engine.in_combat or loc.get("city") != policy["city"]:
        return None
    book = s.citylife.get("regional_work", {})
    planet = loc.get("planet")
    receipt = book.get("player_receipt", {}).get(planet)
    response = {"offer": [], "receipt": receipt, "submitted": False}
    award = book.get("live", {}).get(planet)
    zone = e.streets.get(tuple(loc.get(k) for k in GEO))
    if not award or not zone or award["zone"] != zone["key"] or zone["key"] != policy["zone"]:
        return response if receipt else None
    minutes = policy["minutes"]
    end = (s.citylife["epoch"] + award["due"] * BLOCK) * DAY + 480
    now = e._campaign_minute()
    response.update(minute_limit=end,
                    minutes=minutes,
                    wage=award["unit"],
                    submitted="player_work" in award)
    if response["submitted"] or now + minutes >= end:
        return response
    char = s.character
    for key in award["slots"]:
        idx = int(key)
        site = zone["sites"][idx]
        rooms = [r["address"] for r in site["rooms"]]
        here = loc.get("place") in rooms
        trained = char.get("age", 0) >= 18 and char.get("skills", {}).get(site["skill"], 0) >= policy["min_skill"]
        row = {"site":site["name"], "address":rooms[0], "qualified":trained, "here":here}
        if trained and here:
            row["action"] = f"{PREFIX}{award['ref']}:{idx}"
        elif trained:
            row["move"] = f"Город · Зайти · {rooms[0]}"
        response["offer"].append(row)
    return response


def route(e, action):
    if not action.startswith(PREFIX):
        return None
    data = view(e)
    offer = next((r for r in (data or {}).get("offer", ()) if r.get("action") == action), None)
    if not offer:
        return {"error":"Смена недоступна: проверь рабочее место, квалификацию и срок расчёта.",
                "game_state":e._get_client_state()}
    s = e.state
    award = s.citylife["regional_work"]["live"][s.current_location["planet"]]
    now = e._campaign_minute()
    idx = action.rsplit(":", 1)[1]  # exact server-computed action already verified above
    award["player_work"] = {"site":idx, "finish":now + data["minutes"], "deadline":data["minute_limit"]}
    s.conversation_history.append({"role":"user","content":"Выполнить районную смену"})
    return e._finish_timed_action("Выполнить районную смену",
        "Работа внесена в ведомость. Оплата только после приёмки при районном расчёте.",
        data["minutes"])


def settle(s, award, work, planet, minute, escrow, book):
    claim = award.get("player_work")
    if not claim or not s.economic_scale.get("regional_work", {}).get(KEY):
        return None
    i = int(claim["site"])
    if 0 <= i < len(work) and claim["finish"] < claim["deadline"] == minute and work[i] > 0:
        ref = award["ref"]
        ledger.transfer(s.economic_ledger, ref + ":player", escrow, WALLET,
                        award["unit"], minute, "Оплачена принятая районная смена героя", ref,
                        recipient_wallet=s.character)
        paid = award["unit"]
    else:
        paid = 0
    book.setdefault("player_receipt", {})[planet] = {"block":award["due"], "paid":paid,
                                                       "status":"accepted" if paid else "unneeded"}
    return i if paid else None


def note(data):
    if data is None:
        return []
    message = []
    if data.get("submitted"):
        message.append("Твоя районная смена записана. Оплата не подтверждена до районного расчёта.")
    if (receipt := data.get("receipt")):
        if receipt["paid"]:
            message.append(f"Прошлый расчёт твоей смены: принято и выплачено {receipt['paid']} ₡.")
        else:
            message.append("Прошлый расчёт: смена не понадобилась. Выплаты не было.")
    if any(row.get("action") for row in data["offer"]):
        message.append("В рабочем помещении можно выполнить одну уже зарезервированную смену. "
                       "Это не право распоряжаться сметой.")
    return message
