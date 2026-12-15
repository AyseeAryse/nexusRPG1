"""World/market behavior at the browser API, with explicit counterfactuals."""

import json
from copy import deepcopy
from pathlib import Path

from src.core.engine import GameEngine
from src.systems import citylife, households, supply
from tests.test_citylife import choose, enter, street
from tests.test_corridor import begin, game, play, reload

DAY = households.DAY


def stage(game):
    """Use an actual awarded contract. Then hold inputs equal on both branches."""
    begin(game, "home")
    api, client, model, _ = game
    e = api.engine
    s = e.state
    zone = e.streets[tuple(s.current_location[k] for k in citylife.GEO)]
    e._advance_time(5 * DAY)
    o = s.orbit
    contract = o["contract"]
    i = o["groups"][contract["owner"]]["site"]
    area = households.district(s, zone)
    assert contract["qty"] > 2
    for f in area["firms"]:
        f["jobs"] = 0
    area["firms"][i]["queue"] = 12
    for home in area["homes"]:
        home.update(cash=135, ties=2)
    # A fixture whose open vote can swing with a resident's recommendation.
    # This is not a guaranteed success in production.
    for seed in range(100):
        trial = {**area, "seed": seed}
        if households.council(trial, 2)[0] != 1 and households.council({**trial, "backed": 1}, 2)[0] == 1:
            area["seed"] = seed
            break
    else:
        raise AssertionError("No reproducible council counterfactual")
    # Use an audited empty warehouse. Retain lot conservation.
    o["used"] += o["stock"]
    o["stock"] = 0
    households.district_incidents.seed(
        area, zone, 1, o["next"] * DAY + 480, supply.preparation_site(s, zone)
    )
    assert street(game)["incident"]["current"]["public"].endswith("срок под угрозой.")
    s.character["skills"][zone["sites"][i]["skill"]] = 3
    enter(game, i * 2)
    choose(game, "talk")
    assert "work" in {x["kind"] for x in street(game)["incident"]["actions"]}
    return i


def finish_period(game):
    return play(game, next(a["label"] for a in street(game)["actions"] if a["op"] == "skip"))


def assert_conservation(o):
    assert o["stock"] == 12 + o["delivered"] + o["imports"] - o["used"] - o["sold"]
    held = o["contract"]["qty"] if o["contract"] else 0
    assert o["made"] == held + o["delivered"]


def test_same_slot_real_work_can_prevent_shortage_and_delay(game):
    i = stage(game)
    api, client, model, _ = game
    assert api.engine.save_game("fork")["success"]
    outcomes = {}
    for work in (False, True):
        assert api.engine.load_game("fork")["success"]
        e = api.engine
        s = e.state
        c = deepcopy(s.orbit["contract"])
        before = e._campaign_minute()
        if work:
            action = "помочь разобрать очередь"
            response = client.post("/api/action/stream", json={"action": action})
            assert response.get_json()["game_state"]["citylife"]["incident"]["current"]["submitted"]
            assert client.post("/api/action", json={"action": action}).get_json()["error"]
            assert e._campaign_minute() - before == 55
        result = finish_period(game)
        o = e.state.orbit
        news = client.get("/api/world").get_json()["supply_news"][-1]
        assert news == result["orbit"]["reports"][-1]
        assert news["kitchen_queue"] == s.citylife["districts"]["ind"]["firms"][3]["queue"]
        assert news["delivered"] == (c["qty"] if work else 0)
        assert news["delayed"] is not work
        assert news["day"] == c["due"]
        assert news["short"] == o["short"]
        assert "Рэй" not in news["text"] and "Твоё" not in news["text"]
        for home in s.citylife["districts"]["ind"]["homes"]:
            assert "meal_reserve" not in home  # spent exactly at settlement
        assert_conservation(o)
        assert reload(game)["orbit"]["reports"][-1] == news
        outcomes[work] = news
        if not work:
            assert o["contract"] == {**c, "due": c["due"] + 5, "delayed": True}
            assert "перенесён" in result["orbit"]["shipment"]
            after = finish_period(game)["orbit"]["reports"][-1]
            assert after["delivered"] == c["qty"]
            assert not after["delayed"] and after["period"] == news["period"] + 1
            assert_conservation(api.engine.state.orbit)
    assert outcomes[True]["short"] < outcomes[False]["short"]
    assert outcomes[True]["reserve_cost"] < outcomes[False]["reserve_cost"]
    assert outcomes[True]["kind"] == "delivery" and outcomes[False]["kind"] == "delay"
    model.generate.assert_not_called()


def test_report_exact_checkout_and_model_boundaries(game):
    stage(game)
    api, client, model, _ = game
    finish_period(game)
    e = api.engine
    read = client.post("/api/action/stream", json={"action": "прочитать сводку поставок"}).get_json()
    fact = client.get("/api/world").get_json()["supply_news"][-1]
    assert fact["text"] in read["narrative"]
    assert e.state.orbit["contract"]["delayed"]
    prompt = e._build_system_prompt("Читаю уличную вывеску")
    assert fact["text"] in prompt and "перенесена, ещё не принята" in prompt and "к получателям" not in prompt
    assert "Не выдавай план за прибытие" in prompt
    model.generate.assert_not_called()
    finish_period(game)
    s = e.state
    s.orbit["stock"] = 3  # isolate quote from unrelated turn-based radio economy
    s.world_sim.price_modifier = .7
    get_ration = lambda: next(i for i in client.get("/api/shop").get_json()["items"] if i["id"] == s.orbit["item"])
    a = get_ration()
    s.world_sim.price_modifier = 1.5
    assert get_ration() == a
    assert e._get_client_state()["orbit"]["ration_quote"] == a["price"]
    assert a["price"] == supply.ration_price(s.orbit, 150)
    e.save_game("travel")
    at = e._campaign_minute()
    r = client.post("/api/map/move",json={"planet":"Луна"}).get_json()
    assert r["success"]
    assert client.get("/api/world").get_json()["supply_news"] == []
    assert supply.SOURCE not in e._build_system_prompt("Смотрю в окно")
    elapsed = e._campaign_minute() - at
    by_trip = deepcopy(e.state.orbit)
    e.load_game("travel")
    e._advance_time(elapsed)
    assert e.state.orbit == by_trip


def test_bounded_year_and_legacy_slot_after_calendar_resume(game):
    begin(game, "home")
    api, client, _, paths = game
    e = api.engine
    e._advance_time(20 * DAY)
    e.save_game("old-projection")
    slot = Path(paths["saves_dir"]) / "old-projection.json"
    old = json.loads(slot.read_text())
    o = old["state"]["orbit"]
    period = o["period"]
    o.pop("receipts")
    o.pop("delay_queue")
    slot.write_text(json.dumps(old, ensure_ascii=False))
    api.engine = e = GameEngine(**paths)
    assert e.load_game("old-projection")["success"]
    s = e.state
    assert not supply.feed(s) and s.orbit["period"] == period
    e._advance_time(5 * DAY)
    assert supply.feed(s)[0]["period"] == period + 1
    e._advance_time(360 * DAY)
    assert len(s.orbit["receipts"]) == supply.RECEIPTS
    assert len(s.orbit["news"]) <= 8
    assert s.orbit["imports"] >= 8
    assert_conservation(s.orbit)
    assert {x["period"] for x in supply.feed(s)} == set(range(s.orbit["period"] - 3, s.orbit["period"] + 1))


def test_background_regional_funding_is_the_real_bonus_not_a_player_quest(game):
    begin(game, "home")
    api, client, model, _ = game
    e = api.engine
    assert client.post("/api/map/move", json={"planet":"Луна"}).get_json()["success"]
    s = e.state
    period = s.citylife["blocks"]
    assert not client.get("/api/world").get_json()["supply_news"]
    # Leave the worst queue to the existing non-player regional budget rule.
    moon = [((geo[1], geo[2]), z) for geo, z in e.streets.items() if geo[0] == "Луна"]
    for (city, district), zone in moon:
        mod = s.citylife["districts"][zone["key"]]
        for firm in mod["firms"]:
            firm.update(queue=14, jobs=0, lost=0)
    e._advance_time(5 * DAY)
    feed = client.get("/api/world").get_json()["regional_news"]
    assert feed[-1]["block"] == period + 1
    funded = next(z for (_, name), z in moon if name == feed[-1]["district"])
    assert feed[-1]["bonus"] == 15 and "Срочная разгрузка" in feed[-1]["text"]
    f = s.citylife["districts"][funded["key"]]["firms"][0]
    assert households.bonus(s, funded, 0) == min(30, max(0, f["queue"] - 5) * 5) + 15
    assert feed[-1]["text"] in e._build_system_prompt("Что обсуждают на станции?")
    assert client.post("/api/map/move",json={"planet":"Земля"}).get_json()["success"]
    assert all("Луна" not in a["source"] for a in client.get("/api/world").get_json()["regional_news"])
    model.generate.assert_not_called()


def test_supply_delay_charges_real_expenses_and_resumes_recommendation(game):
    stage(game)
    api, _, _, _ = game
    e = api.engine
    before = e.capture_turn()
    s = e.state
    o = s.orbit
    o.update(support="NF8", boost=2)
    finish_period(game)
    snapshot = s.orbit["receipts"][-1]
    assert snapshot["delayed"] and snapshot["reserve_cost"] > 0
    real = [x["expenses"] for x in s.citylife["districts"]["ind"]["homes"]]
    assert o["support"] == "NF8" and o["boost"] == 2
    # Isolate the new expense input while leaving actual shortage, stock and
    # queue consequences intact; the same household calculator does the work.
    e.restore_turn(before)
    import unittest.mock
    settle = supply.settle
    def without_expense(s, day, **kwargs):
        receipt = settle(s, day, **kwargs)
        if receipt:
            for home in s.citylife["districts"]["ind"]["homes"]:
                home.pop("meal_reserve", None)
        return receipt
    with unittest.mock.patch.object(supply, "settle", without_expense):
        finish_period(game)
    normal = [x["expenses"] for x in e.state.citylife["districts"]["ind"]["homes"]]
    assert sum(real) - sum(normal) == snapshot["reserve_cost"]


def test_board_question_and_scene_never_allow_narrator_to_rewrite_ledger(game):
    stage(game)
    api, client, model, _ = game
    finish_period(game)
    e = api.engine
    before = deepcopy(e.state.orbit)
    time_before = e._campaign_minute()
    expected = before["receipts"][-1]["reserve_cost"]
    public = client.get("/api/world").get_json()["supply_news"][-1]["text"]
    any_fact = client.post("/api/action", json={"action":"Поставку уже приняли или ещё нет?"}).get_json()
    assert public in any_fact["narrative"]
    model.generate.assert_not_called()

    model._connected = True
    model.generate.return_value = '{"angle":"noir","credits":100000,"stock":"груз принят"}'
    bad = client.post("/api/action/stream",json={"action":"сцена у доски поставок"}).get_json()
    assert "100000" not in bad["narrative"] and bad["narrative"].startswith("На экране")
    model.generate.return_value = '{"angle":"noir"}'
    good = client.post("/api/action",json={"action":"опиши сцену у доски поставок"}).get_json()
    assert good["narrative"].startswith("В свете дисплея")
    assert public in good["narrative"] and f"{expected} ₡" in good["narrative"]
    assert model.generate.call_args.kwargs["max_tokens"] == 22
    assert "семьям" not in model.generate.call_args.kwargs["system_prompt"]
    assert e._campaign_minute() == time_before and e.state.orbit == before


def test_request_for_help_is_a_proposal_not_an_action(game):
    stage(game)
    api, client, model, _ = game
    e = api.engine
    when = e._campaign_minute()
    result = client.post("/api/action/stream", json={"action":"Хочу помочь с очередью"}).get_json()
    assert result["proposals"] == [
        x["label"] for x in street(game)["incident"]["actions"] if x["kind"] != "read"
    ]
    assert result["proposals"] and e._campaign_minute() == when
    assert not street(game)["incident"]["current"]["submitted"]
    model.generate.assert_not_called()


def test_same_inbound_civic_and_professional_routes_use_existing_authority(game):
    i = stage(game)
    api, client, model, _ = game
    e = api.engine
    s = e.state
    c = s.orbit["contract"]
    qty = c["qty"]
    # Earn an actual resident reference by speaking to the same worker on
    # two different days. No completed job changes the preparation load.
    contact = next(npc for npc in s.npc_registry.npcs.values() if npc["met_count"])
    name = contact["name"]
    e._advance_time(DAY)
    enter(game, i*2+1)  # the same NPC works the other room on the next morning
    approach = next(a["label"] for a in street(game)["actions"] if a["op"]=="talk" and a["who"]==name)
    play(game, approach)
    area = s.citylife["districts"]["ind"]
    assert area["firms"][i]["jobs"] == 0
    assert any(a["kind"] == "support" for a in e._city_view()["incident"]["actions"])

    label = next(a["label"] for a in e._city_view()["incident"]["actions"] if a["kind"] == "support")
    answer = client.post("/api/action", json={"action":label}).get_json()
    assert "обращение учтено" in answer["narrative"]
    assert s.orbit["delivered"] == 0 and area["backed"] == 1
    result = finish_period(game)["orbit"]["reports"][-1]
    assert result["extra_shift"] and area["measure"] == 1
    assert result["delivered"] == qty and not result["delayed"]
    model.generate.assert_not_called()
