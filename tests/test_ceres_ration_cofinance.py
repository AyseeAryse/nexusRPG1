from copy import deepcopy
import os

import pytest

from src.systems import (ceres_food as food, ceres_nutrients as supplies,
                         ceres_ration_cofinance as cofinance, ceres_water_loop as water,
                         economic_ledger as ledger, economy_audit, freight_dividend)
from tests.test_ceres_water_loop import review_water
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import step


def review_cofinance(game, monkeypatch):
    monkeypatch.setenv(cofinance.FLAG, "1")
    api, client, s = review_water(game, monkeypatch)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    x = m[cofinance.KEY]
    for _ in range(70):
        step(e, 30)
        if m[water.KEY]["installed"] and x["earned"] >= 8000:
            break
    assert m[water.KEY]["installed"] and x["earned"] >= 8000
    turn = m["next_cycle"] * 1440 + 480
    e._advance_time(turn - e._campaign_minute() - 1440)
    operator = food.payer(m)
    ledger.open_account(j, "QA:fixture-reserve", 0, "QA-controlled cash constraint")
    floor = freight_dividend.protected_cash(m)
    # Acceptance precedes production at dawn. Calibrate against funded,
    # already dispatched orders, not the balance before their scheduled release.
    due = sum(
        (order["value"] if order["seller"] == operator else 0)
        + (order["freight"] - order.get("premium", 0) if order["handler"] == operator else 0)
        for order in m["orders"] if order["due"] <= m["next_cycle"]
    )
    hold = ledger.balance(j, operator) + due - floor - 781
    assert hold > 0
    ledger.transfer(j, "qa:hold-for-cash-constraint", operator, "QA:fixture-reserve",
                    hold, e._campaign_minute(), "QA-only funding constraint", "qa")
    return api, client, s, due


def test_cofinance_requires_paid_workshop_receipts_and_complete_invoice(game, monkeypatch):
    api, client, s, due = review_cofinance(game, monkeypatch)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    x = m[cofinance.KEY]
    day = m["next_cycle"]
    minute = day*1440 + 480
    operator = food.payer(m)
    floor = freight_dividend.protected_cash(m)
    if due:
        from src.systems.solar_exchange import accept
        accept(s, m, day)
    previous = deepcopy(x)
    assert not cofinance.cover(s, m, operator, day, minute, 2382)
    assert x == previous
    stock = m["stock"]["belt_food"]
    nutrient = m[food.KEY]["nutrients"]
    m[food.KEY]["nutrients"] = 0
    assert not food.harvest(s, m, day, minute, lambda *_: None)
    assert x == previous
    m[food.KEY]["nutrients"] = nutrient
    if not nutrient or stock >= m["cfg"]["production"]["belt_local_food"]:
        pytest.fail("cash fixture needs a genuine food shortfall and existing nutrients")
    from src.systems.solar_exchange import amount
    assert food.harvest(s, m, day, minute, amount)
    assert not food.harvest(s, m, day, minute, amount)
    harvest = j["entries"][f"{cofinance.HARVEST}{day}"]
    payment = j["entries"][f"{cofinance.PREFIX}{day}"]
    assert (payment["amount"], harvest["amount"], harvest["payer_after"]) == (819, 1600, floor)
    assert cofinance.check(s, m)[cofinance.KEY]
    assert client.get("/api/world").get_json()["solar_trade"][cofinance.KEY]["paid"] == 819
    assert e.save_game("after-workshop-cofinance")["success"]
    monkeypatch.setenv(cofinance.FLAG, "0")
    assert e.load_game("after-workshop-cofinance")["success"]
    q = e.state
    assert q.economic_ledger["entries"][f"{cofinance.PREFIX}{day}"]["amount"] == 819
    assert cofinance.check(q, q.solar_exchange)[cofinance.KEY]
    q.solar_exchange[cofinance.KEY]["paid"] += 1
    assert not economy_audit.inspect(q)["checks"][cofinance.KEY]


def test_full_workshop_invoice_does_not_draw_below_protected_cash(game, monkeypatch):
    api, _, s, _ = review_cofinance(game, monkeypatch)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    day = m["next_cycle"]
    operator = food.payer(m)
    floor = freight_dividend.protected_cash(m)
    ledger.transfer(j, "qa:larger-hold", operator, "QA:fixture-reserve", 800,
                    e._campaign_minute(), "QA: below prepaid safety floor", "qa")
    step(e,1)
    invoice = j["entries"][f"{cofinance.HARVEST}{day}"]
    payment = j["entries"][f"{cofinance.PREFIX}{day}"]
    assert payment["amount"] == invoice["amount"] == 1600
    assert invoice["payer_after"] == floor - 19
    assert cofinance.public(m)["last"]["operator"] == 0


def test_cofinance_old_save_does_not_inherit_flag(game, monkeypatch):
    monkeypatch.delenv(cofinance.FLAG, raising=False)
    api, _, s = review_water(game, monkeypatch)
    assert cofinance.KEY not in s.solar_exchange
    assert api.engine.save_game("without-cofinance")["success"]
    monkeypatch.setenv(cofinance.FLAG, "1")
    assert api.engine.load_game("without-cofinance")["success"]
    step(api.engine, 30)
    assert cofinance.KEY not in api.engine.state.solar_exchange


def test_optional_225_cofinance_pair(game, monkeypatch):
    if os.environ.get("NEXUS_COFINANCE_SOAK") != "225":
        pytest.skip("set NEXUS_COFINANCE_SOAK=225 for paired same-seed trial")
    for k, v in (("NEXUS_ECONOMY_PRESET", "solar-living-2387"), (food.FLAG, "1"),
                 (food.LINER_FLAG, "1"), (supplies.FLAG, "1"), (water.FLAG, "1")):
        monkeypatch.setenv(k, v)
    results = {}
    for flag in ("0", "1"):
        monkeypatch.setenv(cofinance.FLAG, flag)
        api, _, s, _ = standard(game)
        for a, b in ((0, 95), (95, 175), (175, 225)):
            step(api.engine, (b-a)*365)
            m = s.solar_exchange
            t = m["totals"]
            print("COFINANCE", flag, b, cofinance.public(m), food.public(m),
                  {k: t.get(k, 0) for k in ("unfed_belt", "unfed_mars", "tracked_repairs")},
                  s.orbit["used"], len(s.economic_ledger["entries"]), flush=True)
        results[flag] = (dict(t), s.orbit["used"])
    base, earth = results["0"]
    pilot, earth_pilot = results["1"]
    assert pilot["unfed_belt"] < base["unfed_belt"]
    assert pilot["unfed_mars"] <= base["unfed_mars"]
    assert pilot["tracked_repairs"] >= base["tracked_repairs"]
    assert earth_pilot >= earth
