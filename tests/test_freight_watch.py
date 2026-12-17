"""A profession consumes a real budget, not a generated reward."""

from copy import deepcopy

from src.systems import economic_ledger as ledger, freight_watch as watch, solar_exchange as trade
from tests.test_corridor import game  # noqa:F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def get_order(game):
    api, client, s, _ = standard(game)
    step(api.engine, 475)
    m = s.solar_exchange
    m["cfg"]["freight_tender"]["limited_windows"] = [[480, 510, 1]]
    step(api.engine, 5)
    cycle = m["epoch"] + 480
    part = next(o for o in m["orders"] if o["route"] == "ROUTE-MC" and o["sent"] == cycle)
    assert part["cargo"] == "parts" and part["due"] - cycle == 100
    return api, client, s, part


def qualify(s):
    s.character.update(specialization="SPEC_PILOT", age=30)
    s.character["skills"]["piloting"] = 3


def act(client, command, streamed=False):
    url = "/api/action/stream" if streamed else "/api/action"
    return client.post(url, json={"action": command}).get_json()


def test_only_real_freight_pays_one_qualified_local_pilot(game):
    api, client, s, part = get_order(game)
    e, ref = api.engine, part["id"]
    command = watch.PREFIX + ref
    qualify(s)
    local(e, "farm")
    assert all(x["action"] != command for x in watch.options(e))
    assert "error" in act(client, command)  # ETA exists but no dock acceptance.
    assert ref + ":watch-hold" not in s.economic_ledger["entries"]
    step(e, 100)
    assert client.post("/api/save", json={"slot_name": "at-dock"}).get_json()["success"]
    assert client.post("/api/load", json={"slot_name": "at-dock"}).get_json()["success"]
    s = e.state
    m, j = s.solar_exchange, s.economic_ledger
    record = m[watch.KEY][ref]
    assert record["qty"] == part["qty"] and record["since"] == trade.moment(part["due"])
    assert j["entries"][ref + ":watch-hold"]["amount"] == 120
    assert j["entries"][ref + ":watch-hold"]["payer"] == j["entries"][ref + ":freight"]["payee"]
    assert j["entries"][ref + ":congestion"]["payee"] == trade.MC_SLOT_RESERVE
    cash, now, stock = s.character["credits"], e._campaign_minute(), deepcopy(m["stock"])
    public = client.get("/api/world").get_json()
    assert any(x["action"] == command for x in public["freight_watch"])
    assert "120 ₡" not in str(public["solar_news"])
    assert watch.RESERVE not in str(public["solar_news"]) + str(public["freight_watch"])

    # Qualification is rechecked at submission; a stale button must not work.
    for attribute, invalid in (("specialization", "SPEC_STUDENT"), ("age", 12)):
        previous = s.character[attribute]
        s.character[attribute] = invalid
        assert client.get("/api/world").get_json()["freight_watch"] == []
        assert "error" in act(client, command)
        s.character[attribute] = previous
    s.character["skills"]["piloting"] = 2
    assert "error" in act(client, command, streamed=True)
    qualify(s)
    local(e, "prod")
    assert "error" in act(client, command)
    local(e, "farm")
    assert s.character["credits"] == cash and e._campaign_minute() == now
    refused = f"solar:mars_to_belt_food:{part['sent']}"
    assert "error" in act(client, watch.PREFIX + refused)
    assert refused + ":watch-hold" not in j["entries"]

    out = act(client, command, streamed=True)
    assert "120 ₡" in out["narrative"]
    assert m["stock"] == stock and s.character["credits"] == cash + 120
    assert e._campaign_minute() == now + 45
    earnings = j["entries"][ref + ":watch-pay"]
    assert (earnings["payer"], earnings["payee"], earnings["amount"], earnings["minute"]) == (
        watch.RESERVE, watch.WALLET, 120, now + 45)
    assert "error" in act(client, command)
    assert ledger.reconcile(j)
    assert client.post("/api/save", json={"slot_name": "paid-watch"}).get_json()["success"]
    assert client.post("/api/load", json={"slot_name": "paid-watch"}).get_json()["success"]
    assert "error" in act(client, command, streamed=True)
    assert e.state.character["credits"] == cash + 120
    step(e, 4)
    assert ref + ":watch-fallback" not in e.state.economic_ledger["entries"]


def test_expiring_absent_player_does_not_hold_up_delivery(game):
    api, client, s, part = get_order(game)
    e, ref = api.engine, part["id"]
    cash = s.character["credits"]
    assert client.post("/api/save", json={"slot_name": "before-unattended-arrival"}).get_json()["success"]
    step(e, 104)
    expected = deepcopy((s.solar_exchange, s.economic_ledger))
    assert client.post("/api/load", json={"slot_name": "before-unattended-arrival"}).get_json()["success"]
    s = e.state
    step(e, 100)
    # Same accepted cargo and receipted wage even if the transient board forgets
    # its card before the wage deadline (independent review edge case).
    report = next(r for r in s.solar_exchange["reports"]
                  if r["day"] == part["due"] and r["arrived"])
    archived = report["arrived"]
    report["arrived"] = []
    qualify(s)
    local(e, "farm")
    assert watch.PREFIX + ref in [o["action"] for o in watch.options(e)]
    now = e._campaign_minute()
    e._advance_time(s.solar_exchange[watch.KEY][ref]["until"] - now - 45)
    assert ref in s.solar_exchange[watch.KEY]
    assert "error" in act(client, watch.PREFIX + ref)
    e._advance_time(45)  # precise deadline, before the next five-day world tick
    m, j = s.solar_exchange, s.economic_ledger
    report["arrived"] = archived
    assert (m, j) == expected
    assert ref not in m[watch.KEY]
    paid = j["entries"][ref + ":watch-fallback"]
    assert paid["amount"] == j["entries"][ref + ":watch-hold"]["amount"]
    assert (paid["payer"], paid["payee"], paid["minute"]) == (
        watch.RESERVE, part["handler"], trade.moment(part["due"] + 3))
    assert j["entries"][ref + ":value"]["minute"] == trade.moment(part["due"])
    assert j["entries"][ref + ":value"]["amount"] == part["value"]
    qualify(s)
    local(e, "farm")
    assert "error" in act(client, watch.PREFIX + ref)
    assert s.character["credits"] == cash and ledger.reconcile(j)


def test_academy_and_pilot_share_one_budget_and_existing_cargo(game):
    from src.systems import academic, citylife
    from tests.test_academic import choose

    api, client, s, part = get_order(game)
    e, ref = api.engine, part["id"]
    s.character.update(specialization="SPEC_STUDENT", age=22)
    assert academic.start(s, e.streets, e.kb.get_file(citylife.FILE), e._campaign_minute())
    step(e, 100)
    local(e, "farm")
    apprentice, pilot = watch.PRACTICUM_PREFIX + ref, watch.PREFIX + ref
    # The opening's case is now late. An educational bio and a closed, failed
    # hearing cannot make a permit; exercise the actual approved branch below.
    assert "error" in act(client, apprentice)
    assert "error" in act(client, pilot)
    assert academic.start(s, e.streets, e.kb.get_file(citylife.FILE), e._campaign_minute())
    for op in ("archive", "read", "return", "submit", "wait", "observatory"):
        choose(game, op)
    assert "error" in act(client, apprentice)
    choose(game, "practical")
    assert "error" in act(client, apprentice)
    local(e, "farm")
    assert f"60 ₡" in next(x["title"] for x in client.get("/api/world").get_json()["freight_watch"]
                            if x["action"] == apprentice)
    assert "Только штатный наставник" in e._build_system_prompt("Читаю объявления")
    assert "error" in act(client, pilot)
    s.character["age"] = 17
    assert "error" in act(client, apprentice, streamed=True)
    s.character["age"] = 22
    qualify(s)  # a certified pilot can also have a completed practicum
    j = s.economic_ledger
    cash = s.character["credits"]
    stock = deepcopy(s.solar_exchange["stock"])
    held = ledger.balance(j, watch.RESERVE)
    assert {apprentice, pilot} <= {x["action"] for x in watch.options(e)}
    assert client.post("/api/save", json={"slot_name": "both-roles"}).get_json()["success"]

    def reload_slot(slot):
        assert client.post("/api/load", json={"slot_name": slot}).get_json()["success"]
        return e.state

    now = e._campaign_minute()
    assert "Наставник подписал" in act(client, apprentice, streamed=True)["narrative"]
    receipt = {"port": "Белый Сад", "paid": 60, "supervised": True}
    assert client.get("/api/state").get_json()["academic_case"]["port_practicum"] == receipt
    prompt = e._build_system_prompt("Где я прошёл практику?")
    assert "практика: Белый Сад, наставник подписал ведомость, выплачено 60 ₡" in prompt
    assert ref not in repr(receipt)
    assert s.character["credits"] == cash + 60
    pair = j["entries"][ref + ":watch-pay"], j["entries"][ref + ":watch-supervisor"]
    assert [(x["payee"], x["amount"], x["minute"]) for x in pair] == [
        (watch.WALLET, 60, now + 45), (part["handler"], 60, now + 45)]
    assert s.solar_exchange["stock"] == stock
    assert ledger.balance(j, watch.RESERVE) == held - 120 and ledger.reconcile(j)
    assert client.post("/api/save", json={"slot_name": "practicum-completed"}).get_json()["success"]
    s = reload_slot("practicum-completed")
    assert "error" in act(client, pilot)
    assert "error" in act(client, apprentice)
    assert s.character["credits"] == cash + 60
    assert client.get("/api/state").get_json()["academic_case"]["port_practicum"] == receipt
    from src.systems import economy_audit
    sup = ref + ":watch-supervisor"
    j = s.economic_ledger
    row = j["entries"][sup]
    j["entries"][sup] = {**row, "reference": "wrong-contract"}
    assert ledger.reconcile(j)  # Cash alone doesn't prove a valid recorded internship.
    assert not economy_audit.inspect(s)["checks"]["solar_supervised_practicum"]
    assert "port_practicum" not in client.get("/api/state").get_json()["academic_case"]
    j["entries"][sup] = row
    assert economy_audit.inspect(s)["checks"]["solar_supervised_practicum"]

    s = reload_slot("both-roles")
    assert "120 ₡" in act(client, pilot)["narrative"]
    assert "error" in act(client, apprentice)
    assert s.character["credits"] == cash + 120
    assert ref + ":watch-supervisor" not in s.economic_ledger["entries"]

    s = reload_slot("both-roles")
    until = s.solar_exchange[watch.KEY][ref]["until"]
    e._advance_time(until - e._campaign_minute() - 45)
    assert "error" in act(client, apprentice) and "error" in act(client, pilot)
    e._advance_time(45)
    assert s.character["credits"] == cash
    journal = s.economic_ledger
    assert journal["entries"][ref + ":watch-fallback"]["amount"] == 120
    assert journal["entries"][ref + ":watch-fallback"]["minute"] == until
    assert ref + ":watch-supervisor" not in journal["entries"]
    assert ref + ":watch-pay" not in journal["entries"] and ledger.reconcile(journal)
    after_npc = deepcopy(journal)
    assert "error" in act(client, apprentice, streamed=True)
    assert "error" in act(client, pilot)
    assert e._campaign_minute() == until and journal == after_npc


def test_wrong_freight_reference_cannot_pay_out_a_reserved_watch(game):
    api, client, s, part = get_order(game)
    e, ref = api.engine, part["id"]
    qualify(s)
    step(e, 100)
    local(e, "farm")
    j = s.economic_ledger
    freight = ref + ":freight"
    j["entries"][freight] = {**j["entries"][freight], "reference": "wrong-contract"}
    assert ledger.reconcile(j)
    day, money = e._campaign_minute(), s.character["credits"]
    for streamed in (False, True):
        assert "error" in act(client, watch.PREFIX + ref, streamed=streamed)
    assert e._campaign_minute() == day and s.character["credits"] == money
    assert ref in s.solar_exchange[watch.KEY] and ref + ":watch-pay" not in j["entries"]
