"""Chapter one browser endpoint paths run without narrator or adult resources."""
import pytest

from tests.test_corridor import game, play, reload


def begin(game):
    client = game[1]
    assert client.post("/api/character/create",json={"name":"Аки","age":12,"specialization":""}).status_code==200
    start=client.post("/api/game/start",json={"name":"Аки","episode":"ghetto/child"}).get_json()
    state=start["game_state"]
    assert state["character"]["credits"]==0
    assert state["character"]["age"]==12
    assert state["critical_shipment"] is None and state["mvp"] is None
    assert state["ghetto"]["deadline"]=="22:00"
    assert "для себя и отца" in start["narrative"]
    return state


def take(game, state, key, room=None):
    return play(game,next(a["label"] for a in state["ghetto"]["actions"]
                          if a["key"]==key and (not room or a["destination"]==room)))


def walk_to(game, state, room):
    for _ in range(6):
        if state["ghetto"]["location_id"]==room:
            return state
        graph=game[1].get("/api/map/location").get_json()["district_graph"]
        route=graph["routes"][room]["steps"]
        state=take(game,state,"move",route[0])
    raise AssertionError("Door should have been reached")


@pytest.mark.parametrize("route,places,room,tie",[("deal",2,"cafe","separate"),
                                                  ("neighbors",6,"hall","joint"),
                                                  ("timeout",3,"cafe","conflict")])
def test_dual_routes_timeout_and_morning_persist(game,route,places,room,tie):
    state=begin(game)
    assert reload(game)["ghetto"]==state["ghetto"]
    if route=="deal":
        state=take(game,state,"rin")
        assert "личных" in state["ghetto"]["journal"][-1]
        state=take(game,state,"deal")
    elif route=="neighbors":
        state=take(game,state,"move","hall")
        state=take(game,state,"haru")
        assert not any(a["key"]=="neighbors" for a in state["ghetto"]["actions"])
        state=take(game,state,"move","yard")
        state=take(game,state,"agreement")
        state=take(game,state,"move","hall")
        state=take(game,state,"neighbors")
    else:
        state=take(game,state,"wait")
        assert state["time"].endswith("22:00")
    assert game[0].engine.state.relationships["npc:haru:rin"]["kind"]==tie
    assert state["ghetto"]["shelter_places"]==places
    items=game[1].get("/api/inventory").get_json()
    assert sum(x.get("id")=="ghetto_"+route for x in items)==1
    assert reload(game)["ghetto"]==state["ghetto"]
    assert reload(game)["ghetto"]==state["ghetto"]
    assert items==game[1].get("/api/inventory").get_json()
    state=take(game,state,"morning")
    assert state["ghetto"]["stage"]=="morning"
    assert state["ghetto"]["location_id"]==room and state["time"].endswith("06:40")
    graph=game[1].get("/api/map/location").get_json()["district_graph"]
    assert ("desk" in graph["routes"])==(route=="deal")
    state=walk_to(game,state,state["ghetto"]["destination"])
    assert any(a["key"]=="defer" for a in state["ghetto"]["actions"])
    state=take(game,state,"follow")
    assert state["ghetto"]["morning_choice"]=="follow"
    assert reload(game)["ghetto"]==state["ghetto"]
    if route=="neighbors":
        assert "desk" in game[1].get("/api/map/location").get_json()["district_graph"]["routes"]
    api, client, model, _ = game
    def notices():
        return [n for n in client.get("/api/world").get_json()["district_news"] if n.get("id") == "ghetto:shelter:opening"]
    assert not notices()  # Finishing an internal branch isn't publication yet.
    take(game, state, "handoff")
    row, = notices()
    assert row["text"].endswith(f"Мест по итогам ночного решения: {places}.")
    assert not any(name in row["text"] for name in ("Хару", "Рин", "Кэн", "отец", "Аки"))
    assert row["text"] in api.engine._build_system_prompt("Читаю районную доску")
    reload(game)
    assert notices() == [row]
    assert client.post("/api/map/move", json={"district": "Восточная гавань"}).get_json()["success"]
    assert not notices()
    assert row["text"] not in api.engine._build_system_prompt("Смотрю на доску в гавани")
    model.generate.assert_not_called()


def test_deadline_wins_during_movement_and_gates_legacy(game):
    state=begin(game)
    stale=state["ghetto"]["actions"][0]["label"]
    state=take(game,state,"move","hall")
    bad=game[1].post("/api/action",json={"action":stale}).get_json()
    assert "error" in bad and bad["game_state"]["time"]==state["time"]
    assert game[1].post("/api/map/move",json={"planet":"Марс"}).status_code==409
    assert game[1].get("/api/shop").status_code==403
    assert game[1].get("/api/crafting/recipes").get_json()["recipes"]==[]
    game[0].engine._advance_time(71)
    state=game[0].engine.get_full_state()
    assert state["time"].endswith("21:59")
    state=take(game,state,"move","yard")
    assert state["time"].endswith("22:02") and state["ghetto"]["shelter_places"]==3
    assert all(a["minutes"] > 0 if a["key"]!="handoff" else a["minutes"]==0 for a in state["ghetto"]["actions"])
    assert sum(i.get("id")=="ghetto_timeout" for i in game[1].get("/api/inventory").get_json())==1
    game[2].generate.assert_not_called()


def test_give_up_personal_pass_closes_actual_bureau_and_retains_save(game):
    state=take(game,begin(game),"rin")
    state=take(game,state,"deal")
    state=take(game,state,"morning")
    state=walk_to(game,state,"desk")
    state=take(game,state,"defer")
    assert state["ghetto"]["location_id"]=="stop"
    assert state["ghetto"]["morning_choice"]=="defer"
    assert not any(x.get("id")=="ghetto_deal" for x in game[1].get("/api/inventory").get_json())
    assert "desk" not in game[1].get("/api/map/location").get_json()["district_graph"]["routes"]
    assert reload(game)["ghetto"]==state["ghetto"]


def test_new_origin_by_normal_start_ticks_world_then_hands_to_gm(game):
    api, client, model, _=game
    origin="ORIGIN_EARTH_GHETTO_CHILD"
    assert any(o["id"]==origin and o["start_hook"]=="ghetto/child"
               for o in client.get("/api/creation-data").get_json()["origins"])
    client.post("/api/character/create",json={"origin":origin,"age":12,"specialization":""})
    state=client.post("/api/game/start",json={"name":"Аки"}).get_json()["game_state"]
    before=api.engine.state.world_sim.turn_count
    state=take(game,state,"wait")
    assert api.engine.state.world_sim.turn_count==before+1
    state=take(game,state,"morning")
    state=take(game,state,"defer")
    state=take(game,state,"handoff")
    assert state["ghetto"] is None and state["ghetto_history"]
    assert reload(game)["ghetto_history"]==state["ghetto_history"]
    model.generate.assert_not_called()
    follow=client.post("/api/action",json={"action":"Осматриваюсь у окна."}).get_json()
    assert follow["narrative"] and follow["game_state"]["ghetto"] is None
    assert model.generate.called
    prompt=model.generate.call_args.kwargs["system_prompt"]
    assert "УЖЕ СЛУЧИЛОСЬ В ИСТОРИИ ГЕРОЯ" in prompt
    assert "место у тёплой стены до девяти" in prompt


def test_walk_away_keeps_clock_and_autonomous_outcome_on_neighborhood_sim(game):
    state=take(game,begin(game),"handoff")
    assert state["ghetto"] is None
    assert game[0].engine.state.ghetto["outcome"] is None
    state=play(game,"Подождать сутки")
    assert state["ghetto"] is None and "по предписанию бюро" in " ".join(state["ghetto_history"])
    assert game[0].engine.state.ghetto["stage"]=="handoff"
    assert reload(game)["ghetto_history"]==state["ghetto_history"]
    assert not any(i.get("id")=="ghetto_timeout" for i in game[1].get("/api/inventory").get_json())
    api, client, _, _ = game
    def notice():
        return next((r for r in client.get("/api/world").get_json()["district_news"]
                     if r.get("id") == "ghetto:shelter:opening"), None)
    assert "не текущая доступность" in notice()["text"]
    row = notice()
    close = api.engine.state.ghetto["settled_minute"] + 5 * 1440
    api.engine._advance_time(close - api.engine._campaign_minute() - 1)
    assert notice() == row
    api.engine._advance_time(1)
    assert notice() is None
    assert row["text"] not in api.engine._build_system_prompt("Можно ли там ночевать сегодня?")
    reload(game)
    assert notice() is None


def test_documents_do_not_become_money_after_handoff_in_either_trade_path(game, monkeypatch):
    from src.systems import economic_scale as scale, economy_audit
    api, client, model, paths = game
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    api.engine = type(api.engine)(**{**paths, "economy_profile": True})
    state = take(game, begin(game), "wait")
    state = take(game, state, "handoff")
    assert client.get("/api/world").get_json()["price_scale"]["preset"]["id"] == scale.LIVING_PROFILE
    before = client.get("/api/inventory").get_json()
    assert len(before) == 2
    for i, item in enumerate(before):
        res = client.post("/api/shop/sell", json={"index": i})
        assert res.status_code == 400 and "документы" in res.get_json()["error"]
        rejected = api.engine._handle_mechanical_action({"type": "sell", "target": item["name"][:8]})
        assert "документы" in rejected["error"]
    assert client.get("/api/inventory").get_json() == before
    assert reload(game)["character"]["credits"] == 0
    assert not api.engine.state.citylife.get("career")
    assert economy_audit.inspect(api.engine.state)["balanced"]
    model.generate.assert_not_called()


def test_child_keeps_contacts_and_witness_role_but_not_the_adult_work_buttons(game):
    from src.systems import citylife
    from tests.test_solar_exchange import local

    api, client, _, _ = game
    take(game, begin(game), "handoff")
    e = api.engine
    e._advance_time(12 * 60)
    local(e, "ind")
    view = client.get("/api/state").get_json()["citylife"]
    talk = next(a for a in view["actions"] if a["op"] == "talk")
    play(game, talk["label"], False)
    view = client.get("/api/state").get_json()["citylife"]
    assert not any(a["op"] in ("take", "team", "finish") for a in view["actions"])
    assert not any(a["op"] in ("hire", "shift") for a in view["life"]["actions"])
    assert any("оформляет взрослый" in s for s in view["life"]["advice"])
    # Obtain the otherwise valid ticket in an adult-role control from the
    # same pre-action state, then confirm both real endpoints refuse the stale offer.
    e.state.character["age"] = 18
    adult = client.get("/api/state").get_json()["citylife"]
    ticket = next(a["label"] for a in adult["actions"] if a["op"] == "take")
    assert ticket.startswith(citylife.PREFIX)
    e.state.character["age"] = 12
    minute = e._campaign_minute()
    for path in ("/api/action", "/api/action/stream"):
        assert "error" in client.post(path, json={"action": ticket}).get_json()
        assert e._campaign_minute() == minute and not e.state.citylife.get("task")
    assert e.state.character["credits"] == 0
