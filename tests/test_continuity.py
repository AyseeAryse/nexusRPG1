"""Player career, regional demand, friends and model boundaries through the game API."""

import json
from copy import deepcopy

import pytest

from src.systems import citylife, corridor, households, season
from tests import test_corridor
from tests.test_citylife import choose, enter, select, street
from tests.test_corridor import begin, play, reload
from tests.test_households import refused
from tests.test_neighborhood import move
from tests.test_season import start

game = test_corridor.game


def options(game, op):
    return [a for a in street(game)["life"]["actions"] if a["op"] == op]


def do(game, op):
    return play(game, options(game, op)[0]["label"])["citylife"]


def meet(game):
    enter(game, 0)
    name = select(game, "talk")["who"]
    choose(game, "talk")
    return name


def hire(game):
    name = meet(game)
    past = options(game, "past")[0]["label"]
    do(game, "past")
    refused(game, past)
    assert name in str(street(game)["life"]["contacts"])
    do(game, "hire")
    return name


def test_career_replay_and_season_wage_lock(game):
    api, _, model, _ = game
    start(game)
    assert not street(game)["life"]["contacts"]
    hire(game)
    early = options(game, "shift")[0]
    s = api.engine.state.corridor["season"]
    do(game, "shift")
    refused(game, early["label"])
    assert api.engine.state.character["credits"] == 450 + early["pay"]
    assert s["income"] == early["pay"] and s["worked"] == s["shifts"] == 1
    assert api.engine.state.citylife["districts"]["ind"]["firms"][0]["jobs"] == 1
    for n in range(2, 9):
        do(game, "morning")
        result = do(game, "shift")
        if n in (3, 8):
            assert "Повышение" in result["notice"]
            assert reload(game)["citylife"] == result
    assert "наставник" in result["life"]["job"]
    assert api.engine.state.character["xp"] == 320
    assert api.engine.state.corridor["season"]["shifts"] == 8
    assert not do(game, "resign")["life"]["job"]
    assert not options(game, "shift")
    model.generate.assert_not_called()


def test_season_first_and_old_save(game):
    start(game)
    play(game, corridor.PREFIX + season.WORK)
    reload(game)
    hire(game)
    assert not options(game, "shift")
    do(game, "morning")
    assert options(game, "shift")
    enter(game, 2)
    assert not options(game, "shift")
    do(game, "resign")
    hire_other = meet(game)
    assert hire_other
    assert not options(game, "past")  # only one selected biography row


def test_friend_can_cover_once_but_no_automatic_rehire(game):
    begin(game, "home")
    name = hire(game)
    choose(game, "take")
    enter(game, 1)
    choose(game, "finish")
    enter(game, 0)
    do(game, "friend")
    cover = options(game, "cover")[0]["label"]
    do(game, "cover")
    refused(game, cover)
    assert "дружба" in str(reload(game)["citylife"]["life"]["contacts"])
    api = game[0]
    api.engine._advance_time(7 * 1440)
    assert "До расторжения 1" in street(game)["life"]["job"]
    api.engine._advance_time(1440)
    life = reload(game)["citylife"]["life"]
    assert not life["job"] and "пропуски" in life["diary"][-1]
    assert name in str(life["contacts"])
    assert not options(game, "cover")


def test_grudge_and_repair_change_access_and_prompt(game):
    api, _, model, _ = game
    begin(game, "home")
    name = hire(game)
    choose(game, "take")
    assert street(game)["community"]["homes"]
    api.engine._advance_time(2880)
    assert "ссора" in str(reload(game)["citylife"]["life"]["contacts"])
    choose(game, "talk")
    assert not street(game)["community"]["homes"] and not options(game, "friend")
    assert not any(
        a["who"] == name and a["op"] == "take" for a in street(game)["actions"]
    )
    cash = api.engine.state.character["credits"]
    do(game, "reconcile")
    assert api.engine.state.character["credits"] == cash
    assert street(game)["community"]["homes"]
    for _ in range(17):
        play(game, "Стою у окна.", False)
    reload(game)
    play(game, "Стою у окна.", False)
    prompt = model.generate.call_args.kwargs["system_prompt"]
    assert "Ссора позади" in prompt and "До расторжения" in prompt
    assert "Личная память героя" in prompt and "общий дом в прошлом" in prompt


def test_lunar_contract_and_separation(game):
    begin(game, "home")
    move(game, planet="Луна")
    hire(game)
    before = deepcopy(game[0].engine.state.current_location)
    game[0].engine._advance_time(1440 * 6)
    saved = reload(game)
    assert saved["location"] == before
    assert "право жить в колонии" in saved["citylife"]["notice"]


def test_regions_react_to_votes_and_overload(game):
    begin(game, "home")
    e = game[0].engine
    e._advance_time(5 * 1440)
    assert set(e.state.citylife["regions"]) == {
        zone["planet"] for zone in e.streets.values()
    }
    assert reload(game)["citylife"]["life"]["report"].startswith("Сводка · Земля")
    e = game[0].engine
    key = tuple(e.state.current_location[k] for k in citylife.GEO)
    district = e.streets[key]
    for zone in e.streets.values():
        area = households.district(e.state, zone)
        area["measure"] = 0
        for firm in area["firms"]:
            firm["queue"] = 0
    firms = households.district(e.state, district)["firms"]
    for firm in firms:
        firm["queue"] = 8
    households.regional_orders(e.state, e.streets, 2)
    assert "Срочная разгрузка" in street(game)["life"]["report"]
    assert households.bonus(e.state, district, 0) == 30
    for firm in firms:
        firm["queue"] = 4
    households.regional_orders(e.state, e.streets, 3)
    assert households.bonus(e.state, district, 0) == 0
    for zone in e.streets.values():
        households.district(e.state, zone)["measure"] = 1
    households.regional_orders(e.state, e.streets, 4)
    assert households.bonus(e.state, district, 0) == 15


@pytest.mark.parametrize("stream", [True, False])
def test_freeplay_rejects_model_writes_even_across_chunks(game, stream):
    api, client, model, _ = game
    client.post("/api/character/create", json={"origin": "ORIGIN_EARTH_SLUMS"})
    model.generate.return_value = "Утро."
    client.post("/api/game/start", json={"name": "Ира"})
    e = api.engine
    before = deepcopy(e.state.to_dict())
    clock = e._campaign_minute()
    reply = 'Слышен шум.[STATE]{"credits_change":999,"location":{"planet":"Марс"},"xp_gained":100,"time_minutes":50000,"add_items":[{"name":"Выдумка"}],"npc_met":"Чужой"}[/STATE]'
    if stream:
        model.generate_stream.return_value = iter(reply)
        resp = client.post(
            "/api/action/stream", json={"action": "Стою у окна."}, buffered=True
        )
        events = [
            json.loads(l[6:])
            for l in resp.get_data(as_text=True).splitlines()
            if l.startswith("data: ")
        ]
        assert events[-1]["type"] == "done"
        assert (
            "".join(a["data"] for a in events if a["type"] == "token") == "Слышен шум."
        )
    else:
        model.generate.return_value = reply
        play(game, "Стою у окна.", False)
    after = e.state.to_dict()
    for k in ("credits", "xp"):
        assert before["character"][k] == after["character"][k]
    assert e._campaign_minute() - clock == 10
    assert before["inventory"] == after["inventory"]
    assert before["current_location"] == after["current_location"]
    assert "Чужой" not in e.state.npc_registry.npcs
    assert reload(game)["location"] == before["current_location"]


def test_career_experience_matches_visible_progress(game):
    begin(game, "tech")
    hire(game)
    for i in range(25):
        if i:
            do(game, "morning")
        do(game, "shift")
    char = reload(game)["character"]
    assert (char["level"], char["xp"], char["xp_next"]) == (2, 0, 1500)
    assert game[0].engine.state.character["unspent_skill_points"] > 0


def test_map_rejects_unknown_combination_before_moving(game):
    begin(game, "home")
    hire(game)
    client = game[1]
    before = client.get("/api/state").get_json()
    for dest in (
        {"city": "ХХХ"},
        {"district": "Порт"},
        {"planet": "Марс", "city": "Нью-Токио"},
        {"district": []},
    ):
        assert client.post("/api/map/move", json=dest).status_code == 400
        assert client.get("/api/state").get_json() == before


@pytest.mark.parametrize("op", ["queue", "premium", "skip"])
def test_work_dilemma_and_automatic_resolution(game, op):
    from src.content.work_cases import CASES

    start(game)
    hire(game)
    do(game, "shift")
    do(game, "morning")
    assert "витрину" in do(game, "shift")["life"]["case"]
    before = reload(game)
    e = game[0].engine
    assert set(CASES) == {
        site["name"] for z in e.streets.values() for site in z["sites"]
    }
    firm = e.state.citylife["districts"]["ind"]["firms"][0]
    command = options(game, "premium")[0]["label"]
    if op == "skip":
        firm["queue"] = 5
        e._advance_time(2880)
    else:
        do(game, op)
    refused(game, command)
    assert firm["jobs"] == (2 if op == "premium" else 3)
    assert firm["lost"] == int(op == "premium")
    after = reload(game)
    assert "case" not in after["citylife"]["life"]
    log = after["citylife"]["life"]["diary"][-1]
    assert ("Сводка смены" if op == "skip" else "Твоё решение") in log
    assert ("Вывеска" if op == "premium" else "За один обход") in log
    if op != "skip":
        assert after["character"]["credits"] - before["character"][
            "credits"
        ] == 60 * int(op == "premium")


def test_freeplay_public_place_is_an_engine_move(game):
    api, client, model, _ = game
    model.generate.return_value = "Утро."
    client.post("/api/character/create", json={"origin": "ORIGIN_EARTH_SLUMS"})
    client.post("/api/game/start", json={"name": "Аки"})
    move(game, district="Индустриальный коридор")
    before = api.engine._campaign_minute()
    addr = "Бар «Чёрная Луна»"
    assert move(game, place=addr)["place"] == addr
    for place in ("Чужое место", addr):
        assert client.post("/api/map/move", json={"place": place}).status_code in (
            400,
            409,
        )
    assert api.engine._campaign_minute() == before + 8
    assert reload(game)["location"]["place"] == addr
    play(game, "Смотрю в окно.", False)
    assert "Текущее место · " + addr in model.generate.call_args.kwargs["system_prompt"]
