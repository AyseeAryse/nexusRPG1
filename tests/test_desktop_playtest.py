"""Desktop entry-point/API acceptance: map, role art keys, and grounded trade."""

from tests.test_mvp import begin
from tests.test_corridor import game, play, reload


def visit(game, room):
    client = game[1]
    for _ in range(16):
        graph = client.get("/api/map/location").get_json()["district_graph"]
        route = graph["routes"][room]
        if not route["steps"]:
            return
        step = route["steps"][0]
        move = next(n["move"] for n in graph["nodes"] if n["id"] == step)
        play(game, move["label"])
    raise AssertionError("Route did not converge")


def test_desktop_entry_art_surface_and_move(game):
    start = begin(game, "tech")
    client = game[1]
    assert start["mvp"]["role_id"] == "tech"
    assert start["corridor"]["neighborhood"]["location_id"] == "bench"
    text = client.get("/").get_data(as_text=True)
    assert all(f'data-desktop-tab="{tab}"' in text for tab in ("scene", "map", "quests", "character", "inventory"))
    assert client.get("/static/js/desktop.js").status_code == 200
    assert client.get("/static/css/desktop.css").status_code == 200
    graph = client.get("/api/map/location").get_json()["district_graph"]
    assert graph["routes"]["cafe"]["steps"][0] == "porch"
    assert len(graph["routes"]["cafe"]["steps"]) > 1
    state = play(game, next(n["move"]["label"] for n in graph["nodes"] if n["id"] == "porch"))
    assert state["corridor"]["neighborhood"]["location_id"] == "porch"
    assert "jun" in {n["id"] for n in state["corridor"]["neighborhood"]["present"]}


def test_local_trader_validates_site_price_stock_and_persists(game):
    start = begin(game, "tech")
    client = game[1]
    assert not start["mvp"]["merchant"]
    assert client.get("/api/shop").status_code == 403
    assert client.post("/api/shop/buy", json={"item_id":"parts","quote":48}).status_code == 403
    visit(game,"depot")
    state = game[0].engine.get_full_state()
    merchant = state["mvp"]["merchant"]
    assert merchant["site"] == "depot" and merchant["open"]
    item = merchant["items"][0]
    assert item["stock"] > 0
    quote = item["price"]
    assert client.post("/api/shop/buy", json={"item_id":"parts","quote":quote-1}).status_code == 409
    bought = client.post("/api/shop/buy", json={"item_id":"parts","quote":quote}).get_json()
    assert bought["success"]
    after = bought["game_state"]
    assert after["character"]["credits"] == state["character"]["credits"] - quote
    assert after["mvp"]["merchant"]["items"][0]["stock"] == item["stock"] - 1
    assert any(x.get("id") == "district_parts" for x in client.get("/api/inventory").get_json())
    assert reload(game)["mvp"]["merchant"] == after["mvp"]["merchant"]
    assert client.post("/api/shop/sell",json={"index":0}).status_code == 403


def test_playtest_has_its_own_entry_and_old_modes_remain(game):
    html = game[1].get("/").get_data(as_text=True)
    assert html.index('id="start-mvp"') < html.index('id="season-mode"')
    assert 'id="screen-mvp-start"' in html
    for role in ("home", "tech", "city"):
        assert f"beginNewGame('mvp/{role}')" in html
        assert f"beginNewGame('corridor/{role}')" in html
    assert 'id="start-critical-shipment"' in html
    assert 'value="corridor"' in html and 'value="season450"' in html and 'value="season"' in html


def test_map_lock_explains_access_without_granting_route(game):
    begin(game, "tech")
    graph = game[1].get("/api/map/location").get_json()["district_graph"]
    room = next(node for node in graph["nodes"] if node["id"] == "archive")
    assert room["locked"] and "сотрудника бюро" in room["access_hint"]
    assert room["move"] is None and "archive" not in graph["routes"]
    assert next(node for node in graph["nodes"] if node["id"] == "bench")["access_hint"] == ""


def test_repair_feedback_separates_two_closed_requests_from_arrival(game):
    from src.systems import mvp
    from tests.test_mvp import action, response

    view = begin(game, "tech")
    view = play(game, action(view, mvp.READ))
    view = play(game, action(view, mvp.WAIT))
    before = view["character"]["credits"]
    ticket = action(view, mvp.ROLES["tech"]["verb"])
    result = response(game, ticket)
    assert "двух заявок" in result["narrative"]
    assert "Груз всё равно ждём к 6-му дню" in result["narrative"]
    assert "Время: 2 ч · Выплата: +45 ₡" in result["narrative"]
    assert result["game_state"]["character"]["credits"] == before + 45
    assert reload(game)["character"]["credits"] == before + 45
    assert "error" in response(game, ticket)
    assert reload(game)["character"]["credits"] == before + 45
