"""A paid contract shift in the existing ration circuit, not a second subsidy."""
from copy import deepcopy

import pytest

from src.systems import economic_ledger as ledger, economic_scale as scale, economy_audit, local_payroll as pay, ration_finance as ration
from tests.test_citylife import choose, enter, street
from tests.test_continuity import do, options
from tests.test_corridor import begin, game, reload  # noqa: F401


def at_contractor(game, monkeypatch, site=1):
    api, _, _, paths = game
    for _, _, flag in scale.PILOTS:
        monkeypatch.delenv(flag, raising=False)
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    paths = {**paths, "economy_profile": True}
    api.engine = type(api.engine)(**paths)
    begin(game, "home")
    enter(game, 2 * site)
    choose(game, "talk")
    do(game, "past")
    do(game, "hire")
    e = api.engine
    g = pay.employer(e.state, "ind", site)
    assert g and g["id"] == {1: "NF8", 3: "MC1"}[site] and e.state.citylife["career"]["index"] == g["site"]
    return api, e, paths


@pytest.mark.parametrize("endpoint,site", [("/api/action", 1), ("/api/action/stream", 3)])
def test_funded_shift_preserves_supply_bidding_floor_and_survives_save(game, monkeypatch, endpoint, site):
    api, e, paths = at_contractor(game, monkeypatch, site)
    s, client = e.state, game[1]
    ticket = options(game, "shift")[0]
    wage = ticket["pay"]
    g = pay.employer(s, "ind", site)
    payer = ration.account_for(g)
    floor = pay.floor(s, g)
    now, cash = e._campaign_minute(), s.character["credits"]
    assert client.post("/api/save", json={"slot_name": "before-shift"}).get_json()["success"]
    monkeypatch.delenv(scale.PROFILE_ENV)

    for spare, allowed in ((wage - 1, False), (wage, True)):
        api.engine = type(e)(**paths)
        assert client.post("/api/load", json={"slot_name": "before-shift"}).get_json()["success"]
        e, s = api.engine, api.engine.state
        g, j = pay.employer(s, "ind", site), s.economic_ledger
        obligation = ledger.balance(j, payer) - floor - spare
        ledger.transfer(j, "test:other-commitment", payer, ration.PRODUCER,
                        obligation, now, "Предыдущий расход, тест", "test")
        g["budget"] = ledger.balance(j, payer)
        start = deepcopy(s.orbit["contract"])
        r = client.post(endpoint, json={"action": ticket["label"]}).get_json()
        if not allowed:
            assert "error" in r and not options(game, "shift")
            assert "сохранил резерв" in str(street(game)["life"]["advice"])
            assert e._campaign_minute() == now and s.character["credits"] == cash
            assert "industrial_payroll" not in economy_audit.inspect(s)["checks"]
            continue
        assert "error" not in r and r["game_state"]["character"]["credits"] == cash + wage
        ref = f"industrial:payroll:{g['id']}:shift:{now}"
        assert j["entries"][ref + ":hold"]["payer"] == payer
        assert j["entries"][ref + ":hold"]["minute"] == now
        receipt = j["entries"][ref + ":paid"]
        assert (receipt["payee"], receipt["amount"], receipt["minute"]) == (pay.WALLET, wage, now + 480)
        assert g["budget"] == ledger.balance(j, payer) == floor
        assert s.orbit["contract"] == start
        assert economy_audit.inspect(s)["checks"]["industrial_payroll"]
        assert economy_audit.inspect(s)["balanced"]
        assert reload(game)["character"]["credits"] == cash + wage
        assert "error" in client.post(endpoint, json={"action": ticket["label"]}).get_json()
        e = api.engine
        e._advance_time(5 * 1440)
        assert economy_audit.inspect(e.state)["balanced"] and e.state.orbit["period"] > 0
    game[2].generate.assert_not_called()


def test_contractor_career_premium_also_spends_the_same_cash(game, monkeypatch):
    _, e, _ = at_contractor(game, monkeypatch)
    do(game, "shift")
    do(game, "morning")
    do(game, "shift")
    s, j = e.state, e.state.economic_ledger
    g = pay.employer(s, "ind", 1)
    cash, payer, now = s.character["credits"], ration.account_for(g), e._campaign_minute()
    before = ledger.balance(j, payer)
    do(game, "premium")
    ref = f"industrial:payroll:{g['id']}:premium:{now}"
    assert (j["entries"][ref + ":paid"]["amount"], s.character["credits"] - cash) == (60, 60)
    assert ledger.balance(j, payer) == g["budget"] == before - 60
    assert not s.citylife["career"].get("case")
    assert economy_audit.inspect(s)["balanced"]


def test_verified_employer_downtime_extends_once_without_fake_work_or_pay(game, monkeypatch):
    _, e, _ = at_contractor(game, monkeypatch)
    client = game[1]
    s = e.state
    g = pay.employer(s, "ind", 1)
    job = s.citylife["career"]
    payer = ration.account_for(g)
    j = s.economic_ledger
    cash, due, count = s.character["credits"], job["due"], len(j["entries"])
    assert not options(game, "downtime")
    committed = ledger.balance(j, payer) - pay.floor(s, g)
    ledger.transfer(j, "test:subcontract", payer, ration.PRODUCER,
                    committed, e._campaign_minute(), "Ранее оплаченная работа", "test")
    g["budget"] = ledger.balance(j, payer)
    assert not options(game, "shift")
    request = options(game, "downtime")[0]
    out = client.post("/api/action/stream", json={"action": request["label"]}).get_json()
    assert "Продлён" in out["narrative"] or "продлён" in out["narrative"]
    assert job["due"] == due + 1 and job["shifts"] == 0 and "worked" not in s.citylife
    assert s.character["credits"] == cash and len(j["entries"]) == count + 1
    assert not options(game, "downtime")
    assert reload(game)["character"]["credits"] == cash
    assert "error" in client.post("/api/action", json={"action": request["label"]}).get_json()
    assert game[0].engine.state.citylife["career"]["due"] == due + 1
