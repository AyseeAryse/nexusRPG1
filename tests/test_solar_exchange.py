import json
from copy import deepcopy

from src.systems import economic_ledger as ledger, economy_audit, ledger_storage
from src.systems import polar_procurement as polar, ration_finance as ration, solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_corridor_commerce import setup

DAY = 1440


def step(e, days):
    e._advance_time(days * DAY)
    report = economy_audit.inspect(e.state)
    assert report["balanced"], report["checks"]


def local(e, zone_id):
    geo, zone = next((g, z) for g, z in e.streets.items() if z["key"] == zone_id)
    e._set_local_start(geo, zone["sites"][0]["rooms"][0]["address"])


def snap(e):
    s = e.state
    return deepcopy((s.solar_exchange, s.economic_ledger, s.orbit, s.citylife["lunar_filters"]))


def move_and_buy(api, client):
    local(api.engine, "deck")
    data = client.get("/api/world").get_json()
    offer = client.get("/api/shop").get_json()
    item = next(i for i in offer["items"] if i["id"] == trade.RETAIL_ITEM)
    assert item["price"] == data["solar_trade"]["ration_price"]
    s = api.engine.state
    m = s.solar_exchange
    cash = s.character["credits"]
    stock = m["stock"]["belt_food"]
    buyer = m["cfg"]["operating_accounts"]["belt"]
    balance = ledger.balance(s.economic_ledger, buyer)
    assert client.post("/api/shop/buy", json={"item_id":trade.RETAIL_ITEM,"quote":item["price"] + 1}).status_code == 409
    bought = client.post("/api/shop/buy",json={"item_id":trade.RETAIL_ITEM,"quote":item["price"]})
    assert bought.status_code == 200
    assert s.character["credits"] == cash - item["price"]
    assert m["stock"]["belt_food"] == stock - 1
    assert ledger.balance(s.economic_ledger, buyer) == balance + item["price"]
    inv = next(i for i, r in enumerate(s.inventory) if r.get("id") == trade.RETAIL_ITEM)
    assert client.post("/api/shop/sell", json={"index":inv}).status_code == 400
    assert "error" in api.engine._handle_mechanical_action({"type":"sell","target":item["name"]})
    assert api.engine._handle_mechanical_action({"type":"buy","target":item["name"]})["success"]
    assert m["stock"]["belt_food"] == stock - 2
    assert economy_audit.inspect(s)["balanced"]
    s.character["specialization"] = "SPEC_PILOT"
    assert "Диспетчерский" in client.get("/api/world").get_json()["solar_trade"]["role_note"]
    assert "Диспетчерский" in api.engine._build_system_prompt("Читаю торговую сводку")
    assert all(key not in repr(data) for key in (trade.ESCROW, buyer, ration.KITCHEN, polar.MAINTENANCE))
    return item["price"], stock


def test_30_days_of_route_closure_change_real_price_from_same_save(game):
    api, client, s, _, model, paths = setup(game)
    e = api.engine
    step(e, 595)
    assert client.post("/api/save", json={"slot_name":"before-route-closure"}).get_json()["success"]
    cases = {}
    for name, closed in [("normal", []), ("closed", [["ROUTE-MC", 600, 630]])]:
        api.engine = type(e)(**paths)
        assert client.post("/api/load", json={"slot_name":"before-route-closure"}).get_json()["success"]
        c = api.engine
        s = c.state
        m = s.solar_exchange
        m["cfg"]["closures"] = closed
        step(c, 5)
        r = next(r for r in m["reports"] if r["day"] == m["epoch"] + 600)
        prior = m["stock"]["belt_food"]
        if closed:
            assert r["closed"] == ["ROUTE-MC"]
            assert all(o["route"] != "ROUTE-MC" for o in r["sent"])
            local(c, "deck")
            public = client.get("/api/world").get_json()["solar_news"]
            assert any("нет отправлений" in row["text"] for row in public)
        else:
            assert any(o["route"] == "ROUTE-MC" for o in r["sent"])
        step(c, 120)
        price, stock = move_and_buy(api, client)
        cases[name]=(price,stock,prior)
        step(c, 420)
        assert m["stock"]["belt_food"] > 12
    assert cases["normal"] == (8, 30, 30)
    assert cases["closed"] == (10, 12, 30)
    model.generate.assert_not_called()


def test_ten_years_and_reloads_do_not_turn_trade_into_free_stock(game):
    api, client, _, _, model, paths = setup(game)
    assert client.post("/api/save", json={"slot_name":"trade-start"}).get_json()["success"]
    results = []
    for chunks in ([3650], [5, 395, 720, 705, 725, 1100]):
        assert sum(chunks) == 3650
        api.engine = type(api.engine)(**paths)
        assert client.post("/api/load", json={"slot_name":"trade-start"}).get_json()["success"]
        e = api.engine
        for d in chunks:
            step(e, d)
            assert client.post("/api/save", json={"slot_name":"trade-mid"}).get_json()["success"]
            before = snap(e)
            assert client.post("/api/load", json={"slot_name":"trade-mid"}).get_json()["success"]
            assert snap(e) == before
        m = e.state.solar_exchange
        totals = m["totals"]
        assert len(m["orders"]) < 40
        assert len(m["reports"]) <= trade.REPORT_LIMIT
        assert totals["received_belt_food"] > 1600
        assert totals["received_earth_food"] > 250
        assert totals["received_moon_parts"] > 75 and totals["tracked_repairs"] > 1500
        assert totals["received_belt_scrap"] > 70 and m["stock"]["belt_ore"] < m["opening"]["belt_ore"]
        assert m["stock"]["mars_food"] <= m["cfg"]["production"]["mars_storage_limit"]
        j = e.state.economic_ledger
        assert totals["route_service_count"] > 3
        assert ledger.balance(j, trade.ROUTE_SERVICE) > 0
        assert ledger.balance(j, trade.AGRO_OPERATIONS) > 1000
        assert ledger.balance(j, trade.BELT_OPERATIONS) > 1000
        assert all(ledger.balance(j, n) > j["accounts"][n]["opening"] for n in m["cfg"]["operating_accounts"].values())
        assert len(ledger_storage.pack(j)[ledger_storage.KEY]) > 20
        results.append(snap(e))
    assert results[0] == results[1]
    model.generate.assert_not_called()


def test_contract_payment_follows_physical_arrival_not_booking(game):
    api, _, s, _, _, _ = setup(game)
    e = api.engine
    step(e, 120)
    m = s.solar_exchange
    lane = next(r for r in m["orders"] if (r["origin"], r["destination"]) == ("mars", "belt"))
    assert lane["due"] - lane["sent"] == 100
    event = lane["id"]
    j = s.economic_ledger
    assert event+":reserve" in j["entries"] and event+":value" not in j["entries"]
    step(e, 95)
    assert m["totals"].get("received_belt_food", 0) == 0
    step(e, 5)
    assert j["entries"][event+":value"]["minute"] == trade.moment(lane["due"])
    assert j["entries"][event+":freight"]["amount"] == lane["freight"]
    assert m["totals"]["received_belt_food"] == lane["qty"]


def test_no_retroactive_posts_on_upgrade_of_old_save(game):
    api, _, _, _, _, _ = setup(game)
    e = api.engine
    step(e, 85)
    path = e._save_path("old-trade")
    e.save_game("old-trade")
    from pathlib import Path
    p = Path(path)
    old = json.loads(p.read_text())
    old["state"].pop(trade.KEY)
    journal = ledger_storage.unpack(old["state"]["economic_ledger"])
    for key in (trade.ESCROW, trade.AGRO_OPERATIONS, trade.BELT_OPERATIONS, trade.ROUTE_SERVICE,
                "SC7:white_garden_cooperative", "Ceres:station_workshop_cooperative"):
        journal["accounts"].pop(key)
    old["state"]["economic_ledger"] = journal
    p.write_text(json.dumps(old))
    assert e.load_game("old-trade")["success"]
    s = e.state
    assert s.solar_exchange["epoch"] == e._campaign_minute() // DAY
    step(e, 100)
    assert not s.solar_exchange["active"]
    assert not any(k.startswith("solar:") for k in s.economic_ledger["entries"])


def test_lunar_cash_cannot_replace_missing_parts(game):
    api, client, s, _, _, paths = setup(game)
    m = s.solar_exchange
    # Demonstrate a supported starting posture without a physical reserve;
    # later parts must arrive on ROUTE-LB, not via synthetic funding.
    m["opening"]["moon_parts"] = m["stock"]["moon_parts"] = 0
    assert client.post("/api/save", json={"slot_name":"no-lunar-parts"}).get_json()["success"]
    step(api.engine, 120)
    assert trade.repair_capacity(s, 3) == 0
    base = s.citylife[polar.KEY]
    block = s.citylife["blocks"]
    assert base["repair_orders"][f"{polar.KEY}:repair:{block}"]["funded"] == 0
    assert ledger.balance(s.economic_ledger, polar.MAINTENANCE) > 0
    assert s.citylife["lunar_filters"]["reports"][-1]["missing_repair_inputs"] > 0
    step(api.engine, 180)
    assert m["totals"]["received_moon_parts"] > 0
    assert m["totals"]["tracked_repairs"] > 0
    assert m["totals"]["unloaded_earth_food"] > 0
