from copy import deepcopy

from src.world import calendar_sim as sim
from tests.test_corridor import game


SITE = {"planet": "Луна", "city": "Южнополярная колония", "district": "Старая дуга"}
EARTH = {"planet": "Земля", "city": "Нью-Токио", "district": "Индустриальный коридор"}


def test_one_wait_matches_many_trips_and_reloading_never_replays_shift():
    start = 20 * sim.DAY + sim.SHIFT_MINUTE - 1
    late = start + 90 * sim.DAY
    direct = sim.new("same-campaign", start)
    stepped = deepcopy(direct)
    sim.advance(direct, late)
    for i in range(start, late + 1, 60):
        sim.advance(stepped, i)
    assert stepped == direct
    recovered = deepcopy(direct)
    sim.advance(recovered, late)
    assert recovered == direct
    head = next(iter(recovered["stations"].values()))
    assert len(head["published"]) == 7
    assert len({r["id"] for r in head["published"]}) == 7
    assert 0 <= head["reserve"] <= 12 and 0 <= head["pending"] <= 24


def test_remote_notice_is_not_visible_early_and_is_not_created_by_visit():
    now = 20 * sim.DAY + sim.SHIFT_MINUTE
    world = sim.new("campaign", now - 2)
    sim.advance(world, now - 1)
    assert sim.public_notice(world, SITE) is None
    sim.advance(world, now)
    assert sim.public_notice(world, EARTH) is None
    before = deepcopy(world)
    assert "Доска дежурств" in sim.public_notice(world, SITE)["text"]
    assert world == before


def test_real_engine_catches_up_remote_station_without_visiting(game):
    from src.core.engine import GameState
    server = game[0]
    e = server.engine
    e.state.current_location = EARTH.copy()
    e._advance_time(14 * sim.DAY)
    assert e._get_client_state()["regional_notice"] is None
    e.state = GameState.from_dict(deepcopy(e.state.to_dict()))
    e.state.phase = "playing"
    client = game[1]
    arrival = client.post("/api/map/move", json=SITE)
    assert arrival.status_code == 200, arrival.get_json()
    assert arrival.get_json()["travel_hours"] > 0
    notice = client.get("/api/state").get_json()["regional_notice"]
    assert notice and "Старой дуги" in notice["text"]
    e._advance_time(1)
    assert e._get_client_state()["regional_notice"] == notice

