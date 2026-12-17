"""The finite industrial meal stock can meet actual local need without new stock or cash."""
from copy import deepcopy

from src.systems import ceres_treasury as treasury, economy_audit, mineral_market, solar_restart as reserve
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def enable(monkeypatch, enabled=True):
    monkeypatch.setenv(reserve.RELIEF_FLAG, "1" if enabled else "0")


def prepare(game):
    api, client, s, _ = standard(game)
    e, m = api.engine, s.solar_exchange
    # Controlled exhausted district, no scheduled cargo or new geological option.
    for key in ("belt_ore", "belt_scrap", "belt_parts", "mars_parts", "mars_food"):
        m["opening"][key] = m["stock"][key] = 0
    mineral = m[mineral_market.KEY]
    for spec in mineral["cfg"]["sites"]:
        mineral["sites"][spec["id"]]["remaining"] = spec["reserve"] = 0
    mineral[treasury.KEY]["cfg"]["prospects"] = []
    m["cfg"]["closures"] = [[route, 0, 900] for route in m["cfg"]["route_capacity"]]
    meals = m["cfg"]["production"]["belt_local_food"] + m["cfg"][reserve.KEY]["reserve_meals"]
    m["opening"]["belt_food"] = m["stock"]["belt_food"] = meals
    reserve.reserve(m, 0)
    assert reserve.unreserved_food(m) == 18
    local(e, "deck")
    return e, client


def test_actual_issue_no_hero_or_duplicate_and_same_books_after_reload(game, monkeypatch):
    enable(monkeypatch)
    e, client = prepare(game)
    step(e, 239)
    s = e.state
    m = s.solar_exchange
    base = deepcopy(m)
    assert m["totals"]["unfed_belt"] == 54 and m["stock"]["belt_food"] == 12
    assert e.save_game("one-day-before-release")["success"]
    step(e, 1)
    one = deepcopy((m, s.economic_ledger))
    assert m["totals"]["unfed_belt"] == base["totals"]["unfed_belt"] + 15
    assert m["totals"]["eaten_belt_food"] == base["totals"]["eaten_belt_food"] + 3
    assert m["stock"]["belt_food"] == 9 and m[reserve.KEY]["used"] == 0
    assert m[reserve.KEY]["contract"] is None
    world = client.get("/api/world").get_json()
    assert world["solar_trade"][reserve.RELIEF] == {"issued_lots": 3, "reserve_lots": 9,
                                                  "last_day": 240, "last_lots": 3}
    assert any("населению из пускового запаса" in x["text"] for x in world["solar_news"])
    assert "Промышленного перезапуска не было" in e._build_system_prompt("Что по пайкам?")
    assert e.save_game("right-after-release")["success"]
    step(e, 90)
    assert reserve.public_release(m)["issued_lots"] == 12
    assert m["stock"]["belt_food"] == 0 and m[reserve.KEY]["reserved"] == 0
    step(e, 30)
    assert reserve.public_release(m)["issued_lots"] == 12
    enable(monkeypatch, False)
    assert e.load_game("one-day-before-release")["success"]
    step(e, 1)
    assert (e.state.solar_exchange, e.state.economic_ledger) == one
    assert e.load_game("right-after-release")["success"]
    step(e, 0)
    assert (e.state.solar_exchange, e.state.economic_ledger) == one
    # Same pre-release state with the optional rule excluded.
    assert e.load_game("one-day-before-release")["success"]
    m = e.state.solar_exchange
    m[reserve.KEY].pop(reserve.RELIEF)
    m["cfg"][reserve.KEY].pop(reserve.RELIEF)
    step(e, 1)
    assert m["stock"]["belt_food"] == 12
    assert m["totals"]["unfed_belt"] == one[0]["totals"]["unfed_belt"] + 3
    assert e.state.economic_ledger == one[1]  # pure stock movement, no fake payment or new job


def test_food_or_dated_material_blocks_release_until_full_new_window(game, monkeypatch):
    enable(monkeypatch)
    e, _ = prepare(game)
    m = e.state.solar_exchange
    step(e, 210)
    history = m[reserve.KEY][reserve.RELIEF]
    start = history["blocked_since"]
    last = m["last_day"]
    # A real incoming consignment in the observed data matters, not the cash quote.
    m["orders"].append({"destination": "belt", "cargo": "scrap", "due": last + 180})
    assert reserve.release(m, last + 30, 18) == 0 and history["blocked_since"] is None
    m["orders"].clear()
    program = m[mineral_market.KEY][treasury.KEY]["program"]
    program["test-paid-survey"] = {"status": "survey", "due": last + 120}
    assert reserve.release(m, last + 60, 18) == 0 and history["blocked_since"] is None
    program.clear()
    assert reserve.release(m, last + 90, 18) == 0
    assert history["blocked_since"] > start
    assert reserve.release(m, last + 150, 18) == 0
    # The release never exceeds the actual unmet ration requirement.
    assert reserve.release(m, last + 180, 1) == 1
    assert reserve.release(m, last + 180, 1) == 0
    assert history["released"] == 1 and m[reserve.KEY]["reserved"] == 11


def test_legacy_save_never_gets_new_authority_on_load(game, monkeypatch):
    enable(monkeypatch, False)
    e, _ = prepare(game)
    step(e, 210)
    assert e.save_game("legacy-compact")["success"]
    enable(monkeypatch)
    assert e.load_game("legacy-compact")["success"]
    step(e, 150)
    m = e.state.solar_exchange
    assert reserve.public_release(m) is None
    assert m[reserve.KEY]["reserved"] == 12 and economy_audit.inspect(e.state)["balanced"]


def test_optional_225_year_civic_reserve_pair(game, monkeypatch):
    import os
    import pytest
    from src.systems import economic_scale as econ

    if os.environ.get("NEXUS_CERES_RESERVE_SOAK") != "225":
        pytest.skip("set NEXUS_CERES_RESERVE_SOAK=225 for the finite reserve comparison")
    monkeypatch.setenv(econ.PROFILE_ENV, econ.LIVING_PROFILE)
    results = {}
    for enabled in (False, True):
        enable(monkeypatch, enabled)
        api, _, s, _ = standard(game)
        e = api.engine
        for start, end in ((0, 150), (150, 175), (175, 225)):
            step(e, (end-start)*365)
            m = s.solar_exchange
            release = reserve.public_release(m)
            result = {k: m["totals"].get(k, 0) for k in
                      ("unfed_mars", "unfed_belt", "made_belt_parts", "made_mars_food", "tracked_repairs")}
            payload = (result, release, m.get(reserve.KEY, {}).get("reserved"), len(s.economic_ledger["entries"]))
            results[enabled, end] = payload
            print("CERES_RELEASE", enabled, end, payload, flush=True)
    for end in (150, 175, 225):
        control, pilot = results[False, end], results[True, end]
        rations = pilot[1]["issued_lots"]
        assert 0 <= rations <= 12  # same finite emergency holding in this replay
        assert pilot[0]["made_belt_parts"] >= control[0]["made_belt_parts"]
        assert pilot[0]["unfed_belt"] <= control[0]["unfed_belt"]
