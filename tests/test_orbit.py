"""Interactions across the HUD, server, pricing, and a legacy starting quest."""

import pytest

from src.systems import season
from tests import test_corridor
from tests.test_corridor import begin, play, reload
from tests.test_season import start

game = test_corridor.game


def engineer(game):
    _api, client, model, _ = game
    model.generate.return_value = "Тихое утро."
    client.post(
        "/api/character/create",
        json={"origin": "ORIGIN_EARTH_SLUMS", "specialization": "SPEC_ENGINEER"},
    )
    return client.post("/api/game/start", json={"name": "Аки"}).get_json()["game_state"]


@pytest.mark.parametrize("choice", [0, 1])
def test_repair_order_is_location_bound_and_paid_once(game, choice):
    api, client, model, _ = game
    view = engineer(game)
    cash = view["character"]["credits"]
    entry = view["work_order"]
    assert entry["move"] and entry["minutes_left"] is None and not entry["actions"]
    q = next(q for q in api.engine.state.active_quests if q.get("source_id"))
    assert (
        client.post("/api/quest/advance", json={"quest_id": q["id"]}).status_code == 409
    )
    for step in range(4):
        if view["work_order"].get("move"):
            view = play(game, view["work_order"]["move"])
        cmd = view["work_order"]["actions"][choice if step == 1 else 0]["label"]
        view = play(game, cmd, stream=step % 2 == 0)
        assert client.post("/api/action", json={"action": cmd}).get_json()["error"]
        assert reload(game)["work_order"] == view["work_order"]
    assert (
        not view["work_order"]
        and view["character"]["credits"] == cash + 2500 - 120 * choice
    )
    assert view["character"]["xp"] == 250
    assert len(api.engine.state.completed_quests) == 1
    assert "2500" in view["dispatch"]
    assert model.generate.call_count == 1


def test_engineer_decline_or_timeout(game):
    view = engineer(game)
    play(game, "Подождать сутки")
    view = play(game, view["work_order"]["move"])
    view = play(game, view["work_order"]["actions"][0]["label"])
    assert view["work_order"]["minutes_left"] == 205
    game[0].engine._advance_time(205)
    after = reload(game)
    assert not after["work_order"] and "без выплаты" in after["dispatch"]
    assert after["character"]["credits"] == view["character"]["credits"]


@pytest.mark.parametrize("rep", [50, -50, 0])
def test_same_faction_price_on_display_checkout_and_text(game, rep):
    api, client, _, _ = game
    begin(game, "home")
    e = api.engine
    e.state.character["credits"] = 30000
    plain = next(
        x for x in client.get("/api/shop").get_json()["items"] if x["name"] == "Медпатч"
    )
    e.state.faction_reputation["NF8"] = rep
    panel = client.get("/api/factions").get_json()
    assert next(x for x in panel["local"] if x["name"] == "OPA")["score"] == rep
    offer = client.get("/api/shop").get_json()
    item = next(x for x in offer["items"] if x["id"] == plain["id"])
    assert item["price"] == int(plain["price"] * panel["modifier"])
    if rep:
        assert (item["price"] < plain["price"]) == (rep > 0)
    purchase = {"item_id": item["id"], "quote": item["price"]}
    assert (
        client.post("/api/shop/buy", json={**purchase, "quote": 1}).status_code == 409
    )
    response = client.post("/api/shop/buy", json=purchase).get_json()
    assert response["credits"] == 30000 - item["price"]
    alt = e._handle_mechanical_action({"type": "buy", "target": item["name"]})
    assert alt["price"] == item["price"]
    assert reload(game)["character"]["credits"] == 30000 - 2 * item["price"]


@pytest.mark.parametrize("role,bonus", [("home", 10), ("city", 5), ("tech", 0)])
def test_tenure_and_legacy_balance(game, role, bonus):
    view = start(game, role)
    assert view["corridor"]["season"]["budget"]["reserve"] == 160
    e = game[0].engine
    run = e.state.corridor
    data = e.kb.get_file("corridor_2387.json")
    base = season.rate(run, data)
    run["season"]["shifts"] = 15
    assert season.rate(run, data) == base + bonus
    del run["season"]["tenure"]
    assert reload(game)["corridor"]["season"]["budget"]["wage"] == base
