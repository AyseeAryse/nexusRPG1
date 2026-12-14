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
