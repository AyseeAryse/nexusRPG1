"""The same district actions the browser sends must also work with no narrator."""

import pytest

from src.systems import corridor, neighborhood
from tests.test_corridor import begin, game, play, reload, NEXT
from tests.test_season import start


def local(game):
    return game[1].get("/api/state").get_json()["corridor"]["neighborhood"]


def move(game, **route):
    result = game[1].post("/api/map/move", json=route)
    assert result.status_code == 200, result.get_json()
    return result.get_json()["location"]


def option(game, op, key=None):
    return next(
        a
        for a in local(game)["actions"]
        if a["op"] == op and (not key or a["key"] == key)
    )


def perform(game, op, key=None):
    return play(game, option(game, op, key)["label"])


def visit(game, data, room):
    site = data["outposts"][room]
    loc = game[0].engine.state.current_location
    if site["planet"] != loc["planet"]:
        loc = move(game, planet=site["planet"])
    if site["city"] != loc["city"]:
        loc = move(game, city=site["city"])
    if site["district"] != loc["district"]:
        move(game, district=site["district"])
    perform(game, "visit", room)


@pytest.mark.parametrize(
    "key", "haru jun ken sae rin ito mina arun nao laila toma ada".split()
)
def test_personal_route_including_reload_and_single_payment(game, key):
    api, client, model, _ = game
    begin(game, "home")
    data = api.engine.kb.get_file(corridor.FILE)
    npc = data["people"][key]
    if npc["morning"] in data["rooms"]:
        perform(game, "walk", npc["morning"])
    else:
        visit(game, data, npc["morning"])
    view = perform(game, "accept", key)
    assert reload(game)["corridor"] == view["corridor"]
    state = api.engine.state
    net = state.corridor["network"]
    promised = net["promise"]["pay"]
    if npc["to"] in data["outposts"]:
        visit(game, data, npc["to"])
    action = option(game, "finish")["label"]
    before = state.character["credits"]
    play(game, action, False)
    assert state.character["credits"] == before + promised
    assert net["outcomes"] == {key: "done"} and net["promise"] is None
    assert client.post("/api/action", json={"action": action}).get_json().get("error")
    assert state.character["credits"] == before + promised
    reload(game)
    known = client.get("/api/npcs").get_json()["npcs"]
    contact = next(n for n in known if n["name"] == npc["name"])
    assert (
        contact["disposition"] == "дружелюбный"
        and npc["result"][:45] in contact["notes"][-1]
    )
    model.generate.assert_not_called()


def test_departure_expires_promise_and_local_view_is_filtered(game):
    api, client, model, _ = game
    begin(game, "city")
    perform(game, "accept", "ken")
    action = option(game, "finish")["label"]
    move(game, planet="Марс")
    assert "Тома Лин" in str(local(game)) and "Мина Сэки" not in str(local(game))
    assert not local(game)["task"]
    state = api.engine.state
    assert state.corridor["network"]["outcomes"] == {"ken": "missed"}
    assert client.post("/api/action", json={"action": action}).get_json().get("error")
    play(game, "Смотрю на расписание", False)
    prompt = model.generate.call_args.kwargs["system_prompt"]
    assert "Тома Лин" in prompt and "Лейла Ким" not in prompt
    assert "Мина Сэки" not in prompt and "Ада Сен" not in prompt
    assert state.npc_registry.npcs["Кэн Эндо"]["disposition"] == "настороженный"


def test_market_geo_and_guard(game):
    api, client, model, _ = game
    start(game)
    loc = move(game, planet="Луна")
    assert loc["district"] == "Старая дуга"
    assert "Земли" in api.engine.galaxy_map.get_planet("Луна")["governance"]
    assert client.post("/api/map/move", json={"place": "Склад"}).status_code == 409
    assert not any(a["key"] == "stores" for a in local(game)["actions"])
    move(game, district="Перемычка")
    perform(game, "visit", "stores")
    net = api.engine.state.corridor["network"]
    old = net["stock"]["Луна"]["parts"]
    price = neighborhood.rate(net["stock"]["Луна"], "parts")
    perform(game, "stock", "parts")
    assert net["stock"]["Луна"]["parts"] == old + 2
    assert api.engine.state.character["credits"] == 450 - price
    assert not any(a["op"] == "stock" for a in local(game)["actions"])
    assert reload(game)["corridor"]["neighborhood"] == local(game)
    assert "Мина Сэки" not in str(local(game)["people"])
    model.generate.assert_not_called()


def test_shift_origin_no_retroactivity_and_daily_equivalence(game):
    api = game[0]
    begin(game, "home")
    perform(game, "walk", "hall")
    perform(game, "accept", "haru")
    minutes = option(game, "finish")["minutes"]
    api.engine.state.character["origin"] = "ORIGIN_ACADEMIC"
    assert option(game, "finish")["minutes"] == minutes + 25
    perform(game, "wait")
    assert "Двор с крышей" in str(local(game)["people"])
    play(game, NEXT)
    play(game, NEXT)
    assert not local(game)["task"]
    del api.engine.state.corridor["network"]
    reload(game)
    assert api.engine.state.corridor["network"]["closed"] == 2
    for _ in range(15):
        api.engine._advance_time(1440)
    result = api.engine.state.corridor["network"]
    assert any(result["relief"].values())
    api.engine.load_game("week")
    api.engine._advance_time(1440 * 15)
    assert api.engine.state.corridor["network"] == result


def test_school_decision_affects_the_evening_roster(game):
    start(game)
    state = game[0].engine.state
    season = state.corridor["season"]
    game[0].engine._advance_time(35 * 1440 + 480)
    assert season["closed"] == 35
    assert "Саэ Мори" not in str(local(game)["people"])
    season["flags"].append("diner")
    assert any(
        "Саэ Мори" in line and "Длинный стол" in line for line in local(game)["people"]
    )
