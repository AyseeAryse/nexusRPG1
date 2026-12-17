"""Repay the accepted-food debt without stripping the next productive cycle."""

from src.systems import economic_ledger as ledger, solar_exchange as trade, solar_restart as restart
from tests.test_corridor import game  # noqa:F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def test_accepted_shipments_cannot_consume_the_only_harvest_budget(game):
    api, client, s, _ = standard(game)
    e = api.engine
    m, j = s.solar_exchange, s.economic_ledger
    owner, buyer = (m["cfg"]["operating_accounts"][k] for k in ("mars","belt"))
    step(e, 450)
    m[restart.KEY]["contract"] = {"ref":"fixture:accepted-recovery", "accepted":m["epoch"] + 440,
                                   "remaining":2_000,"principal":2_000,"paid":0,"advance":0}
    # Use a real dispatch and real escrow. Snapshot before acceptance.
    day = m["epoch"] + 450
    lane = next(x for x in m["cfg"]["lanes"] if x["id"] == "mars_to_belt_food")
    original = [x for x in m["orders"] if x["id"] == f"solar:{lane['id']}:{day}"]
    assert len(original) == 1
    first = original[0]
    assert first["qty"] > 8
    returned = first["qty"] - 8
    credit = returned * first["unit_price"]
    ledger.transfer(j, first["id"] + ":partial-release", trade.ESCROW, buyer, credit,
                    e._campaign_minute(), "Часть описи перенесена до отправки", first["id"])
    first["qty"] -= returned
    first["value"] -= credit
    m["stock"]["mars_food"] += returned
    m["totals"]["sent_mars_food"] -= returned
    assert first["value"] == 2_880
    # Simulate obligations still draining the Mars wallet before a receipt,
    # without fabricating any cash. Drain to zero; actual accepted sales refill.
    ledger.open_account(j,"fixture:prior-cost",0,"Earlier operating bills in stress test")
    assert client.post("/api/save",json={"slot_name":"restart-collection-fork"}).get_json()["success"]
    outcomes = {}
    for tag in ("legacy","protected"):
        assert client.post("/api/load",json={"slot_name":"restart-collection-fork"}).get_json()["success"]
        s=e.state; m=s.solar_exchange; j=s.economic_ledger
        if tag=="legacy":
            m["cfg"][restart.KEY].pop("protect_working_cash")
        # Replay trading until five days before the targeted shipment, then
        # isolate its receipt; protect a named operating cycle on both forks.
        step(e, first["due"]-day-5)
        now = e._campaign_minute()
        amount = ledger.balance(j,owner)
        assert amount > 0
        ledger.transfer(j,"fixture:running-costs",owner,"fixture:prior-cost",amount,now,
                        "Оплата хозяйственных обязательств перед получением выручки","fixture")
        # The old rate must have a chance to collect on this shipment; if an
        # earlier one already settled part of the debt, use its real remainder.
        pending = next(x for x in m["orders"] if x["id"]==first["id"])
        c = m[restart.KEY]["contract"]
        previous = c["remaining"]
        assert previous > 0
        m["stock"]["mars_parts"] = 1
        m["opening"]["mars_parts"] = (1 + m["totals"].get("used_mars_parts",0) -
                                      m["totals"].get("received_mars_parts",0))
        # Test both checks before and after real food acceptance. Consider
        # replenishment underway in the next two normal trading windows.
        assert restart.protected_working_cash(m) >= m["cfg"]["production"]["mars_crop_operating_cost"]
        assert pending["destination"]=="belt"
        step(e, 5)
        row = next(x for d in m["reports"] if d["day"]==first["due"] for x in d["arrived"]
                   if x.get("restart_payment") and x["origin"]=="mars" and x["destination"]=="belt")
        payment = row["restart_payment"]
        assert c["remaining"] + c["paid"] == c["principal"]
        assert c["remaining"] >= previous - first["value"] // 4
        local(e,"farm")
        assert any("В счёт аванса" in item["text"] for item in client.get("/api/world").get_json()["solar_news"])
        local(e,"ind")
        assert not any("В счёт аванса" in item["text"] for item in client.get("/api/world").get_json()["solar_news"])
        cash = ledger.balance(j,owner)
        crop, _, _ = trade.production(s, m, first["due"] + 5)
        outcomes[tag] = (payment, c["remaining"], cash, crop)
        assert ledger.reconcile(j)
    assert outcomes["legacy"] == ({"paid":720, "deferred":0, "remaining":1_280}, 1_280, 2_710, 0)
    assert outcomes["protected"] == ({"paid":0, "deferred":720, "remaining":2_000}, 2_000, 3_430, 64)
    assert outcomes["protected"][0]["deferred"] > outcomes["legacy"][0]["deferred"]


def test_petition_requires_local_sponsor_then_council_decides_one_receipt(game):
    from src.systems import citylife, restart_council

    api, client, s, _ = standard(game)
    e = api.engine
    m = s.solar_exchange
    step(e, 480)
    now = e._campaign_minute()
    c = {"ref":"fixture:petition-recovery", "accepted":m["epoch"]+300,
         "remaining":10_000,"principal":10_000,"paid":0,"advance":0,
         "last_deferred":{"ref":"fixture:previous-receipt", "minute":now-1}}
    m[restart.KEY]["contract"] = c
    command = restart_council.PREFIX + "fixture:previous-receipt"
    local(e,"farm")
    zone = e.streets[tuple(s.current_location.get(k) for k in citylife.GEO)]
    assert not client.get("/api/world").get_json()["restart_petitions"]
    assert "error" in client.post("/api/action",json={"action":command}).get_json()

    sponsor = citylife.citizen(s,zone,0,0)
    s.npc_registry.register(sponsor)
    s.npc_registry.npcs[sponsor["name"]]["trust"] = 2
    assert client.get("/api/world").get_json()["restart_petitions"][0]["action"] == command
    local(e,"prod")
    assert "error" in client.post("/api/action",json={"action":command}).get_json()
    local(e,"farm")
    s.character["age"] = 12
    assert "error" in client.post("/api/action",json={"action":command}).get_json()
    s.character["age"] = 28
    assert client.post("/api/save",json={"slot_name":"sponsored-petition"}).get_json()["success"]
    outcomes = {}
    for path in ("wait","petition","declined","expired"):
        assert client.post("/api/load",json={"slot_name":"sponsored-petition"}).get_json()["success"]
        s=e.state; m=s.solar_exchange; j=s.economic_ledger; c=m[restart.KEY]["contract"]
        mars,belt = (m["cfg"]["operating_accounts"][k] for k in ("mars","belt"))
        if path != "wait":
            p = client.post("/api/action/stream",json={"action":command}).get_json()
            assert "Совет принял" in p["narrative"] and c["petition"]["status"] == "filed"
            assert c["remaining"] == 10_000 and c["paid"] == 0
            assert "error" in client.post("/api/action",json={"action":command}).get_json()
            assert client.post("/api/save",json={"slot_name":"submitted-petition"}).get_json()["success"]
            assert client.post("/api/load",json={"slot_name":"submitted-petition"}).get_json()["success"]
            s=e.state; m=s.solar_exchange; j=s.economic_ledger; c=m[restart.KEY]["contract"]
        # Keep a real part in place: the default priority reserves 3,200.
        stock = 2 if path=="declined" else 1
        m["opening"]["mars_parts"] += stock - m["stock"]["mars_parts"]
        m["stock"]["mars_parts"] = stock
        day = citylife.day_at(e._campaign_minute()) + 1
        minute = trade.moment(day)
        if path == "expired":
            c["petition"]["expires"] = minute
        j = s.economic_ledger
        ledger.open_account(j,"fixture:petition-prior-costs",0,"Existing invoice paid before sale")
        ledger.transfer(j, "fixture:prepaid-cost", mars, "fixture:petition-prior-costs",
                        ledger.balance(j,mars),minute,"Existing paid invoice","fixture")
        ref = f"solar:mars_to_belt_food:{day - 100}"
        n, amount, freight = 14, 5_040, 340
        # Keep real cash, slots and material audited; this fixture makes a
        # correctly funded voyage available for an exactly timed acceptance.
        ledger.transfer(j,ref+":reserve",belt,trade.ESCROW,amount+freight,minute,"Заказ припасов",ref)
        m["stock"]["mars_food"] -= n
        m["totals"]["sent_mars_food"] += n
        body = {"id":ref,"origin":"mars","destination":"belt","cargo":"food","qty":n,
                "seller":mars,"buyer":belt,"handler":belt,"value":amount,"freight":freight,
                "sent":day-100,"due":day,"route":"ROUTE-MC"}
        m["orders"].append(body)
        arrived = trade.accept(s,m,day)
        order = next(x for x in arrived if x["id"]==ref)
        outcomes[path] = (order["restart_payment"],ledger.balance(j,mars))
        assert ledger.reconcile(j) and all(trade.check(s).values())
    assert outcomes["wait"] == ({"paid":1260,"deferred":0,"remaining":8_740}, 3_780)
    assert outcomes["petition"] == ({"paid":0,"deferred":1260,"remaining":10_000,"petition":"approved"}, 5_040)
    assert outcomes["declined"] == ({"paid":1260,"deferred":0,"remaining":8_740,"petition":"declined"}, 3_780)
    assert outcomes["expired"][0]["petition"] == "expired"
