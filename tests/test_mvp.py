"""Browser API acceptance: one delayed shipment, three roles and an idle control."""

from copy import deepcopy

import pytest

from src.systems import mvp
from tests.test_corridor import game, play, reload


def begin(game, role):
    client = game[1]
    assert client.post("/api/character/create", json={"origin": "ORIGIN_EARTH_SLUMS"}).status_code == 200
    start = client.post("/api/game/start", json={"name": "Аки", "episode": f"mvp/{role}"})
    assert start.status_code == 200
    view = start.get_json()["game_state"]
    assert view["character"]["credits"] == 450 and view["mvp"]["day"] == 1
    assert view["critical_shipment"] is None
    return view


def action(view, title):
    return next(a["label"] for a in view["mvp"]["actions"] if a["title"] == title)


def response(game, text, stream=False):
    r = game[1].post("/api/action/stream" if stream else "/api/action", json={"action": text})
    assert r.status_code == 200
    return r.get_json()


@pytest.mark.parametrize(
    "role,route,expected", [
        ("home", "help", (6, 6, 2, 2, 0, False, "helped")),
        ("tech", "help", (6, 6, 1, 0, 2, False, "helped")),
        ("city", "help", (4, 6, 1, 0, 0, False, "helped")),
        ("home", "pass", (6, 5, 0, 0, 0, True, "pass")),
        ("home", "idle", (6, 5, 0, 0, 0, True, "missed")),
    ],
)
def test_role_outcomes_persist_through_30_days(game, role, route, expected):
    view = begin(game, role)
    e = game[0].engine
    if route != "idle":
        view = play(game, action(view, mvp.READ))
        assert mvp.ROLES[role]["source"] in view["mvp"]["source"]
    view = play(game, action(view, mvp.WAIT))
    assert view["mvp"]["day"] == 2
    if route != "idle":
        verb = mvp.ROLES[role]["verb"] if route == "help" else mvp.PASS
        before = game[0].engine._campaign_minute()
        proposed = response(game, "Хочу " + verb)
        ticket = action(view, verb)
        assert proposed["proposals"] == [ticket]
        assert game[0].engine._campaign_minute() == before
        # Both endpoints use the same action and the same role/cost check.
        view = play(game, ticket if role == "home" else verb, stream=role != "city")
        delta = (-25 if role == "home" else 45 if role == "tech" else 0) if route == "help" else 0
        assert view["character"]["credits"] == 450 - 32 + delta
        state = game[0].engine.state
        if role == "home" and route == "help":
            assert sorted(x["filter_credit"] for x in state.citylife["districts"]["ind"]["homes"] if "filter_credit" in x) == [15, 15]
            assert state.corridor["trust"]["house"] == 2
        assert "error" in response(game, ticket)
        assert reload(game)["mvp"] == view["mvp"]
        assert "error" in response(game, verb, stream=True)
    view = reload(game)
    view = play(game, action(view, mvp.WAIT))
    assert view["mvp"]["day"] == 3
    if route != "idle":
        view = play(game, action(view, mvp.FOLLOW))
    while view["mvp"]["day"] <= 30:
        view = play(game, action(view, mvp.WAIT))
    keys = "arrival_day filters trust households_helped repairs emergency decision".split()
    assert tuple(view["mvp"]["month"][k] for k in keys) == expected
    assert not any("filter_credit" in x for x in game[0].engine.state.citylife["districts"]["ind"]["homes"])
    assert reload(game)["mvp"] == view["mvp"]
    e = game[0].engine
    s = e.state.corridor["season"]
    assert s["opening"] + s["income"] - s["cost"] == e.state.character["credits"] - s["debt"]
    game[2].generate.assert_not_called()


def test_denial_and_model_failure_do_not_change_mvp_state(game):
    view = begin(game, "home")
    api, client, model, _ = game
    before = deepcopy(api.engine.state.corridor["mvp"])
    minute = api.engine._campaign_minute()
    assert "error" in response(game, mvp.ROLES["city"]["verb"])
    assert "error" in response(game, mvp.ROLES["home"]["verb"])
    model.generate.return_value = "[ОШИБКА] Модель недоступна"
    assert "error" in response(game, "Стою у окна.")
    assert api.engine._campaign_minute() == minute
    assert api.engine.state.corridor["mvp"] == before
    api.engine._last_quest_gen_h = -1000000000
    model.generate.return_value = 'Дождь.[STATE]{"credits_change":99999,"time_minutes":5000}[/STATE]'
    after = response(game, "Стою у окна.")
    assert after["game_state"]["character"]["credits"] == 450
    assert after["game_state"]["active_quests"] == 0
    assert api.engine._campaign_minute() == minute + 10
    assert api.engine.state.corridor["mvp"] == before
    assert "Наряд смены" not in model.generate.call_args.kwargs["system_prompt"]
    assert model.generate.call_args.kwargs["max_tokens"] == 96
    assert play(game, action(view, mvp.READ))["mvp"]["source"]


def test_token_and_typed_action_have_identical_state(game):
    first = begin(game, "tech")
    play(game, action(first, mvp.READ), stream=False)
    state = deepcopy(game[0].engine.state.corridor["mvp"])
    minute = game[0].engine._campaign_minute()
    history = deepcopy(game[0].engine.state.conversation_history)
    begin(game, "tech")
    view = play(game, mvp.READ, stream=True)
    assert view["mvp"]["source"]
    assert game[0].engine.state.corridor["mvp"] == state
    assert game[0].engine._campaign_minute() == minute
    assert game[0].engine.state.conversation_history == history


def test_mvp_playtest_entry_and_preserves_original_modes(game):
    html = game[1].get("/").get_data(as_text=True)
    assert 'id="start-mvp"' in html
    assert game[1].get("/static/js/orbit.js").status_code == 200
    from tests.test_corridor import begin as original
    assert original(game, "tech")["mvp"] is None


def test_deadline_and_cash_are_checked_before_side_effects(game):
    view = begin(game, "home")
    view = play(game, action(view, mvp.READ))
    view = play(game, action(view, mvp.WAIT))
    e = game[0].engine
    deadline = e.state.corridor["mvp"]["start"] + 3 * mvp.DAY
    e._advance_time(deadline - e._campaign_minute() - 10)
    before = e._campaign_minute()
    assert "error" in response(game, mvp.ROLES["home"]["verb"])
    assert e._campaign_minute() == before and not e.state.corridor["mvp"]["decision"]
    begin(game, "home")
    play(game, mvp.READ)
    play(game, mvp.WAIT)
    e.state.character["credits"] = 24
    assert "error" in response(game, mvp.ROLES["home"]["verb"], stream=True)
    assert e.state.character["credits"] == 24 and not e.state.corridor["mvp"]["decision"]
