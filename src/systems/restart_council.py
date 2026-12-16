"""A local petition can ask, but cannot grant itself money or cargo authority."""

from . import citylife, solar_restart

PREFIX = "Совет Белого Сада · "
WINDOW = 180 * 1440
MINUTES = 30


def options(e):
    s = e.state
    m = s.solar_exchange
    if not m or s.phase != "playing" or e.combat_engine.in_combat:
        return []
    c = m.get(solar_restart.KEY, {}).get("contract")
    if not c or not c.get("last_deferred") or not c["remaining"] or c.get("petition"):
        return []
    if not m["cfg"][solar_restart.KEY].get("protect_working_cash"):
        return []
    terms = c["last_deferred"]
    if not terms["minute"] <= e._campaign_minute() < terms["minute"] + WINDOW:
        return []
    # The debtor's assembly accepts a petition only with a resident sponsor
    # whom the hero actually knows. Residency, wealth and origin alone confer no vote.
    profile = s.character
    if profile.get("age",30) < 18:
        return []
    geo = tuple(s.current_location.get(k) for k in citylife.GEO)
    zone = e.streets.get(geo)
    if not zone or zone["key"] != m["cfg"]["districts"]["mars"]:
        return []
    if not any(n.get("resident","").rsplit("-",2)[0] == zone["key"]
               and n.get("trust",0) >= 2 and not n.get("grudge")
               for n in s.npc_registry.npcs.values()):
        return []
    if e._campaign_minute() + MINUTES >= terms["minute"] + WINDOW:
        return []
    return [{"title":"Подать петицию: оставить кассу на два урожая при ближайшем расчёте",
             "action": PREFIX + terms["ref"]}]


def route(e, action):
    if not action.startswith(PREFIX):
        return None
    match = next((a for a in options(e) if a["action"] == action), None)
    if match is None:
        return {"error":"Нет открытого разбора или поручителя в Белом Саду.",
                "game_state": e._get_client_state()}
    s = e.state
    c = s.solar_exchange[solar_restart.KEY]["contract"]
    now = e._campaign_minute()
    c["petition"] = {"status":"filed", "from":c["last_deferred"]["ref"], "at":now + MINUTES,
                     "expires":now + MINUTES + WINDOW}
    s.conversation_history.append({"role":"user","content":match["title"]})
    return e._finish_timed_action(match["title"],
        "Совет принял петицию к рассмотрению. До следующего расчёта ничего не меняется; долг не списан.", MINUTES)
