"""Run the episode through the same API as the browser, without a narrator service."""
from importlib import import_module
from unittest.mock import Mock

import pytest

from src.core.engine import GameEngine, GameState


@pytest.fixture
def game(monkeypatch, tmp_path):
    server = import_module("src.server.app")
    ai = Mock()
    ai.generate.side_effect = AssertionError("The episode must work offline")
    ai.generate_stream.side_effect = AssertionError("The episode must work offline")
    monkeypatch.setattr("src.core.engine.AIConnector", lambda: ai)
    paths = {"saves_dir": str(tmp_path / "saves"), "db_dir": str(tmp_path / "db")}
    engine = GameEngine(**paths)
    monkeypatch.setattr(server, "engine", engine)
    return server, paths


def start_episode(client):
    preset = client.get("/api/presets").get_json()[0]["id"]
    assert client.post("/api/character/create", json={"preset_id": preset}).status_code == 200
    response = client.post("/api/game/start", json={"name": "Рин", "episode": "critical_shipment"})
    assert response.status_code == 200
    assert "LunarTech" in response.get_json()["narrative"]
    return response.get_json()["game_state"]


def play(client, action, stage):
    response = client.post("/api/action/stream", json={"action": action, "episode_stage": stage})
    assert response.status_code == 200
    assert response.is_json
    result = response.get_json()
    assert "error" not in result
    return result["game_state"]


@pytest.mark.parametrize("choice,arrival_day,delivered,reserve,credits,faction", [
    ("1", 4, 3, 5, 240, "TerraLogistics"),
    ("2", 5, 4, 5, 360, "LunarTech Industries"),
    ("3", 6, 3, 3, 0, None),
])
def test_lunar_shipment_routes_survive_restart(game, choice, arrival_day, delivered, reserve, credits, faction):
    server, paths = game
    with server.app.test_client() as client:
        before = start_episode(client)
        assert before["location"]["place"] == "Мастерская Танаки"
        assert before["critical_shipment"]["reserve"] == 6
        quest = client.get("/api/quests").get_json()["active"][0]
        assert quest["title"] == "Критическая партия"
        assert client.post("/api/quest/advance", json={"quest_id": quest["id"]}).status_code == 409
        assert client.post("/api/map/move", json={"planet": "Луна"}).status_code == 409

        reviewed = play(client, "1", "briefing")
        assert reviewed["critical_shipment"]["stage"] == "reviewed"
        replay = client.post("/api/action/stream", json={"action": "1", "episode_stage": "briefing"})
        assert replay.status_code == 409
        assert replay.get_json()["game_state"] == reviewed
        scheduled = play(client, choice, "reviewed")
        assert scheduled["location"]["place"] == ("Мастерская Танаки" if choice == "3" else "Доки Сектора 7")
        departed = play(client, "1", "scheduled")
        shipment = departed["critical_shipment"]
        assert shipment["stage"] == "in_transit" and shipment["delivered"] == 0
        assert shipment["day"] == arrival_day - 3
        assert client.get("/api/quests").get_json()["active"][0]["current_stage"] == 1
        assert client.post("/api/save", json={"slot_name": "рейс"}).get_json()["success"]

        server.engine = GameEngine(**paths)
        restored = client.post("/api/load", json={"slot_name": "рейс"}).get_json()
        assert restored["game_state"] == departed
        assert restored["conversation_history"]

        final = play(client, "1", "in_transit")
        result = final["critical_shipment"]
        assert result["stage"] == "arrived" and not result["actions"]
        assert (result["day"], result["delivered"], result["reserve"]) == (arrival_day, delivered, reserve)
        assert final["character"]["credits"] == before["character"]["credits"] + credits
        completed = client.get("/api/quests").get_json()
        assert not completed["active"]
        assert [q["id"] for q in completed["completed"]] == [quest["id"]]
        if faction:
            reputation = {entry["faction"]: entry["reputation"] for entry in client.get("/api/factions").get_json()["factions"]}
            assert reputation[faction] == 2
        assert client.post("/api/action/stream", json={"action": "1", "episode_stage": "in_transit"}).status_code == 409
        assert client.get("/api/state").get_json() == final
        assert client.post("/api/save", json={"slot_name": "итог"}).get_json()["success"]
        server.engine = GameEngine(**paths)
        after = client.post("/api/load", json={"slot_name": "итог"}).get_json()
        assert after["game_state"] == final
        assert client.get("/api/quests").get_json() == completed


def test_decline_without_reading_act_and_start_a_fresh_game(game):
    server, _paths = game
    with server.app.test_client() as client:
        assert client.post("/api/game/start", json={}).status_code == 400
        before = start_episode(client)
        locked = client.post("/api/action", json={"action": "Передать акт инспектору"}).get_json()
        assert "error" in locked
        assert client.get("/api/state").get_json() == before
        outcome = client.post("/api/action", json={"action": "Отказаться от заказа"}).get_json()
        assert outcome["game_state"]["critical_shipment"]["stage"] == "scheduled"
        assert "инспектор сам" in outcome["narrative"]
        restarted = start_episode(client)
        assert restarted == before
        assert len(client.get("/api/quests").get_json()["active"]) == 1


def test_game_state_with_no_episode_field_is_still_loadable():
    old_save = GameState().to_dict()
    del old_save["critical_shipment"]
    assert GameState.from_dict(old_save).critical_shipment is None


@pytest.mark.parametrize("roll,departure", [(6, 1), (1, 2)])
def test_one_engineering_check_can_keep_the_original_slot(game, monkeypatch, roll, departure):
    server, paths = game
    with server.app.test_client() as client:
        start_episode(client)
        play(client, "1", "briefing")
        monkeypatch.setattr("src.core.engine.random.randint", lambda _low, _high: roll)
        response = client.post("/api/action/stream", json={"action": "4", "episode_stage": "reviewed"}).get_json()
        assert response["dice_results"]["skill"] == "engineering"
        assert response["dice_results"]["success"] is (roll == 6)
        reviewed = response["game_state"]
        assert len(reviewed["critical_shipment"]["actions"]) == 3
        duplicate = client.post("/api/action", json={"action": "Провести контрольный замер складской замены"})
        assert "error" in duplicate.get_json()
        assert client.get("/api/state").get_json() == reviewed
        assert client.post("/api/save", json={"slot_name": "замер"}).get_json()["success"]
        server.engine = GameEngine(**paths)
        assert client.post("/api/load", json={"slot_name": "замер"}).get_json()["game_state"] == reviewed
        play(client, "2", "reviewed")
        departed = play(client, "1", "scheduled")
        assert departed["critical_shipment"]["day"] == departure
        final = play(client, "1", "in_transit")["critical_shipment"]
        assert final["delivered"] == 4
        assert final["reserve"] == 7 - departure


def test_shipment_time_crosses_month_boundary(game):
    server, _paths = game
    with server.app.test_client() as client:
        start_episode(client)
        server.engine.state.game_time.update(year=2387, month=12, day=29)
        play(client, "2", "briefing")
        state = play(client, "1", "scheduled")
        assert state["time"].startswith("2388.01.02")
