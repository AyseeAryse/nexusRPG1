"""Exercise the archived Orbit supply loop through the same API as the browser."""

import json
from copy import deepcopy
from pathlib import Path

from src.core.engine import GameEngine
from src.systems import citylife, corridor, supply
from tests.test_corridor import game, play, reload
from tests.test_season import start


def pick(view, op):
    return next(a for a in view["orbit"]["actions"] if a["op"] == op)


def skip(view):
    return next(a["label"] for a in view["citylife"]["actions"] if a["op"] == "skip")


def test_tender_biography_and_delivery_after_save(game):
    api, client, model, _ = game
    view = start(game)
    memory = next(a for a in view["orbit"]["actions"] if a["op"].startswith("past"))
    view = play(game, memory["label"])
    payment = pick(view, "pay")
    old = view["character"]["credits"]
    view = play(game, payment["label"])
    assert view["character"]["credits"] == old - api.engine.state.orbit["bio"]["price"]
    assert client.post("/api/action", json={"action": payment["label"]}).get_json()["error"]

    before = api.engine._campaign_minute()
    proposed = client.post("/api/action/stream", json={"action": "Хочу помочь заявке OPA"}).get_json()
    assert proposed["proposals"]
    assert api.engine._campaign_minute() == before
    assert api.engine.state.orbit["support"] == ""
    tender = pick(view, "fastNF8")
    view = play(game, tender["label"])
    assert api.engine.state.orbit["support"] == "NF8"
    assert client.post("/api/action", json={"action": tender["label"]}).get_json()["error"]

    view = play(game, skip(view))
    market = api.engine.state.orbit
    transit = deepcopy(market)
    assert market["period"] == 1 and market["delivered"] == 0
    assert market["groups"][market["contract"]["owner"]]["id"] == "NF8"
    assert reload(game)["orbit"] == view["orbit"]
    assert api.engine.state.orbit == transit
    view = play(game, skip(view))
    market = api.engine.state.orbit
    assert market["period"] == 2
    assert market["delivered"] == transit["contract"]["qty"]
    assert market["stock"] == 12 + market["delivered"] + market["imports"] - market["used"]
    assert any("семьям" in line for line in market["news"])
    assert reload(game)["orbit"] == view["orbit"]


def test_ration_checkout_counts_each_success_and_rejects_sold_out(game):
    api, client, _, _ = game
    view = start(game)
    e = api.engine
    market = e.state.orbit
    market["stock"] = 2
    item = next(i for i in client.get("/api/shop").get_json()["items"] if i["id"] == market["item"])
    assert item["stock"] == 2 and supply.tariff(market) == 125
    money = e.state.character["credits"]
    assert client.post("/api/shop/buy", json={"item_id": item["id"], "quote": 1}).status_code == 409
    response = client.post("/api/shop/buy", json={"item_id": item["id"], "quote": item["price"]})
    assert response.status_code == 200
    assert response.get_json()["game_state"]["orbit"]["stock"] == 1
    assert e.state.character["credits"] == money - item["price"]

    view = play(game, pick(response.get_json()["game_state"], "ration")["label"])
    assert view["orbit"]["stock"] == 0
    assert e.state.character["credits"] == money - 2 * item["price"]
    assert e.state.orbit["sold"] == 2
    assert client.post("/api/shop/buy", json={"item_id": item["id"]}).status_code == 404
    assert reload(game)["orbit"]["stock"] == 0


def test_legacy_slot_gets_market_without_retroactive_bills(game):
    api, client, _, paths = game
    start(game)
    e = api.engine
    e._advance_time(7 * corridor.DAY)
    assert client.post("/api/save", json={"slot_name": "legacy"}).get_json()["success"]
    filename = Path(paths["saves_dir"]) / "legacy.json"
    old = json.loads(filename.read_text(encoding="utf-8"))
    old["state"].pop("orbit")
    filename.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    api.engine = GameEngine(**paths)
    view = client.post("/api/load", json={"slot_name": "legacy"}).get_json()["game_state"]
    s = api.engine.state
    assert s.game_time == old["state"]["game_time"]
    assert s.character["credits"] == old["state"]["character"]["credits"]
    assert s.corridor["season"] == old["state"]["corridor"]["season"]
    assert view["orbit"]["stock"] == 12 and s.orbit["period"] == 0
    assert s.orbit["next"] - citylife.day_at(api.engine._campaign_minute()) >= 5
    assert reload(game)["orbit"] == view["orbit"]
