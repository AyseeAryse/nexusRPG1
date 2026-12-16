from copy import deepcopy

from src.systems import (economic_scale as scale, economic_ledger as ledger,
                         mars_material_recovery as materials, mars_preventive_service as service)
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


FLAG = "NEXUS_MARS_PREVENTIVE_SERVICE_PILOT"


def scenario(game, monkeypatch):
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    monkeypatch.setenv(FLAG, "1")
    api, client, s, _ = standard(game)
    m = s.solar_exchange
    m["stock"]["mars_parts"] = m["opening"]["mars_parts"] = 1
    m["cfg"]["closures"].extend((["ROUTE-MC", 0, 193], ["ROUTE-EM", 0, 193]))
    return api.engine, client, s, m


def test_paid_extension_uses_same_part_and_scraps_it_once_after_reload(game, monkeypatch):
    e, client, s, m = scenario(game, monkeypatch)
    step(e, 120)
    b, j = m[service.KEY], s.economic_ledger
    assert b == {"due": m["epoch"] + 150, "paid":1, "reused":0, "expired":0, "retired":0}
    assert m["stock"]["mars_parts"] == m[materials.KEY]["rejects"] == 0
    assert ledger.balance(j, service.SHOP) == 800
    local(e, "farm")
    status = client.get("/api/world").get_json()
    assert status["solar_trade"][service.KEY]["next_cycle"] == 150
    assert "Белый Сад оплатил проверку" in repr(status["solar_news"])
    assert client.post("/api/save", json={"slot_name": "fitted"}).get_json()["success"]
    prior = m["totals"]["made_mars_food"]
    step(e, 30)
    assert b == {"due":None, "paid":1, "reused":1, "expired":0, "retired":1}
    assert m["totals"]["used_mars_parts"] == 1 and m[materials.KEY]["rejects"] == 1
    assert m["totals"]["made_mars_food"] > prior
    assert ledger.balance(j, service.SHOP) == 800
    assert "списан" in repr(client.get("/api/world").get_json()["solar_news"])
    actual = deepcopy((s.solar_exchange, s.economic_ledger))
    monkeypatch.setenv(FLAG, "0")
    assert client.post("/api/load", json={"slot_name": "fitted"}).get_json()["success"]
    for days in (10, 20):
        step(e, days)
    assert (e.state.solar_exchange, e.state.economic_ledger) == actual
    step(e, 30)
    assert e.state.solar_exchange["totals"]["made_mars_food"] == actual[0]["totals"]["made_mars_food"]


def test_expiry_does_not_pay_twice_or_create_crop(game, monkeypatch):
    e, _, s, m = scenario(game, monkeypatch)
    step(e, 120)
    j = s.economic_ledger
    buyer = m["cfg"]["operating_accounts"]["mars"]
    ledger.open_account(j, "fixture:earlier-power", 0, "Предыдущие обязательства")
    ledger.transfer(j, "fixture:power", buyer, "fixture:earlier-power", ledger.balance(j, buyer),
                    e._campaign_minute(), "Закрытие старого счета", "fixture:prior")
    prior = m["totals"]["made_mars_food"]
    step(e, 30)
    b = m[service.KEY]
    assert b["due"] is None and b["paid"] == b["expired"] == b["retired"] == 1
    assert b["reused"] == 0 and m["totals"]["made_mars_food"] == prior
    assert ledger.balance(j, service.SHOP) == 800 and m[materials.KEY]["rejects"] == 1


def test_dont_service_if_new_stock_shipment_or_protected_cash(game, monkeypatch):
    e, _, s, m = scenario(game, monkeypatch)
    day = m["epoch"] + 120
    assert not service.book(s, m, day, e._campaign_minute())  # actual spare in stock
    m["stock"]["mars_parts"] = 0
    m["totals"]["used_mars_parts"] = 1  # last part was fitted
    order = {"destination": "mars", "cargo": "parts", "due":day + m["cfg"]["cycle_days"]}
    m["orders"].append(order)
    assert not service.book(s, m, day, e._campaign_minute())  # paid arrival on time
    m["orders"].pop()
    j = s.economic_ledger
    cfg = m["cfg"]
    buyer = cfg["operating_accounts"]["mars"]
    need = cfg["production"]["mars_crop_operating_cost"] + sum(
        r["service_cost"] for r in cfg["maintenance"].values() if r["operator"] == "mars")
    ledger.open_account(j, "fixture:past-pay", 0, "Закрытые обязательства")
    ledger.transfer(j, "fixture:prior", buyer, "fixture:past-pay",
                    ledger.balance(j, buyer) - need - cfg[service.KEY]["cost"] + 1,
                    e._campaign_minute(), "Ранее оплаченные работы", "fixture:prior")
    assert not service.book(s, m, day, e._campaign_minute())
    assert ledger.balance(j, service.SHOP) == 0
    ledger.transfer(j, "fixture:adjustment", "fixture:past-pay", buyer, 1,
                    e._campaign_minute(), "Возвращён один кредит", "fixture:prior")
    assert service.book(s, m, day, e._campaign_minute())
    assert ledger.balance(j, buyer) == need
    assert not service.book(s, m, day, e._campaign_minute())
    assert ledger.balance(j, service.SHOP) == 800


def test_optional_matched_service_175_years(game, monkeypatch):
    from os import getenv
    import pytest
    if getenv("NEXUS_SERVICE_SOAK") != "175":
        pytest.skip("set NEXUS_SERVICE_SOAK=175 for matched physical and cash checks")
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    data = {}
    metrics = ("made_mars_food", "unfed_mars", "unfed_belt", "tracked_repairs", "used_mars_parts")
    for enabled in (False, True):
        monkeypatch.setenv(FLAG, "1" if enabled else "0")
        api, _, s, _ = standard(game)
        m = s.solar_exchange
        previous = 0
        for end in (75, 100, 150, 175):
            step(api.engine, (end - previous) * 365)
            previous = end
            data[enabled, end] = {name:m["totals"].get(name, 0) for name in metrics}
            print("SERVICE", enabled, end, data[enabled, end], m.get(service.KEY),
                  len(s.economic_ledger["entries"]), flush=True)
        if enabled:
            assert m[service.KEY]["reused"] > 0
    for year in (100, 150, 175):
        new, old = data[True,year], data[False,year]
        assert new["made_mars_food"] >= old["made_mars_food"]
        assert new["unfed_mars"] <= old["unfed_mars"] and new["unfed_belt"] < old["unfed_belt"]
        assert new["tracked_repairs"] >= old["tracked_repairs"]
