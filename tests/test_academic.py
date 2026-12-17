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


def launch_clerk(game):
    _, client, _, _ = game
    client.post("/api/character/create", json={"origin": "ORIGIN_EARTH_SLUMS"})
    r = client.post("/api/game/start", json={"episode": academic.CLERK_EPISODE, "name": "Нана"})
    assert r.status_code == 200
    assert "Ты дежуришь секретарём" in r.get_json()["narrative"]
    return r.get_json()["game_state"]


def test_clerk_shifts_hearing_but_cannot_sign_or_read_original(game):
    api, client, model, paths = game
    launch_clerk(game)
    start = api.engine._campaign_minute()
    assert case(game)["role"] == "clerk"
    assert {a["op"] for a in case(game)["actions"]} == {"request_packet", "clerk_extension", "wait"}
    assert client.post("/api/save", json={"slot_name": "clerk-baseline"}).get_json()["success"]

    # Try to turn a legal action ticket into a decision or request for private data.
    action = next(a["action"] for a in case(game)["actions"] if a["op"] == "request_packet")
    for label in ("Подписать решение", "Открыть свою запись телеметрии"):
        forged = action.replace("Запросить заверенную выписку у лаборатории", label)
        assert "error" in client.post("/api/action/stream", json={"action": forged}).get_json()
    assert api.engine._campaign_minute() == start
    assert "evidence" not in case(game)
    assert "твой пропуск открыл стенд" not in api.engine._build_system_prompt("Что в деле?")
    choose(game, "request_packet")
    choose(game, "wait")
    assert case(game)["decision"] == {"author": False, "signed_by": "Хаяси Рэй", "minute": start + 60}

    api.engine = type(api.engine)(**paths)
    client.post("/api/load", json={"slot_name": "clerk-baseline"})
    choose(game, "request_packet", stream=False)
    choose(game, "clerk_extension")
    choose(game, "wait_packet")
    assert case(game)["packet"] == "delivered"
    assert case(game)["decision"] is None and not case(game)["submitted"]
    choose(game, "register_packet")
    assert case(game)["packet"] == "registered" and case(game)["decision"] is None
    choose(game, "wait")
    assert case(game)["decision"] == {"author": True, "signed_by": "Хаяси Рэй", "minute": start + 105}
    assert "evidence" not in case(game)
    assert model.generate.call_count == 0

    # Same deadline, same independent chair for a clerk who simply leaves.
    assert client.post("/api/load", json={"slot_name": "clerk-baseline"}).get_json()["success"]
    assert client.post("/api/map/move", json={"planet": "Луна"}).get_json()["success"]
    assert case(game) is None
    archived = api.engine.state.citylife["academic_case"]
    assert archived["decision"]["minute"] == start + 60 and not archived["decision"]["author"]


def test_roster_at_ten_and_thirty_days_with_reload_and_no_repeat(game):
    api, client, _, paths = game
    launch(game)
    for op in ("archive", "read", "return", "submit", "wait", "observatory", "practical"):
        choose(game, op)
    assert case(game)["roster"] == "scheduled"
    assert client.post("/api/save", json={"slot_name": "after-practice"}).get_json()["success"]

    def days(count):
        for _ in range(count):
            assert "error" not in client.post("/api/action", json={"action": "Подождать сутки"}).get_json()

    days(10)
    assert case(game)["roster"] == "open"
    assert client.post("/api/save", json={"slot_name": "open-roster"}).get_json()["success"]
    api.engine = type(api.engine)(**paths)
    client.post("/api/load", json={"slot_name": "open-roster"})
    old = choose(game, "sign_roster")
    assert case(game)["roster"] == "registered"
    assert "error" in client.post("/api/action", json={"action": old}).get_json()
    days(20)
    assert case(game)["roster"] == "registered"
    client.post("/api/load", json={"slot_name": "after-practice"})
    days(30)
    assert case(game)["roster"] == "closed"
    assert case(game)["access"] == "approved" and case(game)["practical"]
    assert not case(game)["actions"]


def test_model_can_frame_board_but_cannot_claim_signature_or_reveal_evidence(game):
    _, client, model, _ = game
    launch_clerk(game)
    before = case(game)
    model._connected = True
    model.generate.return_value = '{"angle":"noir","decision":"уже подписано"}'
    r = client.post("/api/action/stream", json={"action": academic.SCENE_ACTION}).get_json()
    assert r["narrative"].startswith(academic.FRAME["plain"])
    assert "Решение не подписано" in r["narrative"]
    assert "твой пропуск открыл стенд" not in r["narrative"]
    assert "твой пропуск открыл стенд" not in model.generate.call_args.kwargs["system_prompt"]
    assert r["game_state"]["academic_case"] == before
    model.generate.return_value = '{"angle":"noir"}'
    r = client.post("/api/action", json={"action": academic.SCENE_ACTION}).get_json()
    assert r["narrative"].startswith(academic.FRAME["noir"])
    assert case(game) == before
