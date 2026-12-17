"""Reject corrupt slots without replacing the running campaign or its books."""
import json
from pathlib import Path

import pytest

from src.systems import economic_ledger as ledger, economy_audit
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import step


@pytest.mark.parametrize("corruption", ["outer", "legacy-effects", "subsystem", "charter-activity"])
def test_bad_slot_preserves_current_engine_and_leaves_both_files_alone(game, corruption):
    api, client, s, _ = standard(game)
    e = api.engine
    step(e, 150)
    if corruption == "charter-activity":
        from src.systems import ceres_treasury as treasury, mineral_market as mineral
        ledger.transfer(s.economic_ledger, "test:charter-maintenance", treasury.FUND, treasury.SERVICES,
                        7, e._campaign_minute(), "Оплата содержания", "test")
        treasury.state(s.solar_exchange)["services"] += 7
    assert e.save_game("good-live-campaign")["success"]
    good = Path(e.saves_dir) / "good-live-campaign.json"
    original = good.read_bytes()
    bad = Path(e.saves_dir) / "invalid-legacy-campaign.json"
    value = json.loads(original)
    if corruption == "outer":
        bad.write_bytes(original[:17])
    else:
        if corruption == "legacy-effects":
            value["v5_world_effects"] = [{"effect_key": "old-address"}]
        elif corruption == "subsystem":
            value["v7_ship"] = ["not a saved subsystem"]
        else:
            value["state"]["solar_exchange"][mineral.KEY].pop(treasury.KEY)
        # Make this look like a second campaign that must never become active.
        value["state"]["character"]["name"] = "wrong campaign"
        bad.write_text(json.dumps(value), encoding="utf-8")
    invalid = bad.read_bytes()
    before = e.get_full_state()
    refs = (e.world_effects, e.ship, e.streets, e.state.economic_ledger, e.state.npc_registry)
    response = client.post("/api/load", json={"slot_name": bad.stem})
    assert response.status_code == 200
    assert "Текущая кампания не изменена" in response.get_json()["error"]
    assert e.state is s and e.get_full_state() == before
    for current, old in zip((e.world_effects, e.ship, e.streets, e.state.economic_ledger, e.state.npc_registry), refs):
        assert current is old
    assert good.read_bytes() == original and bad.read_bytes() == invalid
    assert client.post("/api/load", json={"slot_name": good.stem}).get_json()["success"]
    assert e.state is not s and ledger.reconcile(e.state.economic_ledger)
    assert economy_audit.inspect(e.state)["balanced"]


def test_existing_mineral_market_cannot_gain_unapproved_opening_treasury(game, monkeypatch):
    from src.systems import ceres_treasury as treasury, ledger_storage, mineral_market as mineral
    from tests.test_corridor_commerce import setup

    api, client, s, _, _, _ = setup(game)
    e = api.engine
    # Reproduce the #72 save shape: active private ore market without the later
    # Ceres charter fund. Keep all other existing accounts and postings.
    step(e, 120)
    assert e.save_game("before-ceres-charter")["success"]
    p = Path(e.saves_dir) / "before-ceres-charter.json"
    old = json.loads(p.read_text(encoding="utf-8"))
    market = old["state"]["solar_exchange"][mineral.KEY]
    market.pop(treasury.KEY)
    journal = ledger_storage.unpack(old["state"]["economic_ledger"])
    for acct in (treasury.FUND, treasury.SPONSOR, treasury.SURVEY, treasury.SERVICES):
        journal["accounts"].pop(acct)
    assert ledger.reconcile(journal)
    old["state"]["economic_ledger"] = ledger_storage.pack(journal)
    p.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("NEXUS_ECONOMY_PRESET", "solar-living-2387")
    assert client.post("/api/load", json={"slot_name": p.stem}).get_json()["success"]
    assert e.state.economic_ledger == journal
    state = e.state.solar_exchange[mineral.KEY]
    assert state[treasury.LEGACY_NO_TREASURY] and treasury.KEY not in state
    e._install_households()
    assert e.state.economic_ledger == journal
    step(e, 30)
    assert treasury.FUND not in e.state.economic_ledger["accounts"]
    assert e.save_game("legacy-campaign-continued")["success"]
    assert e.load_game("legacy-campaign-continued")["success"]
    assert treasury.FUND not in e.state.economic_ledger["accounts"]
