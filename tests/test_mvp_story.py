"""Authored origin routes, consent limits and public entry-point regression."""
import pytest

from src.systems import mvp, mvp_story as story
from tests.test_corridor import game, play, reload
from tests.test_desktop_playtest import visit
from tests.test_mvp import action, begin, response


def current(game):
    return game[0].engine.get_full_state()


def step(game, title):
    return play(game, action(current(game), title))


def day(game, target):
    while current(game)["mvp"]["day"] < target:
        step(game, mvp.WAIT)


def names(v):
    return {a["title"] for a in v["mvp"]["actions"]}


@pytest.mark.parametrize("origin,key,room", [
    ("ORIGIN_EARTH_SLUMS", "tokyo", "hall"),
    ("ORIGIN_LUNA_TEST", "luna", "school"),
    ("ORIGIN_MOON_TEST", "luna", "school"),
    ("ORIGIN_MARS_TEST", "mars", "gate"),
])
def test_origin_is_an_extra_source_not_permission(origin, key, room):
    m = {"start": 0, "read": True, "school_case": {"opened": True}}
    profile = {"origin": origin}
    assert story.root_for(profile) == key
    assert story.actions("city", profile, m, 3 * mvp.DAY, room) == [
        (story.ROOTS[key][2], 10),
        *([(story.PASS, 5)] if room == "school" else []),
    ]
    assert story.ROLE["city"][2] in {a[0] for a in story.actions("city", profile, m, 3 * mvp.DAY, "desk")}
    assert not story.actions("city", {"origin": ""}, m, 3 * mvp.DAY, "hall")


@pytest.mark.parametrize("shared,finish,ready,room", [
    (False, "private", 6, "school"),
    (True, "share", 5, "waiting"),
])
def test_school_branches_are_playable_and_survive_reload(game, shared, finish, ready, room):
    begin(game, "home")
    step(game, mvp.READ)
    day(game, 4)
    assert "school" in current(game)["mvp"]
    assert "error" in response(game, story.OPEN)
    visit(game, "school")
    step(game, story.OPEN)
    assert "error" in response(game, story.SHARE)
    visit(game, "hall")
    step(game, story.ROOTS["tokyo"][2])
    assert reload(game)["mvp"]["school"]["source"] == "Хару"
    assert "error" in response(game, story.ROLE["home"][2])
    visit(game, "school")
    step(game, story.SHARE if shared else story.PRIVATE)
    follow = story.FOLLOW[finish][1]
    assert story.PRIVATE not in names(current(game))
    assert follow not in names(current(game))
    day(game, ready)
    visit(game, room)
    step(game, follow)
    assert reload(game)["mvp"]["school"]["seen"]
    assert "error" in response(game, follow)
    assert game[0].engine.state.corridor["mvp"]["arrival_day"] == 6
    game[2].generate.assert_not_called()


def test_unfinished_story_is_closed_by_school_not_the_player(game):
    begin(game, "tech")
    step(game, mvp.READ)
    day(game, 4)
    visit(game, "school")
    step(game, story.OPEN)
    day(game, 9)
    v = reload(game)
    assert v["mvp"]["school"]["choice"] == "missed"
    assert not names(v).intersection(story.VERBS)
    assert v["mvp"]["shipment_arrived"]
