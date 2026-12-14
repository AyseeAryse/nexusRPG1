"""No model needed. Go to work, meet a household and observe it through time."""

import json
from copy import deepcopy
import pytest

from src.systems import households
from tests.test_citylife import enter, choose, select, street
from tests.test_corridor import game, begin, play, reload
from tests.test_neighborhood import move
from tests.test_season import start


def invited(game, season=False):
    if season:
        start(game)
    else:
        begin(game, "home")
    enter(game, 0)
    choose(game, "talk")
    assert not street(game)["community"]["homes"]
    choose(game, "take")
    enter(game, 1)
    choose(game, "finish")
    assert len(street(game)["community"]["homes"]) == 1


def refused(game, cmd):
    response = game[1].post("/api/action", json={"action": cmd})
    assert response.get_json().get("error")


def advance(game, days):
    game[0].engine._advance_time(days * 1440)


def world(game):
    return game[0].engine.state.citylife


def test_public_board_and_one_petition_across_districts(game):
    invited(game)
    offers = [a for a in street(game)["actions"] if a["op"] == "support"]
    assert len(offers) == 3
    play(game, offers[0]["label"])
    before = deepcopy(world(game))
    refused(game, offers[1]["label"])
    assert world(game) == before
    assert reload(game)["citylife"]["community"]["support"]
    advance(game, 5)
    community = street(game)["community"]
    assert community["bulletin"] and not community["support"]
    assert sum(world(game)["districts"]["ind"]["influence"]) == 1
    refused(game, offers[0]["label"])
    assert select(game, "support")


@pytest.mark.parametrize("choice,ending", [("help", "helped"), ("fund", "funded")])
def test_visit_consequences_followup_and_save(game, choice, ending):
    invited(game, season=True)
    api, client, model, _ = game
    visit = choose(game, "visit")
    assert len(visit["people"]) == 2 and visit["community"]["visit"]
    assert reload(game)["citylife"] == visit
    intro = select(game, "introduce")["label"]
    choose(game, "introduce")
    refused(game, intro)
    assert (
        len(
            [
                p
                for p in api.engine.state.npc_registry.npcs.values()
                if p.get("resident")
            ]
        )
        == 2
    )
    cash = api.engine.state.character["credits"]
    costs = api.engine.state.corridor["season"]["cost"]
    options = [select(game, a)["label"] for a in ("help", "fund")]
    choose(game, choice)
    for label in options:
        refused(game, label)
    delta = 120 if choice == "fund" else 0
    assert api.engine.state.character["credits"] == cash - delta
    assert api.engine.state.corridor["season"]["cost"] == costs + delta
    n = world(game)["guest"]["n"]
    choose(game, "leave")
    assert not street(game)["community"]["visit"]
    advance(game, 15)
    home = world(game)["districts"]["ind"]["homes"][n]
    assert home["previous"][1] == ending
    if choice == "fund":
        assert home["discount"] == 3
    else:
        assert 2 in home["ranks"]
    assert "есть новости" in str(street(game)["community"]["homes"])
    advance(game, 15)
    view = choose(game, "visit")
    assert not home["unread"]
    assert not home.get("discount")
    zone = next(z for z in api.engine.streets.values() if z["key"] == "ind")
    assert zone["stories"][home["last_help"][0]][ending] in str(
        view["community"]["visit"]
    )
    assert reload(game)["citylife"] == view
    model.generate.assert_not_called()


def test_privacy_no_outside_updates_and_closed_door(game):
    invited(game)
    api, client, model, _ = game
    cmd = select(game, "visit")
    move(game, district="Восточная гавань")
    refused(game, cmd["label"])
    move(game, district="Индустриальный коридор")
    visit = choose(game, "visit")
    address = api.engine.state.current_location["place"]
    assert client.post("/api/map/move", json={"place": address}).status_code == 409
    api.engine.state.character["credits"] = 0
    assert not any(a["op"] == "fund" for a in street(game)["actions"])
    text = visit["community"]["visit"][4]
    play(game, "Оглядываюсь", False)
    assert text in model.generate.call_args.kwargs["system_prompt"]
    api.engine._advance_time(240)
    assert not api.engine.state.current_location["place"]
    assert "guest" not in world(game)
    assert not street(game)["community"]["visit"]
    play(game, "Слушаю шум улицы", False)
    assert text not in model.generate.call_args.kwargs["system_prompt"]
    assert "districts" not in street(game)
    assert "earnings" not in json.dumps(client.get("/api/state").get_json()["citylife"])


def test_unattended_life_jump_and_late_order(game):
    begin(game, "home")
    advance(game, 4)
    enter(game, 0)
    choose(game, "talk")
    choose(game, "take")
    reload(game)
    advance(game, 86)
    jumped = deepcopy(world(game))
    assert jumped["blocks"] == 18 and not jumped["task"]
    assert len(jumped["districts"]) == 40
    homes = [h for area in jumped["districts"].values() for h in area["homes"]]
    assert len(homes) == 320 and all(h["done"] + h["missed"] == 6 for h in homes)
    assert any(h["missed"] for h in homes) and any(h["done"] for h in homes)
    assert all(len(a["bulletin"]) == 4 for a in jumped["districts"].values())
    game[0].engine.load_game("week")
    for _ in range(86):
        advance(game, 1)
    assert world(game) == jumped


def test_existing_save_migrates_without_charging_for_past(game):
    begin(game, "tech")
    advance(game, 100)
    cash = game[0].engine.state.character["credits"]
    for key in ("districts", "epoch", "blocks"):
        del world(game)[key]
    restored = reload(game)
    assert restored["character"]["credits"] == cash and world(game)["blocks"] == 0
    assert street(game)["community"]["next"] == 5
    advance(game, 5)
    assert world(game)["blocks"] == 1
    assert reload(game)["citylife"] == street(game)


def test_ten_years_bounded_history_and_deterministic_distribution(game):
    begin(game, "city")
    advance(game, 3600)
    districts = list(world(game)["districts"].values())
    assert world(game)["blocks"] == 720
    assert all(sum(a["influence"]) == 720 for a in districts)
    assert all(h["done"] + h["missed"] == 240 for a in districts for h in a["homes"])
    assert len(json.dumps(world(game))) < 250000
    assert reload(game)["citylife"] == street(game)


def test_skip_to_board_settles_real_expenses_and_does_not_repeat(game):
    start(game)
    action = select(game, "skip")
    assert action["minutes"] == 5 * 1440
    after = play(game, action["label"])
    assert after["corridor"]["day"] == 6
    assert after["character"]["credits"] < 450 and world(game)["blocks"] == 1
    refused(game, action["label"])
    assert world(game)["blocks"] == 1
    assert reload(game)["citylife"] == after["citylife"]


def test_orders_and_supported_proposal_change_next_settlement(game):
    begin(game, "tech")
    zone = next(z for z in game[0].engine.streets.values() if z["key"] == "ind")
    original = world(game)["districts"]["ind"]
    for firm in original["firms"]:
        firm["queue"] = 7
    original["backed"] = 1
    without = deepcopy(original)
    assisted = deepcopy(original)
    late = deepcopy(original)
    assisted["firms"][0]["jobs"] = 1
    late["firms"][0]["lost"] = 1
    for area in (without, assisted, late):
        households.settle(area, zone, 1)
        assert area["measure"] == 1
    assert assisted["firms"][0]["wage"] > without["firms"][0]["wage"]
    assert (
        assisted["firms"][0]["queue"]
        <= without["firms"][0]["queue"]
        < late["firms"][0]["queue"]
    )
    assert assisted["homes"][0]["earnings"] > without["homes"][0]["earnings"]


def test_all_stories_have_four_endings_in_their_region(game):
    begin(game, "tech")
    engine = game[0].engine
    seen = set()
    for zone in engine.streets.values():
        assert len(zone["stories"]) == 8
        for story in zone["stories"]:
            assert story["region"] in ("Все", zone["planet"])
            assert story["skill"] in engine.get_creation_data()["skills"]
            assert (
                len({story[k] for k in ("funded", "helped", "solved", "delayed")}) == 4
            )
            seen.add(story["title"])
    assert len(seen) == 16
