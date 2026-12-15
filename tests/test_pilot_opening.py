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
