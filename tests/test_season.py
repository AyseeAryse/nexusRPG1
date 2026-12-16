"""Season replay tests. Use real HTTP actions and saves with no model calls."""

import pytest
from src.systems import season, corridor
from tests.test_corridor import game, play, reload, NEXT, begin


def start(game, role="home", mode="season450", *, campaign_id=None):
    api, client, _, _ = game
    client.post("/api/character/create", json={"origin": "ORIGIN_EARTH_SLUMS"})
    if campaign_id is not None:
        api.engine.state.id = campaign_id
    initial = api.engine.state.character["credits"]
    response = client.post(
        "/api/game/start", json={"name": "Рэй", "episode": mode + "/" + role}
    )
    assert response.status_code == 200
    view = response.get_json()["game_state"]
    assert view["character"]["credits"] == (450 if mode == "season450" else initial)
    return view


def run_story(game, role, branch):
    view = start(game, role)
    while view["corridor"]["day"] <= 90:
        day = view["corridor"]["day"]
        current = view["corridor"]["season"]
        options = [a["label"] for a in current["actions"] if a["story"]]
        if current["card"] and branch is not None:
            assert len(options) == 2
            view = play(game, options[branch], stream=(day % 2 == 1))
            assert not view["corridor"]["season"]["card"]
        if day < 8:
            if day <= 4:
                view = play(game, corridor.PREFIX + season.WORK)
            view = play(game, NEXT)
        else:
            view = play(game, corridor.PREFIX + season.PLAN)
        if day in (26, 56, 86):
            assert reload(game)["corridor"] == view["corridor"]
    return view


@pytest.mark.parametrize("role", ["tech", "home", "city"])
@pytest.mark.parametrize("branch", [0, 1, None])
def test_branch(game, role, branch):
    v = run_story(game, role, branch)
    s = game[0].engine.state.corridor["season"]
    assert v["corridor"]["day"] == 91 and len(s["resolved"]) == 18
    assert len(s["flags"]) == (0 if branch is None else 18)
    assert len(s["months"]) == 3 and s["shifts"] == 55
    assert (
        s["opening"] + s["income"] - s["cost"] == v["character"]["credits"] - s["debt"]
    )
    assert s["bus"] == (branch == 0)
    assert s["parts"] == (160 if branch == 0 else 260 if branch == 1 else 380)
    assert ("согласовано" in s["council"]) == (branch == 0)
    assert ("36 мес." in s["residence"]) == (branch == 0)
    assert ("обмен" in s["luna"]) == (branch == 0)
    assert ("комисси" in s["luna"]) == (branch == 1)
    assert ("180 ₡" in s["luna"]) == (branch is None)
    print(
        "CASE",
        role,
        branch,
        s["income"],
        s["cost"],
        v["character"]["credits"],
        s["debt"],
        s["relation"],
    )
    assert reload(game)["corridor"]["season"] == v["corridor"]["season"]
    assert play(game, NEXT)["corridor"]["season"] == v["corridor"]["season"]
    game[2].generate.assert_not_called()


def test_no_automatic_billing_for_old_campaign(game):
    v = begin(game, "tech")
    assert "season" not in v["corridor"]
    money = v["character"]["credits"]
    reload(game)
    game[0].engine._advance_time(1000 * 1440)
    assert game[0].engine.state.character["credits"] == money
    assert "season" not in game[0].engine.state.corridor


def test_catchup(game):
    api = game[0]
    start(game)
    api.engine._advance_time(1000 * 1440)
    s = api.engine.state.corridor["season"]
    assert s["closed"] == 90 and len(s["months"]) == 3 and len(s["resolved"]) == 18
    assert s["debt"] == s["cost"] - 450 and s["debt"] > 0
    start(game)
    for _ in range(90):
        api.engine._advance_time(1440)
    assert api.engine.state.corridor["season"] == s
    api.engine.state.character["credits"] = s["debt"]
    v = play(game, corridor.PREFIX + season.PAY)
    assert v["character"]["credits"] == 0
    assert api.engine.state.corridor["season"]["debt"] == 0
    assert reload(game)["corridor"]["season"] == v["corridor"]["season"]


def test_shift_replay_and_cash(game):
    api, client, model, _ = game
    v = start(game, "tech", "season")
    pay = corridor.PREFIX + season.WORK
    old = v["character"]["credits"]
    after = play(game, pay)
    assert after["character"]["credits"] == old + 185
    assert (
        client.post(
            "/api/action",
            json={"action": pay, "corridor_revision": v["corridor"]["revision"]},
        ).status_code
        == 409
    )
    assert "error" in client.post("/api/action", json={"action": pay}).get_json()
    assert reload(game)["character"]["credits"] == old + 185
    play(game, "Пью чай.", False)
    prompt = model.generate.call_args.kwargs["system_prompt"]
    assert "Семь кассет" not in prompt and "На первой катушке" in prompt
    assert "Четвёртая подпись" not in prompt and "Кайра и номера" not in prompt
    assert api.engine.state.character["credits"] == old + 185


def test_eligibility_housing_and_budget():
    assert season.eligible([(-80, -38), (-40, -24)]) == (36, True)
    assert season.eligible([(-80, -39), (-40, -25)]) == (35, False)
    assert season.vote(3, False, False) and not season.vote(2, False, True)
    assert not season.vote(4, True, False)
    assert not season.vote(3, True, True)
    assert season.vote(4, True, True)
    assert "срок" in season.housing(89, False, False, 100)
    assert "10 ₡" in season.housing(90, False, False, 100)
    assert "приостановлено" in season.housing(90, False, True, 100)
    assert "Аварийный" in season.housing(90, False, True, 100, True)


def test_first_week_changes_later_pay_and_admission(game):
    api = game[0]
    start(game)
    play(game, "Район · Отработать подмену на мойке")
    assert play(game, corridor.PREFIX + season.WORK)["character"]["credits"] == 625
    api.engine._advance_time(5 * 1440)
    play(game, "Район · Собрать заявки до доков")
    api.engine._advance_time(10 * 1440)
    assert api.engine.state.corridor["season"]["bus"]
    assert (
        corridor.paths(
            api.engine.state.corridor, api.engine.kb.get_file(corridor.FILE), "stop"
        )["dock"][0]
        == 14
    )


def test_evening_class_has_five_distinct_sessions(game):
    api, client, _, _ = game
    start(game)
    s = api.engine.state.corridor["season"]
    api.engine._advance_time(30 * 1440)
    play(game, corridor.PREFIX + "Организовать открытый курс в столовой")
    api.engine._advance_time(30 * 1440)
    play(game, corridor.PREFIX + "Сохранить вечерние часы в Токио")
    api.engine._advance_time(5 * 1440)
    for _ in range(5):
        play(game, corridor.PREFIX + season.CLASS)
        assert (
            "error"
            in client.post(
                "/api/action", json={"action": corridor.PREFIX + season.CLASS}
            ).get_json()
        )
        play(game, corridor.PREFIX + season.WAIT)
    assert s["income"] == 900 and s["taught"] == list(range(14, 19))
    assert len([entry for entry in s["history"] if "За занятие" in entry]) == 5


def test_both_modes_and_plan_match_one_day_at_a_time(game):
    api = game[0]
    start(game, "home", "season")
    api.engine.state.character["credits"] = 1500000
    api.engine._advance_time(10 * 1440)
    play(game, corridor.PREFIX + season.PLAN)
    booked = api.engine.state.corridor["season"]
    assert booked["shifts"] == 3
    money = api.engine.state.character["credits"]
    start(game, "home", "season")
    api.engine.state.character["credits"] = 1500000
    api.engine._advance_time(10 * 1440)
    for i in range(5):
        if i < 3:
            play(game, corridor.PREFIX + season.WORK)
        play(game, NEXT)
    assert api.engine.state.character["credits"] == money
    assert api.engine.state.corridor["season"]["history"] == booked["history"]


def test_receipt_and_deadlines_survive_reload(game):
    api, client, _, _ = game
    start(game)
    api.engine._advance_time(10 * 1440)
    data = client.post(
        "/api/action/stream", json={"action": corridor.PREFIX + season.PLAN}
    ).get_json()
    assert "Прямой рейс снят" in data["narrative"]
    assert "+495" in data["narrative"] and "−160" in data["narrative"]
    reload(game)
    assert api.engine.state.conversation_history[-1]["content"] == data["narrative"]
