from copy import deepcopy

from src.systems import economic_scale as scale, economy_audit, solar_exchange
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def clean_env(monkeypatch):
    monkeypatch.delenv(scale.PROFILE_ENV, raising=False)
    for _, _, flag in scale.PILOTS:
        monkeypatch.delenv(flag, raising=False)


def test_profile_keeps_standard_saved_campaign_unchanged(game, monkeypatch):
    clean_env(monkeypatch)
    api, client, s, paths = standard(game)
    old = deepcopy(s.economic_scale)
    assert "preset" not in old
    assert not any(key in old[group] for group, key, _ in scale.PILOTS)
    assert client.post("/api/save", json={"slot_name": "standard"}).get_json()["success"]
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    api.engine = type(api.engine)(**paths)
    assert client.post("/api/load", json={"slot_name": "standard"}).get_json()["success"]
    assert api.engine.state.economic_scale == old
    assert "preset" not in client.get("/api/world").get_json()["price_scale"]


def test_explicit_off_beats_profile_and_blocks_only_dependents(game, monkeypatch):
    clean_env(monkeypatch)
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    monkeypatch.setenv("NEXUS_EARTH_SPARES_PILOT", "0")
    monkeypatch.setenv("NEXUS_MARS_WATER_RECOVERY_PILOT", "1")
    _, client, s, _ = standard(game)
    preset = client.get("/api/world").get_json()["price_scale"]["preset"]
    assert preset == {
        "id": scale.LIVING_PROFILE,
        "pilots": [key for _, key, _ in scale.PILOTS
                   if key not in ("earth_spares", "mars_water_recovery")],
        "blocked": [{"pilot": "mars_water_recovery", "requires": "earth_spares"}],
    }
    assert not {"earth_spares", "mars_water_recovery"} & s.solar_exchange["cfg"].keys()
    assert economy_audit.inspect(s)["balanced"]


def test_joint_supply_fiscal_and_read_only_news_survive_reload(game, monkeypatch):
    clean_env(monkeypatch)
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    api, client, s, paths = standard(game)
    e = api.engine
    assert s.economic_scale["preset"]["pilots"] == [key for _, key, _ in scale.PILOTS]
    for group, key, _ in scale.PILOTS:
        assert s.economic_scale[group][key]
    step(e, 600)
    assert client.post("/api/save", json={"slot_name": "before-restart"}).get_json()["success"]

    def finish(chunks):
        for days in chunks:
            step(api.engine, days)
        local(api.engine, "deck")
        state = api.engine.state
        public = client.get("/api/world").get_json()
        assert public["price_scale"]["preset"]["blocked"] == []
        assert public["solar_trade"]["day"] == 630
        assert public["solar_news"]
        books = client.get("/api/world/public-accounts").get_json()
        assert {book["id"] for book in books["books"]} == {"regional_work", "industrial_charter"}
        assert all(book["balanced"] for book in books["books"])
        if "combined" in books:
            assert books["combined"]["balanced"]
        original = state.character.get("specialization")
        state.character["specialization"] = "SPEC_PILOT"
        assert "Диспетчерский" in client.get("/api/world").get_json()["solar_trade"]["role_note"]
        state.character["specialization"] = original
        assert solar_exchange.ESCROW not in repr(public)
        return deepcopy((state.economic_scale, state.economic_ledger,
                         state.solar_exchange, public["solar_trade"]))

    expected = finish((30,))
    clean_env(monkeypatch)
    for _, _, flag in scale.PILOTS:
        monkeypatch.setenv(flag, "0")
    api.engine = type(e)(**paths)
    assert client.post("/api/load", json={"slot_name": "before-restart"}).get_json()["success"]
    assert finish((10, 20)) == expected


def test_optional_100_year_equivalence_with_individual_pilots(game, monkeypatch):
    import os
    import pytest
    if os.getenv("NEXUS_PROFILE_SOAK") != "100":
        pytest.skip("set NEXUS_PROFILE_SOAK=100 for the matched replay")
    clean_env(monkeypatch)
    controls = {}
    for manual in (True, False):
        clean_env(monkeypatch)
        if manual:
            for _, _, flag in scale.PILOTS:
                monkeypatch.setenv(flag, "1")
        else:
            monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
        api, _, s, _ = standard(game)
        for years in (25, 50, 75, 100):
            step(api.engine, 25 * 365)
            report = economy_audit.inspect(s)
            result = (s.solar_exchange["totals"].copy(), s.solar_exchange["stock"].copy(),
                      report["entries"], report["accounts"])
            if manual:
                controls[years] = result
            else:
                assert controls[years] == result
            if not manual and years == 100:
                print("PROFILE100", report["entries"], result[0], flush=True)
