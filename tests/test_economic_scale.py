from copy import deepcopy

from src.systems import economic_ledger as ledger
from src.systems import ceres_treasury, economic_scale as scale, economy_audit, mineral_market, solar_exchange, supply
from tests.test_corridor import game  # noqa:F401
from tests.test_corridor_commerce import setup
from tests.test_solar_exchange import local, step


def standard(game):
    api, client, model, paths = game
    paths = {**paths, "economy_profile": True}
    api.engine = type(api.engine)(**paths)
    api, client, s, _, model, paths = setup((api, client, model, paths))
    assert s.economic_scale["id"] == "purchasing-power-2387-v1"
    return api, client, s, paths


def purchase(client, item):
    assert client.post("/api/shop/buy",json={"item_id":item["id"],"quote":item["price"]}).get_json()["success"]


def test_scale_affordability_and_shipped_vs_retail_food(game):
    api, client, s, _ = standard(game)
    b = client.get("/api/world").get_json()["price_scale"]
    assert b["price_per_day"] < b["district_day_wage"] < b["technician_shift"]
    assert b["district_month_base"] == 1728
    assert b["technician_month_base"] == 2880
    assert b["ration_pack_price"] == 60
    assert s.orbit["unit"] < 8 * b["ration_pack_price"]
    m = s.solar_exchange
    terms = m[mineral_market.KEY][ceres_treasury.KEY]["cfg"]
    assert terms["asset_value"] >= 12 * b["technician_month_base"]
    assert terms["prospects"][0]["survey_cost"] == 78400
    assert terms["prospects"][0]["survey_cost"] > 10 * m["cfg"]["retail"]["part_retail"]
    assert terms["opening"] > 3 * terms["prospects"][0]["survey_cost"]
    assert m["cfg"]["production"]["mars_crop_operating_cost"] == 3200
    assert economy_audit.inspect(s)["balanced"]


def test_a_sealed_lot_becomes_exactly_eight_paid_rations_and_no_buyback(game):
    api, client, s, _ = standard(game)
    step(api.engine, 120)
    local(api.engine,"deck")
    m = s.solar_exchange
    before = m["stock"]["belt_food"]
    s.character["credits"] += 1000  # starting funds for this developer test
    initial_cash = s.character["credits"]
    seller = m["cfg"]["operating_accounts"]["belt"]
    start_money = ledger.balance(s.economic_ledger,seller)
    totals = 0
    for n in range(9):
        item = next(i for i in client.get("/api/shop").get_json()["items"] if i["id"] == solar_exchange.RETAIL_ITEM)
        assert item["stock"] == before * 8 - n
        purchase(client,item)
        totals += item["price"]
        assert m["stock"]["belt_food"] == before - (1 if n < 8 else 2)
    assert m["loose_packs"]["belt"] == 7
    assert s.character["credits"] == initial_cash-totals
    assert ledger.balance(s.economic_ledger,seller) == start_money+totals
    assert economy_audit.inspect(s)["balanced"]
    assert client.post("/api/save",json={"slot_name":"split-selling"}).get_json()["success"]
    assert client.post("/api/load",json={"slot_name":"split-selling"}).get_json()["success"]
    assert api.engine.state.solar_exchange["loose_packs"]["belt"] == 7


def test_tokyo_retail_quotes_and_household_charges_use_separate_units(game):
    api, client, s, _ = standard(game)
    before = s.orbit["stock"]
    paid = 0
    for idx in range(3):
        item = next(i for i in client.get("/api/shop").get_json()["items"] if i.get("id") == "C_RATION_3D")
        assert item["stock"] == before * 8 - idx
        purchase(client,item)
        paid += item["price"]
    assert s.orbit["stock"] == before-1
    assert s.orbit["retail"]["loose"] == 5
    assert s.orbit["unit"] == 220
    # Verify both resale entry points do not pay unrelated legacy floor prices.
    slot = next(n for n,i in enumerate(s.inventory) if i.get("id") == "C_RATION_3D")
    assert client.post("/api/shop/sell",json={"index":slot}).status_code == 400
    assert "error" in api.engine._handle_mechanical_action({"type":"sell", "target":item["name"]})
    assert economy_audit.inspect(s)["balanced"]
    step(api.engine,120)
    assert any(k.startswith("household:") and row["amount"] > paid
               for k,row in s.economic_ledger["entries"].items()
               if row["payee"] == "Tokyo:district_kitchen_operating")


def test_standard_solar_trade_and_maintenance_survive_ten_years(game):
    api, client, s, _ = standard(game)
    m = s.solar_exchange
    step(api.engine,3650)
    totals = m["totals"]
    print("ECON-08 baseline:", totals, len(s.economic_ledger["entries"]))
    assert totals["received_belt_food"] > 1200
    assert totals["unloaded_earth_food"] > 200
    assert totals["tracked_repairs"] > 1300
    assert totals["received_mars_parts"] > 65
    assert totals["route_service_count"] >= 3


def test_reopening_an_old_slot_does_not_redominate_its_money(game):
    api, client, s, _, _, paths = setup(game)
    step(api.engine,355)
    old = deepcopy((s.economic_ledger,s.solar_exchange,s.orbit))
    assert client.post("/api/save",json={"slot_name":"old-money"}).get_json()["success"]
    api.engine = type(api.engine)(**{**paths,"economy_profile":True})
    assert client.post("/api/load",json={"slot_name":"old-money"}).get_json()["success"]
    s = api.engine.state
    assert not s.economic_scale
    assert old == (s.economic_ledger,s.solar_exchange,s.orbit)


def test_standard_survey_is_paid_from_scaled_budget_and_finances_new_ore(game):
    api, client, s, _ = standard(game)
    m = s.solar_exchange
    v = m[mineral_market.KEY]
    m["stock"]["belt_ore"] = m["opening"]["belt_ore"] = 9
    v["paused_sites"] = ["rim_cut","survey_spur"]
    step(api.engine,3650)
    t = v[ceres_treasury.KEY]
    assert t["survey_spend"] == 78400 + 104500
    assert ledger.balance(s.economic_ledger, ceres_treasury.SURVEY) > t["survey_spend"]
    opened = [r for r in t["program"].values() if r["status"]=="operating"]
    assert len(opened) == 2
    assert v["sites"]["survey_shaft_4"]["received"] > 0
    assert m["totals"]["tracked_repairs"] > 1300


def test_a_route_outage_raises_the_price_per_person_not_the_lot_size(game):
    api, client, s, paths = standard(game)
    step(api.engine,595)
    assert client.post("/api/save",json={"slot_name":"profile-route"}).get_json()["success"]
    quotes = []
    for blocked in ([], [["ROUTE-MC",600,630]]):
        api.engine = type(api.engine)(**paths)
        assert client.post("/api/load",json={"slot_name":"profile-route"}).get_json()["success"]
        api.engine.state.solar_exchange["cfg"]["closures"] = blocked
        step(api.engine,125)
        local(api.engine,"deck")
        trade = client.get("/api/world").get_json()["solar_trade"]
        assert trade["retail_packs"] == trade["food_stock"] * trade["packs_per_lot"]
        quote = next(i for i in client.get("/api/shop").get_json()["items"] if i["id"] == solar_exchange.RETAIL_ITEM)
        assert quote["price"] == trade["ration_price"]
        quotes.append((quote["price"],trade["food_stock"]))
    assert quotes == [(60,30),(72,12)],quotes
