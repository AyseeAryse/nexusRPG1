"""Actual project-company acquisition when ordinary Ceres resolution cannot clear."""
from copy import deepcopy

import pytest

from src.content import origin_context
from src.systems import ceres_treasury as budget, economic_ledger as ledger, economic_scale as scale, economy_audit
from src.systems import mineral_market as mineral, solar_exchange as trade
from tests.test_ceres_title import titles
from tests.test_corridor import game  # noqa: F401
from tests.test_living_economy_profile import clean_env
from tests.test_solar_exchange import local, step


def offers(client):
    return [a for a in client.get("/api/world").get_json()["ceres_offers"] if a["action"].startswith(budget.ACQUIRE)]


def prepare(game, monkeypatch, origin="ORIGIN_UNIQUE_MAGNATE"):
    clean_env(monkeypatch)
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    api, client, model, paths = game
    api.engine = type(api.engine)(**{**paths, "economy_profile": True})
    assert client.post("/api/character/create", json={"origin": origin, "age": 30}).status_code == 200
    assert "game_state" in client.post("/api/game/start", json={"name": "Рэй"}).get_json()
    e = api.engine
    s = e.state
    assert s.character["origin"] == origin and s.character["credits"] >= 100_000
    m = s.solar_exchange
    # Set known near-depletion opening for reproducible charter stress; no free material from title.
    m["opening"]["belt_ore"] = m["stock"]["belt_ore"] = 0
    v, t = m[mineral.KEY], budget.state(m)
    t["cfg"]["policy"] = "reserve"
    v["paused_sites"] = [p["id"] for p in v["cfg"]["sites"]]
    step(e, 155)
    s.current_location.update(m["ports"]["belt"])
    assert not offers(client)
    site = v["cfg"]["sites"][0]
    rec = v["sites"][site["id"]]
    v["paused_sites"].remove(site["id"])
    # At this checkpoint a prior owner has a verified old permit but cannot cure the missed dues.
    rec.update(permitted=True, suspended=True, missed=2, fee_arrears=2 * t["cfg"]["site_fee"])
    j = s.economic_ledger
    for account in (site["account"], budget.SPONSOR):
        ledger.transfer(j, "test:earlier-bills:" + account, account, mineral.WORK,
                        ledger.balance(j, account), e._campaign_minute(), "Ранее оплаченные работы", "test")
    return api, client, e, s, m, v, t, site, rec


@pytest.mark.parametrize("role", ["heir", "cash", "wrong_room", "cure", "local_buyer"])
def test_wealth_alone_cannot_force_a_title_or_bypass_incumbents(game, monkeypatch, role):
    api, client, e, s, m, v, t, site, rec = prepare(game, monkeypatch)
    a = offers(client)[0]["action"]
    if role == "heir":
        s.character["origin"] = "ORIGIN_EARTH_CORP_HEIR"
    elif role == "cash":
        s.character["credits"] = t["cfg"]["asset_value"] + max(t["cfg"]["buyer_reserve"],
                                                             site["work_cost"] + t["cfg"]["site_fee"]) - 1
    elif role == "wrong_room":
        s.current_location["district"] = "Жилой сектор"
    else:
        account = site["account"] if role == "cure" else budget.SPONSOR
        amount = rec["fee_arrears"] + site["work_cost"] if role == "cure" else t["cfg"]["asset_value"] + t["cfg"]["buyer_reserve"]
        ledger.transfer(s.economic_ledger, "test:recovered-receivable", mineral.WORK, account, amount,
                        e._campaign_minute(), "Поступила просроченная оплата", "test")
    before = deepcopy((s.economic_ledger, s.character, rec, s.game_time))
    assert not offers(client)
    for endpoint in ("/api/action", "/api/action/stream"):
        assert "error" in client.post(endpoint, json={"action": a}).get_json()
    assert before == (s.economic_ledger, s.character, rec, s.game_time)
    assert budget.VENTURE not in s.economic_ledger["accounts"]
    if role in {"cure", "local_buyer"}:
        step(e, 30)
        rec = e.state.solar_exchange[mineral.KEY]["sites"][site["id"]]
        assert not rec["suspended"]  # The original NPC resolution has priority and runs as before.
        assert budget.owner(site, rec) == (site["account"] if role == "cure" else budget.SPONSOR)


@pytest.mark.parametrize("origin", origin_context.MAGNATE_ORIGINS)
def test_project_company_title_revenue_and_no_autonomous_second_purchase(game, monkeypatch, origin):
    api, client, e, s, m, v, t, site, rec = prepare(game, monkeypatch, origin)
    assert origin_context.MAGNATE in origin_context.lenses(s.character)
    a = offers(client)[0]["action"]
    journal, stock, inventory = deepcopy((s.economic_ledger, v["sites"], s.inventory))
    day, wallet = m["last_day"], s.character["credits"]
    price, debt = t["cfg"]["asset_value"], rec["fee_arrears"]
    reserve = max(t["cfg"]["buyer_reserve"], site["work_cost"] + t["cfg"]["site_fee"])
    assert client.post("/api/save", json={"slot_name": "before-charter-buyout"}).get_json()["success"]
    assert "поступила" in client.post("/api/action/stream", json={"action": a}).get_json()["narrative"]
    ref = f"ceres:asset:{site['id']}:{day}"
    j = s.economic_ledger
    assert s.character["credits"] == wallet - price - reserve
    assert s.inventory == inventory and t["fees"] >= debt
    assert journal["accounts"][budget.FUND]["balance"] + debt == ledger.balance(j, budget.FUND)
    assert ledger.balance(j, budget.VENTURE) == reserve
    assert (j["entries"][ref + ":dues"]["amount"], j["entries"][ref + ":seller"]["amount"]) == (debt, price - debt)
    assert rec["owner"] == budget.VENTURE and not rec["suspended"]
    for k in ("remaining", "contracted", "received"):
        assert rec[k] == stock[site["id"]][k]
    assert economy_audit.inspect(s)["checks"]["ceres_private_title_funding"]

    world = client.get("/api/world").get_json()
    assert world["ceres_investment"] == {"name": site["label"], "capital": price + reserve,
                                        "operating_cash": reserve, "holding": True}
    row = titles(client)[site["label"]]
    assert row["evidence"] == "recorded" and row["last_transfer"] == {"day": day, "price": price}
    assert budget.VENTURE not in repr(row)
    assert any("переоформлена" in n["text"] for n in world["solar_news"])
    context = e._build_system_prompt("Что произошло с концессией?")
    assert budget.VENTURE not in context and "переоформлена" in context
    assert client.post("/api/save", json={"slot_name": "private-title"}).get_json()["success"]
    assert client.post("/api/load", json={"slot_name": "private-title"}).get_json()["success"]
    s = e.state
    assert s.character["origin"] == origin
    assert origin_context.MAGNATE in origin_context.lenses(s.character)
    assert client.post("/api/action", json={"action": a}).get_json().get("error")
    assert s.character["credits"] == wallet - price - reserve

    m, j = s.solar_exchange, s.economic_ledger
    v = m[mineral.KEY]
    step(e, 180)
    revenue = [r for k, r in j["entries"].items() if k.startswith("solar:mineral:") and k.endswith(":accepted")
               and r["payee"] == budget.VENTURE]
    costs = [r for k, r in j["entries"].items() if k.endswith((":extract", ":royalty"))
             and r["payer"] == budget.VENTURE]
    assert revenue and costs and s.character["credits"] == wallet - price - reserve
    other = v["cfg"]["sites"][1]
    assert budget.VENTURE not in budget._buyers(j, v, budget.state(m)["cfg"], other["account"])
    assert economy_audit.inspect(s)["balanced"]
    local(e, "farm")
    assert client.get("/api/world").get_json()["ceres_investment"] is None
    assert not offers(client)


def test_default_and_resale_cannot_reopen_the_private_title_for_a_second_purchase(game, monkeypatch):
    _, client, e, s, m, v, t, site, rec = prepare(game, monkeypatch)
    act = offers(client)[0]["action"]
    assert "error" not in client.post("/api/action", json={"action": act}).get_json()
    j = s.economic_ledger
    deal = deepcopy(t[budget.ACQUISITION])
    rec.update(suspended=True, fee_arrears=2 * t["cfg"]["site_fee"], missed=2)
    prior_cash = ledger.balance(j, budget.VENTURE)
    ledger.transfer(j, "test:failed-venture", budget.VENTURE, mineral.WORK,
                    prior_cash, e._campaign_minute(), "Реальный расход компании перед просрочкой", "test")
    required = t["cfg"]["asset_value"] + t["cfg"]["buyer_reserve"]
    ledger.transfer(j, "test:outside-company", mineral.WORK, budget.SPONSOR,
                    required, e._campaign_minute(), "Возврат оплаты независимому участнику", "test")
    assert not offers(client)
    step(e, 30)
    assert rec["owner"] == budget.SPONSOR and t[budget.ACQUISITION] == deal
    row = titles(client)[site["label"]]
    assert row["evidence"] == "recorded" and row["last_transfer"]["day"] > m["epoch"] + 155
    assert not client.get("/api/world").get_json()["ceres_investment"]["holding"]
    sheet = company_sheet(client)
    assert sheet["verified"] and not sheet["holding"]
    payout = next(r for k,r in j["entries"].items()
                  if k.endswith(":seller") and r["payee"] == budget.VENTURE)
    assert sheet["received"]["disposal_cash"] == payout["amount"] < deal["price"]
    assert sheet["remaining_lots"] is None and sheet["site_arrears"] is None
    assert sheet["cash"] == ledger.balance(j, budget.VENTURE)
    # Another eligible distressed site cannot become the same hero's second title.
    other = v["cfg"]["sites"][1]
    displaced = v["sites"][other["id"]]
    displaced.update(suspended=True, permitted=True, fee_arrears=t["cfg"]["site_fee"], missed=2)
    v["paused_sites"].remove(other["id"])
    assert not offers(client)
    assert sum(row["payer_external"] and row["payee"] == budget.VENTURE
               for row in j["entries"].values()) == 1
    assert economy_audit.inspect(s)["balanced"]


def company_sheet(client):
    reply = client.get("/api/world/company-accounts")
    assert reply.status_code == 200
    assert reply.headers["Cache-Control"] == "no-store"
    return reply.get_json()


def test_owner_statement_separates_paid_capital_trade_and_inventory(game, monkeypatch):
    _, client, e, s, m, v, t, site, rec = prepare(game, monkeypatch)
    url = "/api/world/company-accounts"
    assert client.get(url).status_code == 404
    assert "error" not in client.post("/api/action", json={"action": offers(client)[0]["action"]}).get_json()
    start = company_sheet(client)
    assert start["verified"] and start["cash"] == 26_000 and start["paid"]["acquisition"] == 45_000
    assert start["received"]["capital"] == 71_000 and start["received"]["accepted_ore"] == 0
    assert start["known_operating_cash_flow"] == start["reserved_at_buyer"] == 0
    assert start["accepted_lots"] == 0 and start["holding"]
    mark = deepcopy((s.economic_ledger,s.character,s.game_time))
    for path in ("/api/action", "/api/action/stream"):
        r = client.post(path, json={"action": "Выписка моей компании"}).get_json()
        assert "В кассе компании 26000 ₡" in r["narrative"]
    assert mark == (s.economic_ledger,s.character,s.game_time)
    assert client.get(url + "?account=hero:wallet").get_json() == start
    assert "Вклад владельца" not in repr(client.get("/api/world/public-accounts").get_json())
    assert not any(x in repr(start) for x in (budget.VENTURE, budget.WALLET, budget.FUND))
    origin = s.character["origin"]
    s.character["origin"] = "ORIGIN_EARTH_CORP_HEIR"
    assert client.get(url).status_code == 404
    s.character["origin"] = origin
    s.character["age"] = 17
    assert client.get(url).status_code == 404
    s.character["age"] = 30
    for _ in range(60):
        step(e,1)
        pending = company_sheet(client)
        assert pending["verified"], pending
        if pending["reserved_at_buyer"]:
            break
    assert pending["reserved_at_buyer"] > 0 and pending["received"]["accepted_ore"] == 0
    assert pending["paid"]["extraction"] > 0 and pending["cash"] < start["cash"]
    step(e,180)
    report = company_sheet(client)
    assert report["verified"] and report["accepted_lots"] > 0
    assert report["received"]["accepted_ore"] > 0 and report["paid"]["royalty"] > 0
    assert report["cash"] == sum(report["received"].values()) - sum(report["paid"].values())
    assert s.character["credits"] == mark[1]["credits"]
    assert client.post("/api/save", json={"slot_name":"company-accounts"}).get_json()["success"]
    assert client.post("/api/load", json={"slot_name":"company-accounts"}).get_json()["success"]
    assert company_sheet(client) == report

    j = e.state.economic_ledger
    k = next(k for k, r in j["entries"].items() if k.endswith(":reserved")
             and j["entries"].get(r["reference"] + ":accepted",{}).get("payee") == budget.VENTURE)
    j["entries"][k] = dict(j["entries"][k], minute=j["entries"][k]["minute"] - 1)
    assert company_sheet(client) == {"name": report["name"], "holding": True, "verified": False}
    local(e, "farm")
    assert client.get(url).status_code == 404


def prepare_distribution(game, monkeypatch):
    from src.systems import ceres_company_accounts as company

    api, client, e, s, m, v, t, site, rec = prepare(game, monkeypatch)
    wallet = s.character["credits"]
    assert "error" not in client.post("/api/action", json={"action": offers(client)[0]["action"]}).get_json()
    before = company_sheet(client)
    assert before["distribution"]["offer"] is None and before["paid"]["dividends"] == 0
    assert s.character["credits"] == wallet - before["received"]["capital"]
    after = before
    for _ in range(15):
        step(e,30)
        after = company_sheet(client)
        if after["distribution"]["offer"]:
            break
    assert after["verified"] and after["distribution"]["offer"], after
    assert e._campaign_minute() >= t[budget.ACQUISITION]["minute"] + company.PERIOD
    assert after["received"]["accepted_ore"] and after["paid"]["royalty"]
    assert after["paid"]["dividends"] == 0 and s.character["credits"] == wallet - before["received"]["capital"]
    return api,client,e,s,m,v,t,site,rec


def test_actual_dividend_protects_operating_cash_and_cannot_pay_twice(game, monkeypatch):
    from src.systems import ceres_company_accounts as company

    api, client, e, s, m, v, t, site, rec = prepare_distribution(game, monkeypatch)
    before = company_sheet(client)
    offer = before["distribution"]["offer"]
    a, amount = offer["action"], offer["amount"]
    wallet = s.character["credits"]
    assert 0 < amount <= before["known_operating_cash_flow"] // 2
    assert before["cash"] - amount >= before["distribution"]["floor"]
    assert not any(k.startswith(company.PREFIX) for k in s.economic_ledger["entries"])

    assert client.post("/api/save", json={"slot_name":"dividend-offer"}).get_json()["success"]
    j = s.economic_ledger
    rec["fee_arrears"] = t["cfg"]["site_fee"]
    assert company_sheet(client)["distribution"]["offer"] is None
    assert "error" in client.post("/api/action", json={"action":a}).get_json()
    rec["fee_arrears"] = 0
    street = s.current_location.copy()
    s.current_location["district"] = "Жилой сектор"
    assert "error" in client.post("/api/action", json={"action":a}).get_json()
    s.current_location.update(street)
    step(e,1)
    assert "error" in client.post("/api/action", json={"action":a}).get_json()
    assert s.character["credits"] == wallet
    assert not any(k.startswith(company.PREFIX) for k in j["entries"])

    assert client.post("/api/load", json={"slot_name":"dividend-offer"}).get_json()["success"]
    assert company_sheet(client)["distribution"]["offer"] == offer
    res = client.post("/api/action/stream", json={"action":a}).get_json()
    assert f"выплатила {amount} ₡" in res["narrative"]
    s = e.state
    j = s.economic_ledger
    paid = company_sheet(client)
    assert paid["verified"] and paid["cash"] == before["cash"] - amount
    assert paid["paid"]["dividends"] == amount and paid["distribution"]["offer"] is None
    assert paid["received"] == before["received"]
    assert s.character["credits"] == wallet + amount
    key, row = next((k,r) for k,r in j["entries"].items() if k.startswith(company.PREFIX))
    assert row["payer"] == budget.VENTURE and row["payee"] == budget.WALLET and row["payee_external"]
    assert row["payee_before"] == wallet and row["payee_after"] == wallet + amount
    assert economy_audit.inspect(s)["balanced"]

    assert client.post("/api/save", json={"slot_name":"dividend-booked"}).get_json()["success"]
    assert client.post("/api/load", json={"slot_name":"dividend-booked"}).get_json()["success"]
    s = e.state
    assert company_sheet(client) == paid
    assert "error" in client.post("/api/action", json={"action":a}).get_json()
    assert s.character["credits"] == wallet + amount
    s.economic_ledger["entries"][key] = dict(s.economic_ledger["entries"][key],reference="unrelated")
    assert not company_sheet(client)["verified"]
    assert not economy_audit.inspect(s)["checks"]["ceres_company_statement"]
