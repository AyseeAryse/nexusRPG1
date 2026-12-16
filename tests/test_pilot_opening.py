"""A profession opens a game-world opportunity, not a separate campaign."""

from copy import deepcopy

from src.systems import opening_flight
from src.world.location import planet_arrival
from tests.test_corridor import begin, game, play, reload


def new(game, specialization="SPEC_PILOT", origin="ORIGIN_EARTH_SLUMS", age=27):
    _,client,_,_=game
    client.post("/api/character/create",json={
        "origin":origin,"specialization":specialization,"age":age,
    })
    return client.post("/api/game/start",json={"name":"Рэй"}).get_json()


def test_pilot_starts_at_a_real_port_and_flight_commits_once(game):
    api,client,model,_=game
    data=new(game)
    e=api.engine
    v=data["game_state"]
    source=v["location"]
    assert source["district"] == "Восточная гавань" and source["country"] == "Япония"
    assert v["ship"] is None and not e.state.active_quests
    assert "медслужба" in data["narrative"]
    assert v["citylife"]["opening"]["title"]=="Вакантная вахта"
    assert {a["kind"] for a in v["citylife"]["opening"]["actions"]} == {"read","pass"}
    slot="занять место второго пилота"
    assert client.post("/api/action",json={"action":slot}).get_json()["error"]
    known=play(game,"запросить условия рейса")
    assert {a["kind"] for a in known["citylife"]["opening"]["actions"]}=={"fly","pass"}
    e.save_game("pilot-decision")
    arrival,hours=planet_arrival(e.galaxy_map, "Земля", "Луна","Южнополярная колония","Пересадочный блок")
    t=e._campaign_minute()
    funds=e.state.character["credits"]
    done=play(game,slot)
    assert done["location"]==arrival
    assert done["ship"] is None and done["character"]["credits"] == funds+240
    assert e._campaign_minute()==t+20+hours*60
    assert client.post("/api/action/stream",json={"action":slot}).get_json()["error"]
    assert reload(game)["character"]["credits"]==funds+240
    assert api.engine.load_game("pilot-decision")["success"]
    assert play(game,"отказаться от места на рейсе")["location"]==source
    assert api.engine.state.character["credits"]==funds
    model.generate.assert_not_called()


def test_not_a_new_quest_and_expires_without_the_player(game):
    new(game)
    api,client,model,_=game
    e=api.engine
    boarding=deepcopy(e.state.citylife[opening_flight.KEY])
    move=client.post("/api/map/move",json={"district":"Индустриальный коридор"})
    assert move.get_json()["success"]
    assert client.get("/api/state").get_json()["citylife"]["opening"] is None
    assert client.post("/api/action",json={"action":"запросить условия рейса"}).get_json()["error"]
    play(game,"Подождать сутки")
    assert e.state.citylife[opening_flight.KEY]["contract"]=="expired"
    assert e._campaign_minute()>=boarding["until"]
    assert not e.state.active_quests and e.state.orbit["period"]==0
    assert reload(game)["citylife"]["opening"] is None
    model.generate.assert_not_called()


def test_non_pilot_and_authored_case_keep_original_starts(game):
    _, client, _, _ = game
    # A pilot in the classic corridor mode doesn't get moved.
    client.post("/api/character/create",json={"origin":"ORIGIN_EARTH_SLUMS","specialization":"SPEC_PILOT"})
    view=client.post("/api/game/start",json={"name":"Рэй","episode":"corridor/home"}).get_json()["game_state"]
    assert view["citylife"]["opening"] is None
    assert view["location"]["district"]=="Индустриальный коридор"


def test_solar_pilot_uses_carrier_surplus_and_background_freight_survives(game, monkeypatch):
    from src.systems import economic_ledger as ledger, economy_audit, economic_scale as scale
    from src.systems import lunar_filters, polar_procurement as polar, critical_shipment as shipment

    api, client, model, paths = game
    paths = {**paths, "economy_profile": True}
    for _, _, flag in scale.PILOTS:
        monkeypatch.delenv(flag, raising=False)
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    api.engine = type(api.engine)(**paths)
    opened = new(game)
    e = api.engine
    s = e.state
    offer = s.citylife[opening_flight.KEY]
    assert offer["reserve_backed"] and offer["quote"] == 240
    assert opened["game_state"]["citylife"]["opening"]
    play(game, "запросить условия рейса")
    assert client.post("/api/save", json={"slot_name": "funded-default"}).get_json()["success"]
    monkeypatch.delenv(scale.PROFILE_ENV)

    def restore():
        api.engine = type(e)(**paths)
        assert client.post("/api/load", json={"slot_name": "funded-default"}).get_json()["success"]
        return api.engine

    for free, flies in ((239, False), (240, True)):
        e = restore()
        s = e.state
        j = s.economic_ledger
        terms = s.citylife[polar.KEY]["route"]
        span = e.kb.get_file(shipment.CONTENT_FILE)["voyage_days"]
        floor = polar.tariff(terms, terms["capacity"], span)["cost"]
        surplus = ledger.balance(j, polar.CARRIER) - floor - free
        # Test-only preexisting expense frees no money and keeps replay valid.
        ledger.transfer(j, "test:paid-other-work", polar.CARRIER, polar.PORT, surplus,
                        e._campaign_minute(), "Тестовая работа", "test")
        now, cash, start = e._campaign_minute(), s.character["credits"], deepcopy(s.current_location)
        command = "занять место второго пилота"
        out = client.post("/api/action/stream", json={"action": command}).get_json()
        if not flies:
            assert "error" in out and e._campaign_minute() == now
            assert "fly" not in {a["kind"] for a in out["game_state"]["citylife"]["opening"]["actions"]}
            assert s.current_location == start and s.character["credits"] == cash
            assert opening_flight.HOLD not in j["entries"]
            assert opening_flight.ESCROW not in j["accounts"]
            continue
        assert "error" not in out and s.current_location["planet"] == "Луна"
        assert s.character["credits"] == cash + 240
        hold, post = (j["entries"][k] for k in (opening_flight.HOLD, opening_flight.PAY))
        assert (hold["payer"], hold["payee"], hold["amount"], hold["minute"]) == (
            polar.CARRIER, opening_flight.ESCROW, 240, now)
        assert (post["payer"], post["payee"], post["amount"], post["minute"]) == (
            opening_flight.ESCROW, opening_flight.WALLET, 240, e._campaign_minute())
        assert post["minute"] > hold["minute"] and ledger.balance(j, opening_flight.ESCROW) == 0
        assert ledger.balance(j, polar.CARRIER) == floor
        assert s.citylife[lunar_filters.KEY]["received"] == 0  # not the filter vessel
        assert client.post("/api/save", json={"slot_name": "funded-arrival"}).get_json()["success"]
        api.engine = type(e)(**paths)
        assert client.post("/api/load", json={"slot_name": "funded-arrival"}).get_json()["success"]
        assert "error" in client.post("/api/action", json={"action": command}).get_json()
        assert api.engine.state.character["credits"] == cash + 240
        assert economy_audit.inspect(api.engine.state)["checks"]["opening_flight_pay"]
        assert economy_audit.inspect(api.engine.state)["balanced"]
        j = api.engine.state.economic_ledger
        captured = j["entries"].pop(opening_flight.PAY)
        assert not economy_audit.inspect(api.engine.state)["checks"]["opening_flight_pay"]
        j["entries"][opening_flight.PAY] = captured

    physical = []
    for active in (False, True):
        e = restore()
        target = e._campaign_minute() + 14 * 1440
        if active:
            assert "error" not in client.post("/api/action", json={"action": command}).get_json()
        else:
            play(game, "отказаться от места на рейсе")
            assert opening_flight.PAY not in e.state.economic_ledger["entries"]
        e._advance_time(target - e._campaign_minute())
        filters = e.state.citylife[lunar_filters.KEY]
        physical.append(deepcopy((filters["stock"], filters["received"], filters["reports"])))
        assert e.state.citylife[polar.KEY]["contract"]["state"] == "paid"
        assert economy_audit.inspect(e.state)["balanced"]
    assert physical[0] == physical[1]
    model.generate.assert_not_called()


def test_abort_after_flight_tick_rolls_back_hold_and_retry_pays_once(game, monkeypatch):
    from src.systems import economic_scale as scale, economy_audit
    from tests.test_turn_recovery import campaign_snapshot

    api, client, _, paths = game
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    api.engine = type(api.engine)(**{**paths, "economy_profile": True})
    assert new(game)["game_state"]["citylife"]["opening"]
    play(game, "запросить условия рейса")
    e = api.engine
    before = campaign_snapshot(e)
    advance = e._advance_time
    command = {"action": "занять место второго пилота"}

    def interrupted(minutes):
        advance(minutes)
        assert opening_flight.HOLD in e.state.economic_ledger["entries"]
        assert opening_flight.PAY not in e.state.economic_ledger["entries"]
        assert e.state.current_location["planet"] == "Луна"
        raise RuntimeError("fault after simulated transit, before settlement")

    for endpoint in ("/api/action", "/api/action/stream"):
        with monkeypatch.context() as fault:
            fault.setattr(e, "_advance_time", interrupted)
            failed = client.post(endpoint, json=command)
            assert failed.status_code == 500 and "error" in failed.get_json()
        assert campaign_snapshot(e) == before
    assert "error" not in client.post("/api/action/stream", json=command).get_json()
    assert client.post("/api/action", json=command).get_json()["error"]
    assert e.state.character["credits"] == before["character"]["credits"] + 240
    assert economy_audit.inspect(e.state)["balanced"]


def test_later_budget_use_cannot_raid_the_reserved_pilot_payment(game, monkeypatch):
    from src.systems import economic_ledger as ledger, economic_scale as scale, economy_audit
    from src.systems import polar_procurement as polar, critical_shipment as shipment

    api, client, _, paths = game
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    api.engine = type(api.engine)(**{**paths, "economy_profile": True})
    assert new(game)["game_state"]["citylife"]["opening"]
    play(game, "запросить условия рейса")
    e, j = api.engine, api.engine.state.economic_ledger
    s = e.state
    terms = s.citylife[polar.KEY]["route"]
    floor = polar.tariff(terms, terms["capacity"], e.kb.get_file(shipment.CONTENT_FILE)["voyage_days"])["cost"]
    cash = s.character["credits"]
    advance = e._advance_time

    def competing_cost(minutes):
        assert ledger.balance(j, opening_flight.ESCROW) == 240
        available = ledger.balance(j, polar.CARRIER) - floor
        assert available >= 240
        ledger.transfer(j, "test:concurrent-port-fee", polar.CARRIER, polar.PORT, available,
                        e._campaign_minute() + 120, "Тестовое обязательство, возникшее в пути", "test")
        assert ledger.balance(j, polar.CARRIER) == floor
        advance(minutes)

    with monkeypatch.context() as flight:
        flight.setattr(e, "_advance_time", competing_cost)
        assert "error" not in client.post("/api/action", json={"action": "занять место второго пилота"}).get_json()
    assert s.character["credits"] == cash + 240
    ids = (opening_flight.HOLD, "test:concurrent-port-fee", opening_flight.PAY)
    hold, competing, paid = (j["entries"][k]["minute"] for k in ids)
    assert hold < competing < paid
    assert ledger.balance(j, opening_flight.ESCROW) == 0
    assert ledger.balance(j, polar.CARRIER) == floor and economy_audit.inspect(s)["balanced"]
