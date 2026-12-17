"""Public figures must reconcile without disclosing private account books."""

from copy import deepcopy

from src.systems import ceres_treasury as ceres, economic_ledger as ledger, market_network as market
from src.systems import polar_procurement as polar, regional_work
from tests.test_corridor import game  # noqa:F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def statement(client):
    response = client.get("/api/world/public-accounts")
    assert response.status_code == 200
    return response.get_json()


def bookmap(client):
    return {p["id"]: p for p in statement(client)["books"]}


def test_local_public_books_reconcile_long_campaign_and_reload(game):
    api, client, s, _ = standard(game)
    e = api.engine
    step(e, 3650)
    assert len(s.economic_ledger["entries"]) > 20000
    cases = (
        ("deck", {"regional_work", "industrial_charter"}),
        ("arc", {"regional_work", "polar_charter", "polar_supply"}),
        ("farm", {"regional_work"}),
        ("start", {"regional_work"}),
    )
    # Recover district keys from the existing atlas even if its data key is
    # distinct from the civic programme name.
    earth = next(z["key"] for g, z in e.streets.items() if g[0] == "Земля")
    lunar = next(z["key"] for g, z in e.streets.items() if g[:2] == ("Луна", "Южнополярная колония"))
    cases = tuple((earth if name == "start" else lunar if name == "arc" else name, keys)
                  for name, keys in cases)
    for zone, expected in cases:
        local(e, zone)
        assert client.get("/api/world").get_json()["public_accounts_available"]
        report = statement(client)
        assert set(p["id"] for p in report["books"]) == expected
        for b in report["books"]:
            assert b["balanced"] and b["cash"] == b["opening"] + b["received"] - b["paid"]
            assert sum(x["amount"] for x in b["receipt_types"]) == b["received"]
            assert sum(x["amount"] for x in b["payment_types"]) == b["paid"]
            assert 0 <= b["recent"]["received"] <= b["received"]
            assert 0 <= b["recent"]["paid"] <= b["paid"]
            assert b["internal_moves"] > 0 or b["id"] in ("polar_charter", "industrial_charter")
        assert all(key not in repr(report) for key in (ceres.SPONSOR, polar.CARRIER, market.LENDER, "household:", ":appropriated_"))
        assert len(str(report).encode()) < 14000
    local(e, lunar)
    report = statement(client)
    supply = next(b for b in report["books"] if b["id"] == "polar_supply")
    assert supply["received"] == sum(r["credits"] for r in s.citylife[market.KEY]["policy"]["lunar"]["opening_funds"]["appropriation"])
    assert supply["internal_moves"] > 0
    assert report["freight_contracts"]["verified"], report["freight_contracts"]
    assert report["freight_contracts"]["additional"]["gross"] == supply["paid"]
    assert report["freight_contracts"]["base"]["status"] == "received"
    assert client.post("/api/save", json={"slot_name": "fiscal-book"}).get_json()["success"]
    assert client.post("/api/load", json={"slot_name": "fiscal-book"}).get_json()["success"]
    assert statement(client) == report
    outside = client.get("/api/world/public-accounts?scope=industrial_charter&account=hero:wallet").get_json()
    assert outside == report


def test_reservation_release_spending_cutoff_and_counterparty_redaction(game):
    api, client, s, _ = standard(game)
    e = api.engine
    local(e, "farm")
    planet = s.current_location["planet"]
    fund, escrow = (regional_work.account(planet, k) for k in ("fund", "escrow"))
    now = e._campaign_minute()
    j = s.economic_ledger
    old = deepcopy(bookmap(client)["regional_work"])
    name = "unlisted_private_counterparty"
    ledger.open_account(j, name, 5, "private-account-only")
    ledger.transfer(j, "private:old:income", name, fund, 3, now - 30 * 1440,
                    "private-payer-only", "private-reference")
    ledger.transfer(j, "private:new:income", name, fund, 2, now - 30 * 1440 + 1,
                    "private-payer-only", "private-reference")
    ledger.transfer(j, f"regional:{planet}:test:reserve", fund, escrow, 144, now,
                    "Réserve", "private-reference")
    ledger.transfer(j, f"regional:{planet}:test:site:0", escrow, "private-worker", 72, now,
                    "private-worker-only", "private-reference", recipient_wallet={"credits":0})
    ledger.transfer(j, f"regional:{planet}:test:release", escrow, fund, 72, now,
                    "Retour", "private-reference")
    start = deepcopy((s.economic_ledger, s.game_time))
    report = bookmap(client)["regional_work"]
    assert report["balanced"] and report["opening"] == old["opening"]
    assert report["internal_moves"] == old["internal_moves"] + 216
    assert report["received"] == old["received"] + 5 and report["paid"] == old["paid"] + 72
    assert report["recent"]["received"] == old["recent"]["received"] + 2
    assert report["recent"]["paid"] == old["recent"]["paid"] + 72
    assert report["cash"] == old["cash"] + 5 - 72
    assert not any(term in repr(report) for term in (name, "private-", "private_reference", "regional:"))
    for path in ("/api/action", "/api/action/stream"):
        outcome = client.post(path, json={"action":"Читаю публичные бюджеты"}).get_json()
        assert f"остаток {report['cash']} ₡ (сверено)" in outcome["narrative"]
        assert "не капитал" in outcome["narrative"]
    assert (s.economic_ledger, s.game_time) == start

    # The same outlays paid to another private resident give identical public
    # figures, even if that resident's starting cash and transfer note differ.
    key = next(k for k in j["entries"] if k.endswith("test:site:0"))
    j["entries"][key] = dict(j["entries"][key], payee="another-resident", payee_before=900,
                             payee_after=972, purpose="another-receipt-label")
    assert bookmap(client)["regional_work"] == report

    j["accounts"][fund]["balance"] -= 1
    j["accounts"][escrow]["balance"] += 1
    bad = bookmap(client)["regional_work"]
    assert bad["cash"] == report["cash"] and not bad["balanced"]
    j["accounts"][fund]["balance"] += 1
    j["accounts"][escrow]["balance"] -= 1
    s.phase = "creation"
    assert not statement(client)["books"]
