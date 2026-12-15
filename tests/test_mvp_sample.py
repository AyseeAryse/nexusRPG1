"""Connected missions preserve source provenance and progress off-screen."""
from copy import deepcopy

import pytest

from src.systems import mvp, mvp_sample as sample, mvp_story as story
from tests.test_corridor import game, reload
from tests.test_desktop_playtest import visit
from tests.test_mvp import begin, response
from tests.test_mvp_story import current, day, names, step


@pytest.mark.parametrize("choice,source,start,pick,outcome,lesson,final_room", [
    (story.PRIVATE, "private", 7, sample.KEEP, "school", "reference", "school"),
    (story.SHARE, "share", 7, sample.SEND, "port", "mockup", "gate"),
    (story.PASS, "fallback", 10, None, "hold", "reference", "school"),
])
def test_story_choice_changes_next_mission_and_world_event(game, choice, source, start, pick, outcome, lesson, final_room):
    begin(game, "tech")
    step(game, mvp.READ)
    day(game, 4)
    visit(game, "school")
    step(game, story.OPEN)
    if choice != story.PASS:
        visit(game, "hall")
        step(game, story.ROOTS["tokyo"][2])
        visit(game, "school")
    step(game, choice)
    assert "dispatch" not in current(game)["mvp"]["school"]
    day(game, start)
    v = reload(game)
    loc, check, *_ = sample.SOURCE[source]
    run = game[0].engine.state.corridor
    assert run["mvp"]["school_case"]["dispatch"]["source"] == source
    assert v["mvp"]["school"]["dispatch"]["custody"] == "workshop"
    assert "error" in response(game, sample.SEND)
    if pick:
        visit(game, loc)
        step(game, check)
        place = "school" if pick == sample.KEEP else "gate"
        visit(game, place)
        v = step(game, pick)
        info = v["mvp"]["school"]["dispatch"]
        assert info["outcome"] == outcome
        assert info["custody"] == ("dispatch" if outcome == "port" else "school")
        assert info["lesson"] == "pending"
        assert "error" in response(game, pick)
        reload(game)
        day(game, start + 1)
    else:
        day(game, start + 3)
    info = reload(game)["mvp"]["school"]["dispatch"]
    assert info["outcome"] == outcome
    assert info["lesson"] == lesson
    assert info["custody"] == ("carrier" if outcome == "port" else "school")
    visit(game, final_room)
    step(game, sample.SEE_DOCK if outcome == "port" else sample.SEE_CLASS)
    done = reload(game)["mvp"]["school"]["dispatch"]
    assert done["seen"]
    assert not done["destinations"]
    if outcome == "port":
        assert "можно забрать" not in done["note"]
        assert "Ты проверил акт передачи" in done["note"]
    assert not names(current(game)).intersection(sample.VERBS)
    assert game[0].engine.state.corridor["mvp"]["arrival_day"] == 6
    game[2].generate.assert_not_called()


def test_older_story_save_can_jump_past_both_deadlines_once():
    p = {"opened": True, "choice": "private", "ready": 6, "seen": True}
    run = {"day": 21, "journal": []}
    assert sample.advance(run, p, 21)
    assert p["dispatch"]["outcome"] == "hold"
    assert p["dispatch"]["lesson"] == "reference"
    before = deepcopy((p, run))
    assert not sample.advance(run, p, 22)
    assert (p, run) == before
