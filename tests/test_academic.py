"""One opening, three outcomes from one saved state, without a model."""

import pytest

from src.systems import academic
from tests.test_corridor import game  # noqa: F401


def launch(game):
    _, client, _, _ = game
    client.post("/api/character/create", json={"origin": "ORIGIN_EARTH_SLUMS", "formative_years": "FY_GIFTED_PROGRAM"})
    resp = client.post("/api/game/start", json={"name": "Аки", "episode": academic.EPISODE})
    assert resp.status_code == 200
    assert "комиссия" in resp.get_json()["narrative"]
    return resp.get_json()["game_state"]


def case(game):
    return game[1].get("/api/state").get_json()["academic_case"]


def choose(game, op, stream=True):
    action = next(a["action"] for a in case(game)["actions"] if a["op"] == op)
    resp = game[1].post("/api/action/stream" if stream else "/api/action", json={"action": action})
    assert "error" not in resp.get_json()
    return action


def test_three_paths_from_same_save(game):
    api, client, model, paths = game
    start = launch(game)
    old = api.engine._campaign_minute()
    assert start["academic_case"]["minutes_left"] == 60
    assert start["academic_case"]["evidence"] is None
    assert client.post("/api/save", json={"slot_name":"academic"}).get_json()["success"]

    def load():
        api.engine = type(api.engine)(**paths)
        assert client.post("/api/load", json={"slot_name":"academic"}).get_json()["success"]

    move = choose(game, "archive")
    for endpoint in ("/api/action", "/api/action/stream"):
        before = api.engine._campaign_minute()
        assert "error" in client.post(endpoint, json={"action":move}).get_json()
        assert api.engine._campaign_minute() == before
    choose(game, "read", stream=False)
    assert case(game)["evidence"]
    choose(game, "return")
    choose(game, "submit")
    assert case(game)["submitted"] and case(game)["decision"] is None
    choose(game, "wait")
    assert case(game)["decision"] == {"author": True, "minute": old+60, "signed_by": "Хаяси Рэй"}
    choose(game, "observatory")
    choose(game, "practical")
    assert case(game)["practical"]
    client.post("/api/save", json={"slot_name":"accepted"})
    api.engine = type(api.engine)(**paths)
    client.post("/api/load", json={"slot_name":"accepted"})
    assert case(game)["practical"] and case(game)["access"] == "approved"
    assert not case(game)["actions"]

    load()
    choose(game, "extension")
    assert case(game)["minutes_left"] == 100
    api.engine._advance_time(55)
    assert case(game)["decision"] is None
    choose(game, "wait")
    assert case(game)["decision"]["minute"] == old+105
    assert not case(game)["decision"]["author"]

    load()
    resp = client.post("/api/map/move", json={"planet":"Луна"}).get_json()
    assert resp["success"]
    assert case(game)["decision"]["minute"] == old+60
    assert case(game)["access"] == "blocked"
    assert not case(game)["actions"]
    model.generate.assert_not_called()
    model.generate_stream.assert_not_called()


@pytest.mark.parametrize("endpoint", ["/api/action", "/api/action/stream"])
def test_authority_rechecks_place_deadline_and_document(game, endpoint):
    api, client, _, _ = game
    launch(game)
    pending = next(a["action"] for a in case(game)["actions"] if a["op"] == "extension")
    for action in (pending.replace("перенести слушание", "признать авторство"),
                   pending.replace("Попросить перенести слушание", "Подать запись телеметрии секретарю")):
        assert "error" in client.post(endpoint, json={"action":action}).get_json()
    api.engine._advance_time(45)
    choose(game, "extension")
    assert case(game)["minutes_left"] == 10  # late request processed, then refused
    state = api.engine.state
    saved_id = state.id
    state.id = "visitor"
    assert set(case(game)) == {"title", "role", "actions", "hearing_closed"}
    assert not case(game)["actions"]
    assert "error" in client.post(endpoint, json={"action":pending}).get_json()
    state.id = saved_id
    api.engine._advance_time(10)
    assert "error" in client.post(endpoint, json={"action":pending}).get_json()


def test_biography_never_enrolls_on_its_own(game):
    api, client, _, _ = game
    client.post("/api/character/create", json={"origin":"ORIGIN_EARTH_SLUMS", "formative_years":"FY_GIFTED_PROGRAM"})
    client.post("/api/game/start", json={"name":"Аки"})
    assert case(game) is None
    assert "academic_case" not in api.engine.state.citylife


def test_one_academic_save_carries_regional_shifts_and_lunar_supply(game):
    from src.systems import lunar_filters
    from src.world import calendar_sim

    api, client, model, paths = game
    launch(game)
    for op in ("archive", "read", "return", "submit", "wait", "observatory", "practical"):
        choose(game, op)
    assert case(game)["practical"]
    # No visit to the Moon during the first two filter cutoffs.
    for _ in range(10):
        post = client.post("/api/action", json={"action": "Подождать сутки"})
        assert "error" not in post.get_json()
    earth = client.get("/api/state").get_json()
    assert earth["regional_notice"] is None
    assert not client.get("/api/world").get_json()["filter_news"]
    assert calendar_sim.public_notice(
        api.engine.state.regional_calendar,
        {"planet": "Луна", "city": "Южнополярная колония", "district": "Старая дуга"},
    ) is not None
    assert client.post("/api/save", json={"slot_name": "whole-campaign"}).get_json()["success"]
    api.engine = type(api.engine)(**paths)
    assert client.post("/api/load", json={"slot_name": "whole-campaign"}).get_json()["success"]
    assert client.post("/api/map/move", json={
        "planet": "Луна", "city": "Южнополярная колония", "district": "Старая дуга",
    }).get_json()["success"]
    moon = client.get("/api/state").get_json()
    assert moon["academic_case"]["practical"]
    assert "Доска дежурств Старой дуги" in moon["regional_notice"]["text"]
    rows = client.get("/api/world").get_json()["filter_news"]
    assert any(row["received"] == 3 for row in rows)
    assert api.engine.state.citylife[lunar_filters.KEY]["received"] == 3
    model.generate.assert_not_called()
