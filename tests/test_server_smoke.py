"""
Smoke-тесты для Flask-сервера.

Проверяют:
- Импорт серверного приложения
- Базовые маршруты (с моками)
- Конфигурацию сервера

Не требуют запуска реального сервера или AI-бэкенда.
"""

import json
from importlib import import_module
from unittest.mock import Mock, patch, MagicMock

import pytest


class TestServerImport:
    """Тесты импорта сервера."""

    def test_import_server_module(self):
        """Модуль сервера импортируется."""
        from src.server import app
        assert app is not None

    def test_flask_app_exists(self):
        """Flask-приложение существует."""
        from src.server.app import app
        
        assert app is not None


class TestServerRoutes:
    """Тесты маршрутов сервера с моками."""

    @pytest.fixture
    def client(self):
        """Создание тестового клиента Flask."""
        from src.server.app import app

        # Flask already has correct absolute template/static roots.
        app.config['TESTING'] = True
        
        with app.test_client() as client:
            yield client

    def test_health_endpoint(self, client):
        """Эндпоинт /health отвечает."""
        response = client.get('/health')
        assert response.status_code == 200
        assert response.get_json() == {"status": "ok"}

    def test_root_endpoint(self, client):
        """Корневой эндпоинт / отвечает."""
        response = client.get('/')
        assert response.status_code == 200
        assert b"<html" in response.data.lower()

    def test_index_has_live_static_assets(self, client):
        """The rendered home page references CSS/JS files that Flask actually serves."""
        response = client.get('/')
        assert response.status_code == 200
        for path in ('/static/css/style.css', '/static/js/app.js'):
            assert path.encode('utf-8') in response.data
            asset = client.get(path)
            assert asset.status_code == 200, f'Asset not served: {path}'
            assert asset.data, f'Empty static asset: {path}'


class TestServerConfig:
    """Тесты конфигурации сервера."""

    def test_server_has_port_config(self):
        """Сервер имеет конфигурацию порта."""
        from src import config
        
        # Проверяем наличие любой конфигурации для порта (может быть HOST/PORT)
        has_port = hasattr(config, 'SERVER_PORT') or hasattr(config, 'PORT') or hasattr(config, 'HOST')
        assert has_port

    def test_server_has_host_config(self):
        """Сервер имеет конфигурацию хоста."""
        from src import config
        
        # Проверяем наличие любой конфигурации для хоста
        has_host = hasattr(config, 'SERVER_HOST') or hasattr(config, 'HOST') or hasattr(config, 'IP')
        assert has_host

    def test_debug_mode_config(self):
        """Режим отладки конфигурируется."""
        from src import config
        
        assert hasattr(config, 'DEBUG')
        # В тестах DEBUG должен быть False или контролироваться


class TestServerWithMockAI:
    """Тесты сервера с мокированным AI."""

    def test_server_init_with_mock_ai(self):
        """Сервер инициализируется с моком AI."""
        with patch('src.ai.connector.AIConnector') as MockConnector:
            mock_instance = Mock()
            mock_instance.check_connection.return_value = {'status': 'mocked'}
            MockConnector.return_value = mock_instance
            
            from src.core.engine import GameEngine
            
            engine = GameEngine()
            assert engine.ai is not None

    def test_game_state_without_real_ai(self):
        """Игровое состояние работает без реального AI."""
        with patch('src.ai.connector.AIConnector'):
            from src.core.engine import GameState
            
            state = GameState()
            assert state.phase == "menu"
            assert state.character == {}


class TestServerIntegration:
    """Лёгкие интеграционные тесты."""

    def test_engine_and_server_compatibility(self):
        """Движок и сервер совместимы."""
        from src.core.engine import GameEngine, GameState
        from src import config
        
        # Проверяем, что пути настроены корректно
        engine = GameEngine()
        
        assert engine.data_dir is not None
        assert engine.saves_dir is not None
        
        # Проверяем, что директории существуют или могут быть созданы
        import os
        os.makedirs(engine.saves_dir, exist_ok=True)
        assert os.path.exists(engine.saves_dir)

    def test_content_available_for_server(self):
        """Контент доступен для сервера."""
        from src.content import ORIGINS, FORMATIVE_YEARS, SPECIALIZATIONS
        
        # Сервер должен иметь доступ к контенту
        assert len(ORIGINS) > 0
        assert len(FORMATIVE_YEARS) > 0
        assert len(SPECIALIZATIONS) > 0

    def test_single_player_loop(self, monkeypatch, tmp_path):
        from src.core.engine import GameEngine

        server = import_module("src.server.app")

        engine_paths = {
            "saves_dir": str(tmp_path / "saves"),
            "db_dir": str(tmp_path / "database"),
        }
        ai = Mock()
        ai.generate.return_value = "Герой пришёл в мастерскую."
        narrative = "Герой осмотрел рабочее место."
        ai.generate_stream.return_value = iter([
            narrative,
            '\n[STATE]{"time_minutes": 10, "xp_gained": 12, '
            '"add_items": [{"name": "Журнал отгрузок"}]}[/STATE]',
        ])
        monkeypatch.setattr("src.core.engine.AIConnector", lambda: ai)
        engine = GameEngine(**engine_paths)
        monkeypatch.setattr(server, "engine", engine)

        with server.app.test_client() as client:
            presets = client.get("/api/presets").get_json()
            response = client.post("/api/character/create", json={"preset_id": presets[0]["id"]})
            assert response.status_code == 200
            assert "error" not in response.get_json()

            response = client.post("/api/game/start", json={"name": "Рин Сато"})
            assert response.status_code == 200
            started = response.get_json()
            assert started["narrative"] == ai.generate.return_value
            before = started["game_state"]
            assert before["character"]["name"] == "Рин Сато"
            assert before["location"]["country"] == "Япония"
            assert client.get("/api/quests").get_json()["active"]
            inventory_before = client.get("/api/inventory").get_json()
            before_turn_count = client.get("/api/world").get_json()["turn_count"]

            action = "Осматриваю рабочее место."
            response = client.post("/api/action/stream", json={"action": action}, buffered=True)
            assert response.status_code == 200
            assert response.mimetype == "text/event-stream"
            events = [
                json.loads(line.removeprefix("data: "))
                for line in response.get_data(as_text=True).splitlines()
                if line.startswith("data: ")
            ]
            assert events[-1]["type"] == "done"
            assert any(event["type"] == "token" and event["data"] == narrative for event in events)
            after = events[-1]["data"]["game_state"]
            assert after["character"]["xp"] == before["character"]["xp"]
            assert after["time"] != before["time"]

            quests = client.get("/api/quests").get_json()
            inventory = client.get("/api/inventory").get_json()
            assert inventory == inventory_before
            assert not any("[STATE]" in str(e["data"]) for e in events if e["type"] == "token")
            turn_count = client.get("/api/world").get_json()["turn_count"]
            assert turn_count == before_turn_count + 1
            saved = client.post("/api/save", json={"slot_name": "roundtrip"})
            assert saved.status_code == 200
            assert saved.get_json()["success"]

            monkeypatch.setattr(server, "engine", GameEngine(**engine_paths))
            response = client.post("/api/load", json={"slot_name": "roundtrip"})
            assert response.status_code == 200
            loaded = response.get_json()
            assert loaded["success"]
            assert loaded["game_state"] == after
            assert loaded["conversation_history"] == engine.state.conversation_history
            assert loaded["conversation_history"][-2:] == [
                {"role": "user", "content": action},
                {"role": "assistant", "content": narrative},
            ]
            assert client.get("/api/quests").get_json() == quests
            assert client.get("/api/inventory").get_json() == inventory
            assert client.get("/api/world").get_json()["turn_count"] == turn_count

            missing = client.post("/api/load", json={"slot_name": "missing"})
            assert missing.get_json()["error"]
            assert client.get("/api/state").get_json() == after
            assert client.get("/api/world").get_json()["turn_count"] == turn_count

    @pytest.mark.parametrize("path", ["/api/action", "/api/action/stream"])
    def test_action_rejects_invalid_input(self, path):
        server = import_module("src.server.app")
        with server.app.test_client() as client:
            for data in ("{", "[]", "{}", '{"action": 123}', '{"action": "  "}'):
                response = client.post(path, data=data, content_type="application/json")
                assert response.status_code == 400
                assert response.get_json()["error"] == "Действие не указано"
