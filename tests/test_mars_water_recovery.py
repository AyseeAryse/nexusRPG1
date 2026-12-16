"""An earned utility reserve pays for one actual Earth–Mars greenhouse spare."""

from copy import deepcopy

from src.systems import earth_spares, economic_ledger as ledger, solar_exchange as trade
from src.systems import mars_water_recovery as water
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step

EARTH = "NEXUS_EARTH_SPARES_PILOT"
WATER = "NEXUS_MARS_WATER_RECOVERY_PILOT"


def test_utility_bridges_real_earth_spare_only_after_regular_lanes(game, monkeypatch):
    monkeypatch.setenv(EARTH, "1")
    monkeypatch.setenv(WATER, "1")
    api, client, s, _ = standard(game)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    cfg = m["cfg"]
    m["stock"]["mars_parts"] = m["opening"]["mars_parts"] = 7
    cfg["closures"].extend([["ROUTE-MC", 0, 600], ["ROUTE-EM", 0, 330]])
    step(e, 325)
    # Earned from actual paid harvests only, never a starting balance or a grant.
    assert j["accounts"][water.SOURCE]["opening"] == 0
    earned = ledger.balance(j, water.SOURCE)
    assert earned >= 7000
    assert not m["stock"]["mars_parts"] and m["stock"]["earth_parts"] == 36
    lane = next(row for row in cfg["lanes"] if row["id"] == earth_spares.LANE)
    buyer = cfg["operating_accounts"]["mars"]
    floor = earth_spares.terms(m)[-1]
    own = 5300
    ledger.open_account(j, "fixture:earlier-commitments", 0, "Ранее принятые обязательства")
    ledger.transfer(j, "fixture:earlier-spend", buyer, "fixture:earlier-commitments",
                    ledger.balance(j, buyer) - floor - own, e._campaign_minute(),
                    "Оплачены прежние обязательства", "fixture")
    assert not trade.shipment_quote(m, s, lane, 0)
    price = lane["unit_price"] + lane["freight"]
    assert trade.shipment_quote(m, s, lane, 4) is None  # utility must preserve six service cycles
    assert ledger.balance(j, water.SOURCE) == earned  # repeated quote is free
    assert client.post("/api/save", json={"slot_name":"pre-water"}).get_json()["success"]
    for _ in range(3):
        step(e, 5)
        if m[water.KEY]["orders"]:
            break
    assert m[water.KEY]["orders"] == 1, (m["last_day"], m["epoch"], m["reports"][-1])
    out = next(row for row in m["orders"] if row.get("water_recovery"))
    event = out["id"]
    assert out["qty"] == 1 and out["due"] == out["sent"] + 60
    actual_own = j["entries"][event + ":reserve"]["amount"]
    contribution = j["entries"][event + water.LEG]["amount"]
    assert actual_own == own + m["reports"][-1]["mars_rations"]["paid"]
    assert 0 < contribution == price - actual_own < price - own  # quote at booking, not earlier estimate
    assert ledger.balance(j, buyer) >= floor
    assert ledger.balance(j, earth_spares.SELLER) == 0
    assert event + ":value" not in j["entries"]
    assert m["stock"]["earth_parts"] == 35 and m["stock"]["mars_parts"] == 0
    assert m[water.KEY]["arrived"] == 0
    local(e,"farm")
    public = client.get("/api/world").get_json()
    assert public["solar_trade"]["water_recovery"] == {"shipped": 1, "arrived": 0, "limit": 6}
    assert "Водная служба Белого Сада" in repr(public["solar_news"])
    assert water.SOURCE not in repr(public)
    assert client.post("/api/save", json={"slot_name": "water-in-flight"}).get_json()["success"]
    step(e,60)
    assert m[water.KEY]["arrived"] == 1
    assert ledger.balance(j, earth_spares.SELLER) == lane["unit_price"]
    assert j["entries"][event + ":freight"]["amount"] == lane["freight"]
    assert m[water.KEY]["paid"] == contribution
    assert m["totals"]["used_mars_parts"] == 8  # accepted spare fed an actual harvest
    first = deepcopy((m, j))
    assert client.post("/api/load", json={"slot_name":"water-in-flight"}).get_json()["success"]
    for days in (20, 40):
        step(e,days)
    assert (e.state.solar_exchange, e.state.economic_ledger) == first
    assert api.engine.state.solar_exchange[water.KEY]["orders"] == 1


def test_eligibility_reserves_caps_and_preserves_legacy(game, monkeypatch):
    monkeypatch.setenv(EARTH, "1")
    monkeypatch.delenv(WATER, raising=False)
    api, client, s, _ = standard(game)
    assert water.KEY not in s.solar_exchange
    assert client.post("/api/save", json={"slot_name": "old-water"}).get_json()["success"]
    monkeypatch.setenv(WATER, "1")
    assert client.post("/api/load", json={"slot_name": "old-water"}).get_json()["success"]
    assert water.KEY not in api.engine.state.solar_exchange
    api, _, s, _ = standard(game)
    m, j = s.solar_exchange, s.economic_ledger
    buyer = m["cfg"]["operating_accounts"]["mars"]
    amount = 6680
    assert water.split(s, m, buyer, -10, amount) == 0  # no paid past harvests
    # Unit fixture supplies previously booked receipts, not a transfer in game logic.
    ledger.transfer(j, "fixture:historic-water", buyer, water.SOURCE, 30000, 0, "Оплаченные услуги", "fixture")
    assert water.split(s, m, buyer, -10, amount) == amount
    assert water.split(s, m, buyer, amount - 1, amount) == 1
    assert water.split(s, m, buyer, amount, amount) == 0
    policy, life = m["cfg"][water.KEY], m[water.KEY]
    life["orders"] = policy["max_orders"]
    assert water.split(s, m, buyer, -1, amount) == 0
    life.update(orders=1, last_day=m["last_day"] - policy["cooldown_days"] + 1)
    assert water.split(s, m, buyer, -1, amount) == 0
    life["last_day"] -= 1
    assert water.split(s, m, buyer, -1, amount) == amount
    harvest = m["cfg"]["production"]["mars_crop_operating_cost"]
    ledger.open_account(j, "fixture:fixed-costs", 0, "Принятые постоянные расходы")
    ledger.transfer(j, "fixture:fixed-costs", buyer, "fixture:fixed-costs",
                    ledger.balance(j, buyer) - harvest + 1, 0, "Расходы", "fixture")
    assert water.split(s, m, buyer, -1, amount) == 0


def test_optional_150_year_matched_replay(game, monkeypatch):
    import os

    import pytest

    if os.getenv("NEXUS_WATER_SOAK") != "150":
        pytest.skip("set NEXUS_WATER_SOAK=150 for the paired century-scale replay")
    for flag in (EARTH, "NEXUS_AGROLUNA_PILOT", "NEXUS_MARS_RECLAIM_PILOT"):
        monkeypatch.setenv(flag,"1")
    results = {}
    for enabled in (False, True):
        monkeypatch.setenv(WATER, "1" if enabled else "0")
        api, _, s, _ = standard(game)
        e, m = api.engine, s.solar_exchange
        for y0, y1 in ((0, 80), (80, 100), (100, 150)):
            step(e, (y1 - y0) * 365)
            if y1 == 80:
                assert m["totals"].get("received_earth_spares",0) == 0
                assert not m.get(water.KEY,{}).get("orders")
        results[enabled] = (deepcopy(m["totals"]), m["stock"]["earth_parts"])
        if enabled:
            assert 0 < m[water.KEY]["arrived"] <= m["cfg"][water.KEY]["max_orders"]
            assert m[water.KEY]["reserved"] == m[water.KEY]["paid"] > 0
    (old, old_reserve), (new, new_reserve) = results[False], results[True]
    assert new["made_mars_food"] > old["made_mars_food"]
    assert new["unfed_mars"] < old["unfed_mars"]
    assert new["unfed_belt"] < old["unfed_belt"]
    assert new_reserve < old_reserve  # finite physical stock, not sustainable production
