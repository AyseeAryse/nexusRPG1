"""Finite authority is not infinite debt. Booked grants are evidence, not ownership."""
from copy import deepcopy

from src.systems import charter_budget as charter, economic_ledger as ledger, lunar_filters as filters
from src.systems import market_network as market, polar_procurement as polar
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_public_accounts import statement
from tests.test_solar_exchange import local, step


def read(client):
    return statement(client)["national_appropriations"]


def base(client):
    jp = read(client)[0]
    return next(p for p in jp["programmes"] if p["last_assessment_day"] is not None)


def test_term_closes_without_duplicate_or_erasing_old_balance(game):
    api, client, s, _ = standard(game)
    e = api.engine
    c = s.citylife[charter.KEY]
    assert c["policy"]["base_term"] == 9
    # Hold one authorised contribution, not an unapproved tenth payment.
    c["policy"]["withhold_installments"] = [3]
    step(e, 265)
    local(e, s.citylife[filters.KEY]["hub"])
    before = base(client)
    assert before["verified"] and before["overdue"] == 4200 and before["unassessed"] == 4200
    assert client.post("/api/save", json={"slot_name":"l01-term"}).get_json()["success"]

    step(e, 5)
    s = e.state
    assert s.citylife[filters.KEY]["reports"][-1]["base_appropriation_closed"]
    assert any("Срок базовых взносов закончился" in x for x in filters.prompt(s))
    closed = base(client)
    assert closed["verified"] and closed["unassessed"] == 0
    assert closed["overdue"] == 4200 and closed["remaining"] == 6600
    assert closed["paid"] == 39800 + 8 * 4200
    step(e, 30)
    assert "charter_budget:assessment:10" not in s.citylife[charter.KEY]["calls"]
    assert base(client) == closed
    assert len([r for r in s.citylife[polar.KEY]["repair_orders"].values() if r.get("base_appropriation_closed")]) == 1
    step(e, 65)
    c = s.citylife[charter.KEY]
    assert c["next_day"] is None and c["serial"] == 12
    assert base(client) == closed
    expected = deepcopy((s.economic_ledger, c, read(client)))
    assert client.post("/api/load", json={"slot_name":"l01-term"}).get_json()["success"]
    for days in (1, 4, 29, 31, 35):
        step(e, days)
    s = e.state
    assert (s.economic_ledger, s.citylife[charter.KEY], read(client)) == expected

    # A/B against the legacy rules from the same initial journal: old
    # unbounded rules would spend 4,200 on an unauthorized tenth installment
    # and then record two more charges. The new host keeps those funds out.
    assert client.post("/api/load", json={"slot_name":"l01-term"}).get_json()["success"]
    s = e.state
    s.citylife[charter.KEY]["policy"].pop("base_term")
    step(e, 100)
    assert ledger.balance(s.economic_ledger, polar.TREASURY) == closed["remaining"] - 4200
    assert f"{charter.KEY}:assessment:12" in s.citylife[charter.KEY]["calls"]
    assert "national_appropriations" not in statement(client)


def test_five_signatories_and_independent_reconciliation(game):
    api, client, s, _ = standard(game)
    e = api.engine
    local(e, s.citylife[filters.KEY]["hub"])
    data = read(client)
    assert len(data) == 5
    assert [x["programmes"][0]["paid"] for x in data] == [20600, 16200, 13400, 11800, 7600]
    assert [len(x["programmes"]) for x in data] == [2,2,1,1,2]
    assert all(row["verified"] for actor in data for row in actor["programmes"])
    assert sum(x["programmes"][0]["paid"] for x in data) == ledger.balance(s.economic_ledger, market.BUYER)
    assert base(client)["unassessed"] == 37800
    before = deepcopy((s.economic_ledger,s.game_time))
    response = client.post("/api/action/stream", json={"action":"Читаю публичные бюджеты"}).get_json()
    assert "не общий капитал государств" in response["narrative"]
    assert (s.economic_ledger,s.game_time) == before
    j = s.economic_ledger
    key = "corridor:grant:US"
    j["entries"][key] = {**j["entries"][key], "reference": "misfiled"}
    wrong = read(client)
    assert wrong[1]["programmes"][0]["paid"] is None
    assert wrong[1]["programmes"][0]["remaining"] is None
    assert wrong[1]["programmes"][1] == data[1]["programmes"][1]
    assert [row for i,row in enumerate(wrong) if i != 1] == [row for i,row in enumerate(data) if i != 1]
    assert all(secret not in repr(wrong) for secret in (market.CARRIER, polar.TREASURY, "US:appropriated", "misfiled"))
    local(e, "deck")
    assert "national_appropriations" not in statement(client)
