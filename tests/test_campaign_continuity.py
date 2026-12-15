"""Free-play campaign continuity at the same HTTP entry points used by the UI."""
from importlib import import_module
import json
from unittest.mock import Mock

import pytest

from src.content.v4_legacy import _game_time_to_hours
from src.core.engine import GameEngine


@pytest.fixture
def campaign(tmp_path, monkeypatch):
    server = import_module("src.server.app")
    paths = {"saves_dir": str(tmp_path / "saves"), "db_dir": str(tmp_path / "db")}
    ai = Mock()
    ai.generate.return_value = "В мастерской спокойно."
    monkeypatch.setattr("src.core.engine.AIConnector", lambda: ai)
    monkeypatch.setattr(server, "engine", GameEngine(**paths))
    with server.app.test_client() as client:
        client.post("/api/character/create", json={"origin": "ORIGIN_EARTH_SLUMS", "backstory": "У Майи хранится письмо 274."})
        client.post("/api/game/start", json={"name": "Юки"})
        yield client, server, paths, ai


def act(client, text, stage=None):
    data = client.post("/api/action/stream", json={"action": text, "episode_stage": stage}).get_json()
    assert data and "error" not in data
    return data["game_state"]


def restart(campaign):
    client, server, paths, _ = campaign
    assert client.post("/api/save", json={"slot_name": "test"}).get_json()["success"]
    server.engine = GameEngine(**paths)
    return client.post("/api/load", json={"slot_name": "test"}).get_json()["game_state"]


@pytest.mark.parametrize("decision,days,credits,participation", [
    ("Передать акт инспектору", 4, 240, "helped"),
    ("Отказаться от заказа", 6, 0, "declined"),
    (None, 6, 0, "unanswered"),
])
def test_shipment_resolves_during_unrelated_actions_and_pays_once(campaign, decision, days, credits, participation):
    client, server, _, ai = campaign
    starting_money = server.engine.state.character["credits"]
    if decision:
        view = client.get("/api/state").get_json()["critical_shipment"]
        if participation == "helped":
            act(client, view["actions"][0], "briefing")
        act(client, decision, "reviewed" if participation == "helped" else "briefing")
    world_before = server.engine.state.world_sim.turn_count
    assert client.post("/api/map/move", json={"planet": "Луна"}).get_json()["success"]
    assert server.engine.state.world_sim.turn_count == world_before + 1
    ai.generate.return_value = "Проводишь время в библиотеке."
    assert client.post("/api/action", json={"action": "Читаю в библиотеке."}).get_json()["narrative"] == ai.generate.return_value
    for _ in range(days - 1):
        act(client, "Подождать сутки")
    restart(campaign)
    assert server.engine.state.critical_shipment["stage"] == "in_transit"
    last = act(client, "Подождать сутки")["critical_shipment"]
    assert (last["stage"], last["participation"], last["delivered"]) == ("arrived", participation, 3)
    # A signed arrival and the next stock settlement are distinct events.
    ledger = server.engine.state.citylife["lunar_filters"]
    assert last["reserve"] == ledger["stock"]
    assert client.get("/api/state").get_json()["citylife"]["filters"]["stock"] == ledger["stock"]
    assert server.engine.state.character["credits"] == starting_money + credits
    restart(campaign)
    act(client, "Подождать сутки")
    assert server.engine.state.character["credits"] == starting_money + credits
    assert len([q for q in server.engine.state.completed_quests if q.get("episode")]) == int(credits > 0)


def test_biography_survives_history_window_and_restart(campaign):
    client, _, _, ai = campaign
    for _ in range(9):
        client.post("/api/action", json={"action": "Сижу у окна."})
    restart(campaign)
    ai.generate_stream.return_value = iter(["От окна видно улицу."])
    response = client.post("/api/action/stream", json={"action": "Смотрю вдаль."}, buffered=True)
    assert '"type": "done"' in response.get_data(as_text=True)
    args = ai.generate_stream.call_args.kwargs
    assert "письмо 274" not in str(args["messages"])
    assert "письмо 274" in args["system_prompt"]


def test_saved_consequence_fires_once_and_world_ticker_resumes(campaign):
    client, server, _, _ = campaign
    client.post("/api/consequence/log", json={"action_type": "saved_civilians", "details": {}})
    pending = server.engine.consequences.pending[0].copy()
    prev = server.engine.world_ticker.to_dict()
    restart(campaign)
    assert server.engine.world_ticker.to_dict() == prev
    assert server.engine.consequences.pending == [pending]
    while server.engine.state.world_sim.turn_count < pending["trigger_turn"]:
        act(client, "Подождать сутки")
    restart(campaign)
    act(client, "Подождать сутки")
    assert server.engine.consequences.pending == []
    assert server.engine.consequences.triggered == [pending]


def test_legacy_save_migrates_absolute_hours_and_resets_previous_campaign(campaign):
    client, server, paths, _ = campaign
    from pathlib import Path
    restart(campaign)
    path = Path(paths["saves_dir"]) / "test.json"
    data = json.loads(path.read_text())
    for key in ("calendar_hours_version", "world_ticker", "consequences", "quest_generator",
                "last_chain_offer_hours", "last_quest_generation_hours"):
        data.pop(key)
    data["state"].pop("critical_shipment")
    data["v6_property_income"]["last_collection_hours"] = 8765
    path.write_text(json.dumps(data))
    client.post("/api/consequence/log", json={"action_type": "saved_civilians"})
    client.post("/api/load", json={"slot_name": "test"})
    assert server.engine.consequences.pending == []
    assert server.engine.state.critical_shipment is None
    assert server.engine.property_income.last_collection_hours == 8645
    server.engine.state.game_time.update(year=2387, month=12, day=30, hour=23, minute=0)
    start = _game_time_to_hours(server.engine.state.game_time)
    server.engine._advance_time(60)
    assert _game_time_to_hours(server.engine.state.game_time) == start + 1
