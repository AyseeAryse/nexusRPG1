"""Model errors and cancelled streams must leave the campaign retryable."""
from importlib import import_module
import json
from unittest.mock import Mock

import pytest

from src.core.engine import GameEngine


@pytest.fixture
def game(monkeypatch, tmp_path):
    server = import_module("src.server.app")
    ai = Mock()
    ai.generate.return_value = "Начало игры в мастерской."
    monkeypatch.setattr("src.core.engine.AIConnector", lambda: ai)
    engine = GameEngine(saves_dir=str(tmp_path / "saves"), db_dir=str(tmp_path / "db"))
    monkeypatch.setattr(server, "engine", engine)
    with server.app.test_client() as client:
        preset = client.get("/api/presets").get_json()[0]["id"]
        client.post("/api/character/create", json={"preset_id": preset})
        assert client.post("/api/game/start", json={"name": "Тестер"}).status_code == 200
    return server, ai


def campaign_snapshot(engine):
    state = engine.state.to_dict()
    del state["updated_at"]
    # Round-trip to freeze the nested containers for comparison.
    return json.loads(json.dumps(state, ensure_ascii=False))


@pytest.mark.parametrize("path", ["/api/action", "/api/action/stream"])
def test_narrator_failure_rolls_back_and_retry_counts_once(game, path):
    server, ai = game
    before = campaign_snapshot(server.engine)
    ai.generate.return_value = "[ОШИБКА ПОДКЛЮЧЕНИЯ] Ведущий недоступен."
    ai.generate_stream.return_value = iter(["Незаконченная фраза", "[ОШИБКА] Ведущий недоступен."])
    action = {"action": "Осматриваю рабочее место."}
    with server.app.test_client() as client:
        response = client.post(path, json=action, buffered=True)
        if response.is_json:
            assert response.get_json()["error"]
        else:
            assert '"type": "error"' in response.get_data(as_text=True)
            assert '"type": "done"' not in response.get_data(as_text=True)
        assert campaign_snapshot(server.engine) == before
        ai.generate.return_value = "На столе лежит наряд."
        ai.generate_stream.return_value = iter(["На столе лежит наряд."])
        retried = client.post(path, json=action, buffered=True)
        assert retried.status_code == 200
        assert server.engine.state.world_sim.turn_count == before["world_sim"]["turn_count"] + 1
        assert server.engine.state.conversation_history[-2]["content"] == action["action"]
        assert server.engine.state.conversation_history[-1]["content"] == "На столе лежит наряд."


def test_cancelled_stream_rolls_back_and_releases_the_game(game):
    server, ai = game
    ai.generate_stream.return_value = iter(["Первая часть.", " Вторая часть."])
    before = campaign_snapshot(server.engine)
    client = server.app.test_client()
    stream = client.post("/api/action/stream", json={"action": "Осматриваю рабочее место."}, buffered=False)
    assert next(iter(stream.response)).startswith(b"data:")
    assert server.app.test_client().post("/api/save", json={}).status_code == 409
    stream.close()
    assert campaign_snapshot(server.engine) == before
    assert client.get("/api/state").status_code == 200
