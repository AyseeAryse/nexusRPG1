"""One public invoice, limited lender exposure and no duplicate disbursement."""
from copy import deepcopy

import pytest

from src.systems import economic_ledger as ledger, economy_audit, market_network as network
from tests.test_corridor import game  # noqa: F401
from tests.test_corridor_commerce import DAY, accounts, setup
from tests.test_public_accounts import bookmap, statement
from tests.test_solar_exchange import local


@pytest.mark.parametrize("legacy,edge", [(False, False), (True, False), (False, True)])
def test_assignment_of_invoice_proceeds_is_saved_and_paid_only_after_receipt(game, legacy, edge):
    api, client, s, m, _, _ = setup(game)
    e = api.engine
    spec = m["policy"]["lunar"]
    if edge:
        # Fixed fee and principal together consume the accepted invoice.
        m["policy"]["credit"].update(draw_cap=270, fee_bp=8000)
        shortfall = 150
    else:
        shortfall = 132
    spec["reorder_at_or_below"] = 12
    j = s.economic_ledger
    residual = network.dispatch_cost(spec) - shortfall
    ledger.transfer(j, "test:carrier:expense", network.CARRIER, network.CREW,
                    ledger.balance(j, network.CARRIER) - residual,
                    e._campaign_minute(), "Ранее оплаченный рейс", "test")
    e._advance_time(15 * DAY)
    order = m["order"]
    ref = order["id"]
    credit = order["credit"]
    expected_fee = (shortfall * m["policy"]["credit"]["fee_bp"] + 9999) // 10000
    assert (credit["principal"], credit["fee"], order["total"]) == (shortfall, expected_fee, 270)
    assert credit["settlement"] == "reserved_invoice"
    if legacy:
        # Serialized schema of an already-disbursed loan from the previous build.
        del credit["settlement"]
    assert ledger.balance(j, network.LENDER) == 400 - shortfall
    assert ledger.balance(j, network.ESCROW) == 270 and not ledger.balance(j, network.CARRIER)
    assert not any(ref + ":" + kind in j["entries"] for kind in ("principal", "fee", "received"))
    assert m["in_transit"] == 2 and m["received"] == 0
    assert "polar_supply" not in bookmap(client)
    zone = next(z["key"] for geo, z in e.streets.items() if geo[:2] == ("Луна", "Южнополярная колония"))
    local(e, zone)
    before = bookmap(client)["polar_supply"]
    assert before["contract_credit"] == {"principal": shortfall, "fee": expected_fee, "days": credit["due_day"] - m["epoch"]}
    assert before["received"] == 6480 and before["paid"] == 0
    assert before["balanced"]
    pending = statement(client)["freight_contracts"]
    assert pending["verified"] and pending["gross"] == pending["base"]["gross"]
    assert pending["additional"]["outstanding"] == shortfall and pending["additional"]["pending_fee"] == expected_fee
    assert pending["additional"]["committed"] == 270 and pending["additional"]["gross"] == 0

    for endpoint in ("/api/action", "/api/action/stream"):
        out = client.post(endpoint, json={"action": "Публичные бюджеты"}).get_json()
        assert f"тело {shortfall} ₡" in out["narrative"]
        assert network.LENDER not in repr(out) and network.CARRIER not in repr(out)
    assert economy_audit.inspect(s)["checks"]["calloff_credit"]
    original = deepcopy(j)
    credit["fee"] += 1
    assert not economy_audit.inspect(s)["checks"]["calloff_credit"]
    credit["fee"] -= 1
    assert j == original

    assert client.post("/api/save", json={"slot_name": "in-flight-invoice"}).get_json()["success"]
    outcomes = []
    for _ in range(2):
        assert client.post("/api/load", json={"slot_name": "in-flight-invoice"}).get_json()["success"]
        e = api.engine
        assert bookmap(client)["polar_supply"] == before
        e._advance_time(5 * DAY)
        s, m = e.state, e.state.citylife[network.KEY]
        j = s.economic_ledger
        receipt = j["entries"].get(ref + ":received")
        net = 270 - shortfall - expected_fee
        assert (receipt["amount"] if receipt else 0) == (270 if legacy else net)
        assert j["entries"][ref + ":principal"]["payer"] == (network.CARRIER if legacy else network.ESCROW)
        assert j["entries"][ref + ":fee"]["amount"] == expected_fee
        assert ledger.balance(j, network.CARRIER) == net
        assert ledger.balance(j, network.LENDER) == 400 + expected_fee and not ledger.balance(j, network.ESCROW)
        assert m["in_transit"] == 0 and m["received"] == 2
        report = bookmap(client)["polar_supply"]
        assert "contract_credit" not in report
        assert report["received"] == 6480 and report["paid"] == 270 and report["cash"] == 6210
        assert report["payment_types"] == [{"label": "Принятая перевозка или поставка", "amount": 270, "unit": "₡"}]
        assert report["balanced"]
        freight = statement(client)["freight_contracts"]
        assert freight["verified"] and freight["gross"] == freight["base"]["gross"] + 270
        extra = freight["additional"]
        assert extra["gross"] == 270 and extra["delivered"] == 2
        assert (extra["committed"],extra["outstanding"],extra["pending_fee"]) == (0,0,0)
        assert (extra["principal"],extra["interest"],extra["cash_after_credit"]) == (shortfall,expected_fee,net)
        assert extra["carrier_wire"] == (270 if legacy else net)
        assert sum(extra[k] for k in ("modules","handling","voyage")) == network.dispatch_cost(spec)
        assert not any(k in repr(freight) for k in (network.CARRIER,network.LENDER,network.ESCROW))
        key = ref + ":handling"
        original_row = j["entries"][key]
        j["entries"][key] = dict(original_row, minute=original_row["minute"] + 1)
        assert statement(client)["freight_contracts"] == {"verified":False}
        j["entries"][key] = original_row

        assert any("погашена после приёмки" in x["text"] for x in client.get("/api/world").get_json()["cargo_news"])
        accounts(s, m)
        posted = {key: row for key, row in j["entries"].items() if key.startswith(ref + ":")}
        outcomes.append((posted, report))
    assert outcomes[0] == outcomes[1]


def test_unbacked_invoice_never_draws_loan_or_removes_cargo(game):
    api, _, s, m, _, _ = setup(game)
    day = m["epoch"] + 15
    total = m["policy"]["lunar"]["invoice_total"]
    m["order"] = {"id": f"corridor:filters:{day}", "quantity": 2, "total": total, "expires_day": day + 10}
    order = m["order"]
    j = s.economic_ledger
    ledger.transfer(j, "test:other-collateral", network.BUYER, network.ESCROW, total,
                    api.engine._campaign_minute(), "Несвязанный депозит", "test")
    balance, warehouse = ledger.balance(j, network.LENDER), m["available_modules"]
    row = {"capacity": 10}
    network.dispatch_filters(s, m, row, day, m["policy"]["lunar"])
    assert row == {"capacity": 10, "filters_waiting": 2}
    assert m["available_modules"] == warehouse and not m["in_transit"]
    assert ledger.balance(j, network.LENDER) == balance and "credit" not in order


def test_debt_one_credit_above_invoice_prevents_loading(game):
    api, _, s, m, _, _ = setup(game)
    m["policy"]["lunar"]["reorder_at_or_below"] = 12
    m["policy"]["credit"].update(draw_cap=270, fee_bp=8001)
    j = s.economic_ledger
    ledger.transfer(j, "test:carrier:other-work", network.CARRIER, network.CREW, 188,
                    api.engine._campaign_minute(), "Обязательства до новой отправки", "test")
    api.engine._advance_time(15 * DAY)
    order = m["order"]
    assert "credit" not in order and "dispatched_day" not in order
    assert m["in_transit"] == 0 and not m["received"]
    assert ledger.balance(j, network.ESCROW) == 270 and ledger.balance(j, network.LENDER) == 400
    accounts(s, m)


def prepare_freight_disclosure(game):
    api, client, s, m, _, _ = setup(game)
    e = api.engine
    spec = m["policy"]["lunar"]
    spec["reorder_at_or_below"] = 12
    j = s.economic_ledger
    shortfall = min(132, m["policy"]["credit"]["draw_cap"])
    left = network.dispatch_cost(spec) - shortfall
    ledger.transfer(j,"qa:past-carrier-cost",network.CARRIER,network.CREW,
                    ledger.balance(j,network.CARRIER)-left,e._campaign_minute(),"Предыдущие работы","qa")
    e._advance_time(15 * DAY)
    order = m["order"]
    assert order and order["credit"]["principal"] == shortfall
    zone = next(z["key"] for geo,z in e.streets.items() if geo[:2] == ("Луна","Южнополярная колония"))
    local(e,zone)
    next_day = (order["arrival_day"] - 1) * DAY + 480
    e._advance_time(next_day - e._campaign_minute())
    assert statement(client)["freight_contracts"]["additional"]["outstanding"] == shortfall
    return e,order


def test_refunded_booking_does_not_look_like_paid_freight(game):
    api,client,s,m,_,_ = setup(game)
    e = api.engine
    m["policy"]["closures"] = [[15, 60]]
    m["policy"]["lunar"]["reorder_at_or_below"] = 12
    e._advance_time(45 * DAY)
    lunar = next(z["key"] for key,z in e.streets.items() if key[:2] == ("Луна","Южнополярная колония"))
    local(e,lunar)
    r = statement(client)["freight_contracts"]
    assert r["verified"] and r["additional"]["expired"] == 270
    assert r["additional"]["gross"] == r["additional"]["draw"] == r["additional"]["delivered"] == 0
    assert r["gross"] == r["base"]["gross"]
