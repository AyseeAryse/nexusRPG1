"""End-to-end district campaign checks with the network narrator replaced."""

import importlib
from unittest.mock import Mock
import pytest

from src.core.engine import GameEngine, GameState
from src.systems import corridor


@pytest.fixture
def game(tmp_path, monkeypatch):
    api = importlib.import_module("src.server.app")
    model = Mock()
    model.generate.return_value = 'Идёт дождь.[STATE]{"time_minutes":9000,"credits_change":50000,"location":{"planet":"Марс"}}[/STATE]'
    monkeypatch.setattr("src.core.engine.AIConnector", lambda: model)
    paths = dict(db_dir=str(tmp_path / "db"), saves_dir=str(tmp_path / "saves"), economy_profile=False)
    monkeypatch.setattr(api, "engine", GameEngine(**paths))
    with api.app.test_client() as client:
        yield api, client, model, paths


def begin(game, role):
    api, client, _, _ = game
    client.post("/api/character/create", json={"origin": "ORIGIN_EARTH_SLUMS"})
    return client.post(
        "/api/game/start", json={"name": "Рэй", "episode": "corridor/" + role}
    ).get_json()["game_state"]


def play(game, label, stream=True):
    resp = game[1].post(
        "/api/action" + ("/stream" if stream else ""), json={"action": label}
    )
    assert resp.status_code == 200
    return resp.get_json()["game_state"]


def reload(game):
    api, client, _, paths = game
    assert client.post("/api/save", json={"slot_name": "week"}).get_json()["success"]
    api.engine = GameEngine(**paths)
    return client.post("/api/load", json={"slot_name": "week"}).get_json()["game_state"]


NEXT = corridor.PREFIX + "До следующего утра"


@pytest.mark.parametrize("role", ["home", "tech", "city"])
def test_whole_week_and_following_cycle(game, role):
    api, client, model, _ = game
    view = begin(game, role)
    assert view["corridor"]["day"] == 1
    assert bool(view["critical_shipment"]) == (role == "tech")
    for day in range(1, 8):
        for event in [role + str(day), "all" + str(day)]:
            d = view["corridor"]
            assert d["day"] == day
            cmd = next(a for a in d["actions"] if a["scene"] == event)
            view = play(game, cmd["label"], day % 2 == 1)
            assert "error" not in view
            assert not any(a["scene"] == event for a in view["corridor"]["actions"])
            replay = client.post(
                "/api/action",
                json={"action": cmd["label"], "corridor_revision": d["revision"]},
            )
            assert replay.status_code == 409
        if day in (3, 7):
            assert reload(game)["corridor"] == view["corridor"]
        view = play(game, NEXT)
    assert view["corridor"]["day"] == 8
    assert view["corridor"]["scenes"][0]["title"] == "Молчаливая очередь"
    assert api.engine.state.critical_shipment["participation"] == "unanswered"
    assert api.engine.state.critical_shipment["stage"] == "arrived"
    assert len(view["corridor"]["items"]) == 15
    assert len([a for a in view["corridor"]["actions"] if a["scene"]]) == (
        2 if role == "city" else 1
    )
    model.generate.assert_not_called()


@pytest.mark.parametrize("role", ["home", "city"])
def test_knowledge_does_not_follow_money_or_model(game, role):
    api, client, model, _ = game
    view = begin(game, role)
    api.engine.state.character["credits"] = 10**8
    assert "reserve" not in str(view["corridor"]) and view["critical_shipment"] is None
    before = api.engine._campaign_minute()
    denied = client.post(
        "/api/action", json={"action": "Сверить накладную с актом испытаний"}
    ).get_json()
    assert "error" in denied
    play(game, "Стою у окна.", False)
    prompt = model.generate.call_args.kwargs["system_prompt"]
    assert (
        "Акт открыт" not in prompt
        and "Чужая метка" not in prompt
        and "[STATE] БЛОК" not in prompt
    )
    assert api.engine._campaign_minute() - before == 10
    assert api.engine.state.character["credits"] == 10**8
    assert api.engine.state.current_location["planet"] == "Земля"
    after = play(game, NEXT)["corridor"]
    assert ("Сестра" if role == "home" else "Бюро") in after["dispatch"]
    assert any("Отлив" in entry for entry in after["journal"])


def test_manifest_location_payment_and_return(game):
    api, client, model, _ = game
    v = begin(game, "tech")
    money = api.engine.state.character["credits"]
    inspect = v["critical_shipment"]["actions"][0]
    assert v["critical_shipment"]["reserve"] is None
    assert play(game, corridor.PREFIX + "Идти · Приёмная")["critical_shipment"] is None
    assert "error" in client.post("/api/action", json={"action": inspect}).get_json()
    play(game, corridor.PREFIX + "Идти · Испытательный стенд")
    play(game, inspect)
    play(game, "Передать акт инспектору")
    for i in range(4):
        play(game, NEXT)
    reload(game)
    play(game, NEXT)
    assert api.engine.state.character["credits"] == money + 240
    assert api.engine.state.critical_shipment["stage"] == "arrived"
    model.generate.assert_not_called()


@pytest.mark.parametrize("support", [False, True])
def test_bus_and_large_time_jump(game, support):
    api, _, _, _ = game
    begin(game, "home")
    api.engine._advance_time(5 * 1440)
    if support:
        play(game, corridor.PREFIX + "Собрать заявки до доков")
    play(game, NEXT)
    reload(game)
    data = api.engine.kb.get_file(corridor.FILE)
    assert corridor.paths(api.engine.state.corridor, data, "stop")["dock"][0] == (
        14 if support else 25
    )
    api.engine._advance_time(1000 * 1440)
    assert api.engine.state.corridor["day"] == 1007
    assert len(api.engine.state.corridor["journal"]) == 24
    assert reload(game)["corridor"]["day"] == 1007


def test_each_choice_reachable_without_combining_exclusive_items(game):
    """Play a separate, legal route to each option, including both ends of every fork."""
    api, _, _, _ = game
    assert GameState.from_dict({}).corridor is None
    data = api.engine.kb.get_file(corridor.FILE)
    assert len(data["events"]) == 34 and len(data["rooms"]) == 16
    producers = {
        c["give"]: c for e in data["events"] for c in e["choices"] if c["give"]
    }
    reached = set()
    for target in data["events"]:
        for goal in target["choices"]:
            need = goal["need"]
            requirements = []
            while need and not need.startswith("@"):
                requirements.append(producers[need]["label"])
                need = producers[need]["need"]
            group = need[1:] if need else ""
            role = target["role"]
            if role not in data["roles"]:
                role = {"office": "city", "shop": "tech"}.get(group, "home")
            state = GameState()
            corridor.start(state, data, role, 0)
            run = state.corridor
            last_day = (
                target["day"]
                if target["role"] != "cycle"
                else 8 + 2 * (target["day"] - 8)
            )
            for day in range(1, last_day + 1):
                now = (day - 1) * 1440
                corridor.tick(state, data, now)
                for e in list(corridor.events(run, data)):
                    candidates = [
                        op for op in corridor.options(state, data, now) if op[3] == e
                    ]
                    for label, minutes, _, _, choice in candidates:
                        selected = (
                            choice == goal
                            or choice["label"] in requirements
                            or (e != target and group and choice["group"] == group)
                        )
                        if selected:
                            assert corridor.act(state, data, now, label)
                            now += minutes
                            if choice == goal:
                                reached.add(label)
                            break
            assert corridor.PREFIX + goal["label"] in reached
    assert len(reached) == 68


def test_reentry_day_boundary_and_replay(game):
    api, client, _, _ = game
    begin(game, "tech")
    api.engine._advance_time(1440 - 15)
    view = client.get("/api/state").get_json()
    assert view["critical_shipment"]["actions"] == ["Отказаться от заказа"]
    after = play(game, "Отказаться от заказа")
    assert after["corridor"]["day"] == 2
    assert api.engine.state.critical_shipment["participation"] == "declined"
    assert client.post("/api/map/move", json={"district": "Восточная гавань"}).status_code == 200
    away = client.get("/api/state").get_json()
    assert not away["corridor"]["actions"]
    assert not away["corridor"]["scenes"]
    client.post("/api/map/move", json={"district": "Индустриальный коридор"})
    back = play(game, corridor.PREFIX + "Войти через платформу Б")
    assert "Платформа Б" in back["location"]["place"]


def test_no_visit_without_ticket(game):
    api, client, _, _ = game
    begin(game, "home")
    play(game, corridor.PREFIX + "Позвать соседку переводить жестами")
    play(game, NEXT)
    play(game, NEXT)
    before = api.engine._campaign_minute()
    assert (
        "error"
        in client.post(
            "/api/action",
            json={"action": corridor.PREFIX + "Поставить голос поверх шума"},
        ).get_json()
    )
    assert api.engine._campaign_minute() == before
    v = play(game, NEXT)
    assert any("обычную настройку" in msg for msg in v["corridor"]["journal"])
