"""Regression checks for the first Windows playtest feedback."""

import importlib
from src.ai.connector import AIConnector
from tests.test_corridor import game, play
from tests.test_mvp import begin


def test_map_actions_are_legal_and_catalogs_do_not_spoil_playtest(game):
    begin(game, "tech")
    api, c, _, _ = game
    graph = c.get("/api/map/location").get_json()["district_graph"]
    assert graph["current"] == "bench"
    assert ["porch", "bench", 2] in graph["edges"]
    adjacent = next(n for n in graph["nodes"] if n["id"] == "porch")
    assert adjacent["move"]["minutes"] == 2
    play(game, adjacent["move"]["label"])
    assert c.get("/api/map/location").get_json()["district_graph"]["current"] == "porch"
    assert not c.get("/api/crafting/recipes").get_json()["recipes"]
    assert c.post("/api/crafting/craft", json={"recipe_id":"R_GUN"}).status_code == 409
    assert not c.get("/api/perks").get_json()["available"]
    assert c.post("/api/perks/select", json={"perk_id":"unknown"}).status_code == 409


def test_model_choices_only_reorder_actions(game):
    begin(game, "home")
    api, c, model, _ = game
    before = api.engine._campaign_minute()
    model.check_connection.return_value = {"status":"ok"}
    model.generate.return_value = "[1,0]"
    r = c.post("/api/mvp/options").get_json()
    assert r["source"] == "ai"
    assert "Дождаться" in r["options"][0]["title"]
    assert api.engine._campaign_minute() == before
    model.generate.return_value = "[99]"
    assert c.post("/api/mvp/options").get_json()["source"] == "game"
    assert api.engine._campaign_minute() == before


def test_detect_lm_studio_when_ollama_has_no_models(game, monkeypatch):
    api, c, _, _ = game
    from src import config
    monkeypatch.setattr(config, "AI_BACKEND", "ollama")
    monkeypatch.setattr(config, "OLLAMA_BASE_URL", "http://localhost:11434")
    monkeypatch.setattr(config, "LMSTUDIO_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setattr(config, "LMSTUDIO_MODEL", "local-model")
    api.engine.ai = AIConnector()
    monkeypatch.setattr(AIConnector, "list_models", lambda self, timeout=5:
                        ["nomic-embed-text", "qwen-playtest"] if self.backend == "lmstudio" else [])
    result = c.post("/api/models/auto").get_json()
    assert result == {"configured":True, "backend":"lmstudio", "model":"qwen-playtest"}
    assert c.get("/api/settings").get_json()["lmstudio_model"] == "qwen-playtest"


def test_launcher_preserves_running_model(monkeypatch):
    launch = importlib.import_module("scripts.start_mvp")
    class Child:
        def wait(self, timeout=None): return 0
        def poll(self): return 0
    commands = []
    monkeypatch.setattr(launch, "occupied", lambda port: port == 11434)
    monkeypatch.setattr(launch.subprocess, "Popen", lambda cmd, **k: commands.append(cmd) or Child())
    assert launch.main() == 0
    assert len(commands) == 1 and commands[0][-1] == "src.server.app"
