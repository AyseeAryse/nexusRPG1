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


@pytest.mark.parametrize("path", ["/api/action", "/api/action/stream"])
def test_paid_postings_survive_cancel_retry_and_reload_without_copying_history(game, path, monkeypatch):
    from src.systems import economic_ledger as ledger, ledger_storage as storage

    server, ai = game
    engine = server.engine
    journal = ledger.book(engine.state)
    ledger.open_account(journal, "payer", 1000, "test opening")
    ledger.open_account(journal, "payee", 0, "test opening")
    for i in range(530):
        ledger.transfer(journal, f"historical:{i}", "payer", "payee", 1, i, "invoice", "contract")
    archived_order = list(journal["entries"])
    # Cross the packed-page boundary and make both recent and archived rows read-only.
    assert engine.save_game("journal-before")["success"]
    assert engine.load_game("journal-before")["success"]
    journal = ledger.book(engine.state)
    checkpoint = engine.capture_turn()["state"].economic_ledger
    assert checkpoint["entries"] is not journal["entries"]
    assert checkpoint["accounts"] is not journal["accounts"]
    for i in (0, 529):
        row = journal["entries"][f"historical:{i}"]
        assert checkpoint["entries"][row["id"]] is row
        with pytest.raises(TypeError):
            row.update(amount=2)

    prepare = engine._prepare_player_action

    def stage_payment(action):
        result = prepare(action)
        ledger.transfer(ledger.book(engine.state), "new", "payer", "wallet:hero",
                        3, 531, "paid delivery", "receipt", recipient_wallet=engine.state.character)
        return result

    monkeypatch.setattr(engine, "_prepare_player_action", stage_payment)
    cash = engine.state.character["credits"]
    ai.generate.return_value = "[ОШИБКА] Retry"
    ai.generate_stream.return_value = iter(["Beginning.", "[ОШИБКА] Retry"])
    with server.app.test_client() as client:
        failed = client.post(path, json={"action": "Осматриваю рабочее место."}, buffered=True)
        assert (failed.get_json()["error"] if failed.is_json else '"type": "error"' in failed.get_data(as_text=True))
        hist = ledger.book(engine.state)
        assert list(hist["entries"]) == archived_order
        assert ledger.balance(hist, "payer") == 470 and ledger.reconcile(hist)
        assert engine.state.character["credits"] == cash
        ai.generate.return_value = "На столе лежит наряд."
        ai.generate_stream.return_value = iter(["На столе лежит наряд."])
        assert client.post(path, json={"action": "Осматриваю рабочее место."}, buffered=True).status_code == 200

    assert engine.save_game("journal-after")["success"]
    assert engine.load_game("journal-after")["success"]
    final = ledger.book(engine.state)
    assert list(final["entries"]) == [*archived_order, "new"]
    assert storage.KEY in storage.pack(final)
    assert ledger.balance(final, "payer") == 467 and ledger.reconcile(final)
    assert engine.state.character["credits"] == cash + 3
    duplicate = ledger.transfer(final, "new", "payer", "wallet:hero", 3, 531, "paid delivery", "receipt",
                                recipient_wallet=engine.state.character)
    assert duplicate == final["entries"]["new"]
    assert ledger.balance(final, "payer") == 467 and engine.state.character["credits"] == cash + 3
