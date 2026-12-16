from copy import deepcopy

from src.systems import economic_ledger as ledger, lunar_filters, market_network as network
from src.systems import ration_finance as ration
from tests.test_corridor import game  # noqa: F401
from src.systems import economy_audit, heir_freight, household_charges

DAY = 1440


def setup(game):
    api, client, model, paths = game
    assert client.post("/api/character/create", json={"origin": heir_freight.ORIGIN, "age": 27}).status_code == 200
    api.engine.state.id = "econ03-charter-2387"
    assert client.post("/api/game/start", json={"name": "Рэй"}).status_code == 200
    e = api.engine
    s = e.state
    m = s.citylife[network.KEY]
    zone = next(z for z in e.streets.values() if z["key"] == "ind")
    geo = next(k for k, v in e.streets.items() if v is zone)
    e._set_local_start(geo, zone["sites"][0]["rooms"][0]["address"])
    return api, client, s, m, model, paths


def accounts(s, m):
    assert ledger.reconcile(s.economic_ledger)
    audit = economy_audit.inspect(s)
    assert audit["balanced"], audit["checks"]
    assert m["initial_modules"] + m["produced"] == m["available_modules"] + m["in_transit"] + m["received"]
    assert m["initial_cores"] == m["cores"] + m["produced"]
    o = s.orbit
    assert o["stock"] == 12 + o["delivered"] + o["imports"] - o["used"] - o["sold"]
    assert o["made"] == o["delivered"] + o.get("cancelled", 0) + (o["contract"] or {}).get("qty", 0)
    assert ledger.balance(s.economic_ledger, ration.ESCROW) == (o["contract"] or {}).get("payment", 0)
    order = m["order"]
    assert ledger.balance(s.economic_ledger, network.ESCROW) == (order["total"] if order else 0)
    assert all(r["filter_points"] + r["food_points"] <= r["capacity"] for r in m["reports"])
    f = s.citylife[lunar_filters.KEY]
    assert f["initial"] + f["received"] + f["remanufactured"] == f["issued"] + f["stock"]
    assert f["received"] >= m["received"]


def test_contention_changes_rations_and_lunar_arrival_from_same_save(game):
    api, client, s, m, _, paths = setup(game)
    for group in s.orbit["groups"]:
        group["capacity"] = 12
    api.engine._advance_time(10 * DAY)
    assert s.orbit["contract"]["qty"] > 6
    # A planned replacement crosses the reorder point without injecting stock.
    m["policy"]["lunar"]["reorder_at_or_below"] = 12
    area = s.citylife["districts"]["ind"]
    for firm in area["firms"]:
        firm["queue"] = 0
    assert client.post("/api/save", json={"slot_name": "dock-fork"}).get_json()["success"]
    outcomes = {}
    for name, reorder in (("filter_loading", 15), ("no_filter_loading", 20)):
        api.engine = type(api.engine)(**paths)
        assert client.post("/api/load", json={"slot_name": "dock-fork"}).get_json()["success"]
        e = api.engine
        s = e.state
        m = s.citylife[network.KEY]
        m["next_order"] = m["epoch"] + reorder
        paid = s.orbit["contract"]["placed"]
        e._advance_time(5 * DAY)
        report = client.get("/api/world").get_json()
        assert report["cargo_news"]
        card = report["market"]
        assert card["local"]["stock"] == report["supply_news"][-1]["stock"]
        assert card["local"]["tariff_change"] == report["supply_news"][-1]["tariff"] - 100
        assert "economic_ledger" not in client.get("/api/state").get_json()
        assert not any(k in repr(report["cargo_news"]) for k in (network.BUYER, network.ESCROW, network.CARRIER))
        outcomes[name] = (report["supply_news"][-1]["tariff"], report["supply_news"][-1]["stock"])
        j = s.economic_ledger
        if reorder == 15:
            assert m["in_transit"] == 2 and m["received"] == 0
            assert not any(k.endswith(":received") for k in j["entries"] if k.startswith("corridor:filters"))
            assert f"{ration.KEY}:delivery:{paid}" not in j["entries"]
            assert report["supply_news"][-1]["dock_delayed"]
            assert "не прошли перегрузку" in report["cargo_news"][-1]["text"]
            e._advance_time(5 * DAY)
            assert m["received"] == 2 and not m["in_transit"]
            assert f"{ration.KEY}:delivery:{paid}" in j["entries"]
        else:
            assert f"{ration.KEY}:delivery:{paid}" in j["entries"]
        accounts(s, m)
    print("Dock fork", outcomes)
    assert outcomes["filter_loading"][1] < outcomes["no_filter_loading"][1]
    assert outcomes["filter_loading"][0] > outcomes["no_filter_loading"][0]


def test_30_day_closure_and_year_are_reproducible(game):
    api, client, s, m, model, paths = setup(game)
    m["policy"]["closures"] = [[15, 45]]
    assert client.post("/api/save", json={"slot_name": "closed-terminal"}).get_json()["success"]
    forks = []
    for step in ([365], [10, 5, 5, 5, 5, 5, 5, 5] + [7] * 45 + [5]):
        assert sum(step) == 365
        api.engine = type(api.engine)(**paths)
        assert client.post("/api/load", json={"slot_name": "closed-terminal"}).get_json()["success"]
        e = api.engine
        s = e.state
        m = s.citylife[network.KEY]
        for days in step:
            e._advance_time(days * DAY)
            accounts(s, m)
            if e._campaign_minute() // DAY - m["epoch"] == 40:
                assert all(row["capacity"] == 0 for row in m["reports"])
                assert m["in_transit"] == 0
                assert s.orbit["short"] > 0
                assert client.get("/api/world").get_json()["cargo_news"]
        j = s.economic_ledger
        assert not any(
            (r["id"].endswith(":voyage") or r["id"].startswith(f"{ration.KEY}:delivery:"))
            and m["epoch"] + 15 <= r["minute"] // DAY < m["epoch"] + 45
            for r in j["entries"].values()
        )
        assert m["received"] > 0
        assert not s.orbit.get("stock", -1) < 0
        assert client.post("/api/save", json={"slot_name": "resumed-terminal"}).get_json()["success"]
        before = deepcopy((j, m, s.orbit, s.citylife[lunar_filters.KEY]))
        assert client.post("/api/load", json={"slot_name": "resumed-terminal"}).get_json()["success"]
        s = api.engine.state
        assert (s.economic_ledger, s.citylife[network.KEY], s.orbit, s.citylife[lunar_filters.KEY]) == before
        forks.append(before)
    assert forks[0] == forks[1]
    j = forks[0][0]
    assert any(r["payee"] == ration.KITCHEN and r["id"].startswith("household:") for r in j["entries"].values())
    assert any(r["payee"].endswith(":earmarked_filter_maintenance")
               and r["id"].startswith("household:") for r in j["entries"].values())
    print("Closed year: goods, finance lines:", forks[0][1]["received"], len(forks[0][0]["entries"]))
    model.generate.assert_not_called()


def test_timeout_releases_escrow_without_receipt_or_extra_goods(game):
    api, _, s, m, _, _ = setup(game)
    m["policy"]["closures"] = [[15, 50]]
    m["policy"]["food_max_wait_days"] = 10
    m["policy"]["lunar"]["arrears_limit_days"] = 10
    m["policy"]["lunar"]["reorder_at_or_below"] = 12
    api.engine._advance_time(10 * DAY)
    order = s.orbit["contract"].copy()
    api.engine._advance_time(15 * DAY)
    j = s.economic_ledger
    assert j["entries"][f"{ration.KEY}:return:{order['placed']}"]["amount"] == order["payment"]
    assert f"{ration.KEY}:delivery:{order['placed']}" not in j["entries"]
    assert s.orbit["cancelled"] == order["qty"]
    order_ref = f"corridor:filters:{m['epoch'] + 15}"
    assert j["entries"][order_ref + ":expired"]["amount"] == m["policy"]["lunar"]["invoice_total"]
    assert order_ref + ":modules" not in j["entries"]
    assert m["available_modules"] == m["initial_modules"]
    accounts(s, m)


def test_passports_separate_countries_from_alliance_and_reconcile_household_debt(game):
    _, _, s, m, _, _ = setup(game)
    j = s.economic_ledger
    grants = [r for r in j["entries"].values() if r["id"].startswith("corridor:grant:")]
    assert len(grants) == 5
    assert {r["payer"].split(":")[0] for r in grants} == {"JP", "US", "CN", "RU", "IN"}
    assert sum(r["amount"] for r in grants) == ledger.balance(j, network.BUYER)
    for grant in grants:
        source = j["accounts"][grant["payer"]]
        assert source["balance"] == 0 and source["basis"]
    home = {}
    assert household_charges.collect(s, "ind", 3, home, "food", 65, 20, 101, 505) == (20, 45)
    assert home["service_debts"]["food"] == {"since": 505, "principal": 45}
    assert household_charges.collect(s, "ind", 3, home, "food", 0, 60, 102, 510) == (45, 0)
    assert j["entries"]["household:ind:3:food:102"]["reference"] == "ind:food:since:505"
    assert not home["service_debts"]
    assert household_charges.collect(s, "hub", 1, home, "filters", 80, 30, 102, 510) == (30, 50)
    assert ledger.balance(j, household_charges.CLINIC) == 30
    accounts(s, m)


def test_credit_is_finite_and_repaid_only_after_receipt(game):
    api, client, s, m, _, paths = setup(game)
    j = s.economic_ledger
    m["policy"]["lunar"]["reorder_at_or_below"] = 12
    ledger.transfer(j, "test:carrier:commitment", network.CARRIER, network.CREW, 170,
                    api.engine._campaign_minute(), "Другая контрактная работа", "test:signed")
    client.post("/api/save", json={"slot_name": "carrier-before-finance"})
    for limit in (40, 160):
        api.engine = type(api.engine)(**paths)
        assert client.post("/api/load", json={"slot_name": "carrier-before-finance"}).get_json()["success"]
        s = api.engine.state
        m = s.citylife[network.KEY]
        j = s.economic_ledger
        m["policy"]["credit"]["draw_cap"] = limit
        api.engine._advance_time(15 * DAY)
        order = m["order"]
        ref = order["id"]
        if limit == 40:
            assert not m["in_transit"]
            assert ref + ":draw" not in j["entries"]
            assert ledger.balance(j, network.LENDER) == 400
        else:
            assert m["in_transit"] == 2
            assert order["credit"]["principal"] == 132
            assert ref + ":principal" not in j["entries"]
            assert ledger.balance(j, network.LENDER) == 268
            assert client.post("/api/save", json={"slot_name": "carrier-with-loan"}).get_json()["success"]
            assert client.post("/api/load", json={"slot_name": "carrier-with-loan"}).get_json()["success"]
            s = api.engine.state
            j = s.economic_ledger
            api.engine._advance_time(5 * DAY)
            assert j["entries"][ref + ":received"]["amount"] == 134
            assert j["entries"][ref + ":principal"]["payer"] == network.ESCROW
            assert j["entries"][ref + ":principal"]["minute"] == j["entries"][ref + ":received"]["minute"]
            assert ledger.balance(j, network.LENDER) == 404
        accounts(s, s.citylife[network.KEY])

def test_production_uses_existing_cash_and_cores(game):
    api, _, s, m, _, _ = setup(game)
    spec = m["policy"]["production"]
    spec["start_below"] = m["available_modules"]
    m["policy"]["lunar"]["reorder_at_or_below"] = 12
    before = m["cores"]
    api.engine._advance_time(15 * DAY)
    assert m["cores"] == before  # No sales revenue yet at the production cutoff.
    api.engine._advance_time(5 * DAY)
    assert m["cores"] == before - spec["batch_quantity"]
    j = s.economic_ledger
    assert ledger.balance(j, spec["materials_destination"]) == spec["batch_quantity"] * spec["energy_and_labor_per_unit"]
    accounts(s, m)
