"""Street population, lifepath and navigation regressions through the playable endpoints."""

from collections import Counter
import random

import pytest

from src.systems import citylife
from tests.test_corridor import game, begin, play, reload, NEXT
from tests.test_season import start
from tests.test_neighborhood import move


def street(game):
    return game[1].get("/api/state").get_json()["citylife"]


def select(game, op):
    return next(x for x in street(game)["actions"] if x["op"] == op)


def enter(game, number):
    return play(game, street(game)["rooms"][number]["label"])["citylife"]


def choose(game, op):
    return play(game, select(game, op)["label"], False)["citylife"]


def test_whole_directory_and_populations(game):
    begin(game, "home")
    e = game[0].engine
    original = e.state
    names = set()
    addresses = set()
    attitudes = Counter()
    rng = random.getstate()
    assert len(e.streets) == 40
    for geo, zone in e.streets.items():
        assert e.galaxy_map.get_district(*geo)
        rooms = {
            r["name"]
            for r in e.galaxy_map.list_establishments(*geo)
            if r.get("citylife")
        }
        assert len(rooms) == 8
        addresses.update([(*geo, r) for r in rooms])
        for i in range(4):
            for j in range(4):
                npc = citylife.citizen(original, zone, i, j)
                names.add(npc["name"])
                attitudes[npc["personality"]] += 1
                assert npc["motive"] and npc["speech_info"]["style"]
                assert npc == citylife.citizen(original, zone, i, j)
    assert len(names) == 640 and len(addresses) == 320
    assert len(attitudes) == 8 and random.getstate() == rng
    assert not original.npc_registry.npcs
    assert not names.intersection(
        p["name"] for p in e.kb.get_file("corridor_2387.json")["people"].values()
    )
    for planet, info in e.galaxy_map.map.items():
        assert set(info["routes"]) <= set(e.galaxy_map.map)


def test_custom_character_and_all_presets(game):
    api, client, _, _ = game
    d = client.get("/api/creation-data").get_json()
    for key, count in (
        ("origins", 84),
        ("formative_years", 67),
        ("specializations", 55),
    ):
        assert len(d[key]) == len({x["id"] for x in d[key]}) == count
    for p in d["presets"]:
        char = client.post(
            "/api/character/create", json={"preset_id": p["id"]}
        ).get_json()
        assert (
            char["origin_name"]
            and char["formative_years_name"]
            and char["specialization_name"]
        )
        assert char["skills"] == p["final_stats"]["skills"]
    char = client.post(
        "/api/character/create",
        json={
            "origin": "ORIGIN_LUNA_ARC",
            "formative_years": "FY_ACCESS_ROUTE",
            "specialization": "SPEC_LIFT",
        },
    ).get_json()
    assert api.engine.state.current_location["planet"] == "Луна"
    assert char["skills"]["engineering"] == 4
    client.post("/api/game/start", json={"episode": "season450/home", "name": "Сора"})
    room = street(game)["rooms"][0]
    assert room["rank"] == 4 and room["match"] == [
        "Разметка доступных путей",
        "Механик подъёмников",
    ]
    enter(game, 0)
    choose(game, "talk")
    choose(game, "take")
    assert api.engine.state.citylife["task"]["duration"] == 50


def test_shift_task_payment_and_repeated_meeting(game):
    api, client, model, _ = game
    start(game)
    assert not street(game)["people"]
    view = enter(game, 0)
    name = select(game, "talk")["who"]
    assert len(view["people"]) == 2
    choose(game, "talk")
    choose(game, "take")
    assert reload(game)["citylife"] == street(game)
    npc = api.engine.state.npc_registry.npcs[name]
    assert npc["trust"] == 1
    assert not any(a["op"] == "finish" for a in street(game)["actions"])
    enter(game, 1)
    action = select(game, "finish")["label"]
    pay = api.engine.state.citylife["task"]["pay"]
    play(game, action)
    assert api.engine.state.character["credits"] == 450 + pay
    assert api.engine.state.corridor["season"]["income"] == pay
    assert client.post("/api/action", json={"action": action}).get_json().get("error")
    assert npc["completed"] == 1 and npc["trust"] == 2
    assert api.engine.state.character["credits"] == 450 + pay
    api.engine._advance_time(1440)
    assert name in str(street(game)["people"])
    talk = next(a for a in street(game)["actions"] if a["who"] == name)
    play(game, talk["label"])
    assert npc["motive"].lower() in street(game)["notice"]
    reload(game)
    assert api.engine.state.npc_registry.npcs[name]["memory"] == npc["memory"]
    model.generate.assert_not_called()


def test_freeplay_travel_shift_and_broken_promise(game):
    api, client, model, _ = game
    model.generate.return_value = "Утро."
    client.post("/api/character/create", json={"origin": "ORIGIN_EARTH_SLUMS"})
    client.post("/api/game/start", json={"name": "Ира"})
    loc = move(game, planet="Церера")
    assert loc["planet"] == "Пояс астероидов" and loc["city"] == "Станция Церера-Прайм"
    room = street(game)["rooms"][0]
    assert (
        client.post("/api/map/move", json={"place": room["address"]}).status_code == 409
    )
    enter(game, 0)
    name = select(game, "talk")["who"]
    choose(game, "talk")
    choose(game, "take")
    saved = street(game)
    assert reload(game)["citylife"] == saved
    move(game, planet="Земля")
    assert not street(game)["task"]
    npc = api.engine.state.npc_registry.npcs[name]
    assert npc["trust"] == 0 and npc["miss"] in street(game)["notice"]
    move(game, district="Восточная гавань")
    assert len(street(game)["rooms"]) == 8


def test_visibility_and_no_guessed_commands(game):
    api, client, model, _ = game
    begin(game, "city")
    enter(game, 0)
    here = select(game, "talk")
    enter(game, 1)
    other = select(game, "talk")
    assert (
        client.post("/api/action", json={"action": here["label"]})
        .get_json()
        .get("error")
    )
    play(game, "Кто здесь?", False)
    prompt = model.generate.call_args.kwargs["system_prompt"]
    assert other["who"] in prompt and here["who"] not in prompt
    assert "citylife_2387.json" not in prompt
    assert not api.engine.state.npc_registry.npcs
    api.engine._advance_time(480)
    assert here["who"] in str(street(game)["people"]) and other["who"] not in str(
        street(game)["people"]
    )
    assert reload(game)["citylife"] == street(game)


def test_referral_tracks_actual_shift_and_is_consumed_once(game):
    api, client, model, _ = game
    begin(game, "tech")
    enter(game, 0)
    choose(game, "talk")
    choose(game, "take")
    enter(game, 1)
    completed = choose(game, "finish")
    assert len(completed["referrals"]) == 1
    ref = next(iter(api.engine.state.citylife["referrals"].values()))
    assert ref["name"] not in api.engine.state.npc_registry.npcs
    reload(game)
    api.engine._advance_time(480)
    assert street(game)["referrals"] != completed["referrals"]
    destination = next(
        i
        for i, r in enumerate(street(game)["rooms"])
        if r["address"] in street(game)["referrals"][0]
    )
    enter(game, destination)
    label = next(a["label"] for a in street(game)["actions"] if a["who"] == ref["name"])
    play(game, label)
    assert not street(game)["referrals"]
    assert api.engine.state.npc_registry.npcs[ref["name"]]["trust"] == 2
    assert client.post("/api/action", json={"action": label}).get_json().get("error")
    model.generate.assert_not_called()


def test_every_street_is_reachable_from_the_game_map(game):
    api, client, model, _ = game
    begin(game, "home")
    visited = set()
    for planet, city, district in api.engine.streets:
        loc = api.engine.state.current_location
        if planet != loc["planet"]:
            loc = move(game, planet=planet)
        if city != loc["city"]:
            loc = move(game, city=city)
        if district != loc["district"]:
            loc = move(game, district=district)
        assert tuple(loc[k] for k in citylife.GEO) == (planet, city, district)
        for room in street(game)["rooms"]:
            result = play(game, room["label"])
            assert result["location"]["place"] == room["address"]
            assert sum(r["current"] for r in result["citylife"]["rooms"]) == 1
            visited.add((planet, city, district, room["address"]))
    assert len(visited) == 320
    assert reload(game)["citylife"] == street(game)
    model.generate.assert_not_called()
