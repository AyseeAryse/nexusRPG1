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
    game[2].generate.assert_not_called()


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
