from src.systems import earth_spares, economic_ledger as ledger, mars_water_recovery as water
from src.systems import solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def configure(game, monkeypatch, enabled=True):
    monkeypatch.setenv("NEXUS_ECONOMY_PRESET", "solar-living-2387")
    monkeypatch.setenv(water.SETTLEMENT_FLAG, "1" if enabled else "0")
    api, client, s, _ = standard(game)
    return api.engine, client, s


def book(client):
    return next((b for b in client.get("/api/world/public-accounts").get_json()["books"]
                 if b["id"] == "white_garden_water"), None)


def test_real_pumping_cost_inside_the_same_harvest_payment(game, monkeypatch):
    e, client, s = configure(game, monkeypatch)
    m, j = s.solar_exchange, s.economic_ledger
    assert j["accounts"][water.SOURCE]["opening"] == j["accounts"][water.POWER]["opening"] == 0
    step(e, 120)
    ref = f"solar:harvest:{m['last_day']}"
    incoming, outgoing = j["entries"][ref], j["entries"][ref + ":pump-settled"]
    assert incoming["amount"] == 1040 and outgoing["amount"] == 480
    assert outgoing["payer_before"] == incoming["payee_after"] == 1040
    assert ledger.balance(j, water.SOURCE) == 560 and ledger.balance(j, water.POWER) == 480
    water.settle(s, m, incoming, incoming["minute"])
    assert m[water.SETTLEMENT] == {"services": 1, "gross": 1040, "paid": 480}
    local(e, "farm")
    b = book(client)
    assert b["balanced"] and b["utility_reconciled"]
    assert b["utility_position"] == {"services": 1, "gross": 1040, "paid": 480,
        "net": 560, "minimum": 6240, "budget_limit": 0, "compatible_unbooked": 6,
        "available": 0, "pending": 0, "disbursed": 0}
    assert water.POWER not in repr(b) and water.SOURCE not in repr(b)
    assert "Оплаченные насосы и технические смены" in repr(b["payment_types"])
    line = client.post("/api/action", json={"action":"Читаю публичные бюджеты"}).get_json()["narrative"]
    assert "на насосы и смены: 480 ₡" in line
    assert e.save_game("utility-paid")["success"]
    monkeypatch.setenv(water.SETTLEMENT_FLAG, "0")
    assert e.load_game("utility-paid")["success"]
    assert book(client) == b
    entries = e.state.economic_ledger["entries"]
    k = ref + ":pump-settled"
    entries[k] = {**entries[k], "minute": entries[k]["minute"] + 1}
    wrong = book(client)
    assert wrong["balanced"] and not wrong["utility_reconciled"]
    assert "utility_position" not in wrong
    local(e, "deck")
    assert book(client) is None


def test_net_cash_can_bridge_smaller_physical_invoice_but_not_larger_one(game, monkeypatch):
    monkeypatch.setenv("NEXUS_MARS_RECLAIM_PILOT", "0")
    monkeypatch.setenv("NEXUS_MARS_MATERIAL_RECOVERY_PILOT", "0")
    e, client, s = configure(game, monkeypatch)
    m, j = s.solar_exchange, s.economic_ledger
    cfg = m["cfg"]
    m["stock"]["mars_parts"] = m["opening"]["mars_parts"] = 14
    cfg["closures"] = [["ROUTE-MC", 0, 600], ["ROUTE-EM", 0, 520]]
    step(e, 520)
    lane = next(x for x in cfg["lanes"] if x["id"] == earth_spares.LANE)
    buyer = cfg["operating_accounts"]["mars"]
    floor = earth_spares.terms(m)[-1]
    invoice = lane["unit_price"] + lane["freight"]
    assert m[water.SETTLEMENT]["services"] == 14
    assert m[water.SETTLEMENT]["gross"] == 14560 and ledger.balance(j, water.SOURCE) == 7840
    assert water.split(s, m, buyer, invoice - 1601, invoice) == 0
    assert water.split(s, m, buyer, invoice - 1600, invoice) == 1600
    ledger.open_account(j, "fixture:old-power", 0, "Existing commitments")
    ledger.transfer(j, "fixture:bill", buyer, "fixture:old-power",
                    ledger.balance(j, buyer) - floor - invoice + 1550, e._campaign_minute(),
                    "Оплачены старые обязательства", "fixture")
    step(e, 20)
    row = next((x for x in m["orders"] if x.get("water_recovery")), None)
    assert row, (m["reports"][-1].get("garden_docket"), [(r["cargo"],r.get("water_recovery")) for r in m["orders"]], m["reports"][-1]["crop"], ledger.balance(j, buyer), floor, m[water.SETTLEMENT], m["stock"]["earth_parts"])
    due = row["due"]
    assert row["qty"] == 1 and 0 < row["water_recovery"] <= 1550
    assert m["stock"]["earth_parts"] == 35 and m["stock"]["mars_parts"] == 0
    assert ledger.balance(j, earth_spares.SELLER) == 0
    local(e, "farm")
    p = book(client)["utility_position"]
    assert p["pending"] == row["water_recovery"] and p["disbursed"] == 0
    assert e.save_game("utility-escrow")["success"]
    step(e, due - m["last_day"])
    b = book(client)
    assert b["utility_position"]["pending"] == 0
    assert b["utility_position"]["disbursed"] == row["water_recovery"]
    assert ledger.balance(j, earth_spares.SELLER) == lane["unit_price"]
    assert e.load_game("utility-escrow")["success"]
    step(e, due - e.state.solar_exchange["last_day"])
    assert book(client) == b


def test_settings_do_not_backfill_existing_save_or_install_without_water(game, monkeypatch):
    e, _, s = configure(game, monkeypatch, False)
    assert water.SETTLEMENT not in s.solar_exchange
    assert e.save_game("legacy-water")["success"]
    monkeypatch.setenv(water.SETTLEMENT_FLAG, "1")
    assert e.load_game("legacy-water")["success"]
    assert water.SETTLEMENT not in e.state.solar_exchange
    monkeypatch.setenv("NEXUS_MARS_WATER_RECOVERY_PILOT", "0")
    e, _, s = configure(game, monkeypatch)
    assert water.KEY not in s.solar_exchange and water.POWER not in s.economic_ledger["accounts"]


def test_optional_matched_150_year_utility_costs(game, monkeypatch):
    import os
    import pytest
    if os.getenv("NEXUS_UTILITY_SOAK") != "150":
        pytest.skip("set NEXUS_UTILITY_SOAK=150 to compare real operating costs at scale")
    snapshots = {}
    for enabled in (False, True):
        e, _, s = configure(game, monkeypatch, enabled)
        for earlier, end in ((0, 100), (100, 150)):
            step(e, (end-earlier) * 365)
            m = s.solar_exchange
            snapshots[enabled,end] = {k:m["totals"].get(k,0) for k in
                                      ("made_mars_food", "unfed_mars", "unfed_belt", "received_earth_spares")}
            print("UTILITY", enabled, end, snapshots[enabled,end],
                  water.statement(s,m), "journal", len(s.economic_ledger["entries"]), flush=True)
            if enabled:
                data = water.statement(s,m)
                assert data["paid"] == data["services"] * 480 and data["net"] > 0
    assert snapshots[False,100] == snapshots[True,100]
    assert snapshots[False,150] == snapshots[True,150]
    assert data["compatible_unbooked"] == data["available"] == 0 and data["budget_limit"] > 0
