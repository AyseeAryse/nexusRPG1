"""Second act decisions stay grounded in the same district, clock and save."""

import pytest

from src.systems import mvp, mvp_case as case
from tests.test_corridor import game, play, reload
from tests.test_desktop_playtest import visit
from tests.test_mvp import action, begin, response


def repair(game):
    v = begin(game, "tech")
    assert v["mvp"]["reserve_repaired"] is False
    v = play(game, action(v, mvp.READ))
    v = play(game, action(v, mvp.WAIT))
    v = play(game, action(v, mvp.ROLES["tech"]["verb"]))
    assert v["mvp"]["reserve_repaired"] is True
    return v


def step(game, verb, stream=True):
    return play(game, action(game[0].engine.get_full_state(), verb), stream=stream)


def labels(v):
    return [a["title"] for a in v["mvp"]["actions"]]


def test_case_rejects_wrong_place_role_and_missing_evidence(game):
    repair(game)
    v = step(game, case.OPEN)
    assert v["mvp"]["followup"]["destinations"] == ["Общая прачечная", "Окно 3"]
    before = game[0].engine._campaign_minute()
    assert "error" in response(game, case.FORMAL)
    assert "error" in response(game, case.HOUSE)
    assert game[0].engine._campaign_minute() == before
    visit(game, "desk")
    v = step(game, case.OFFICE)
    assert case.FORMAL not in labels(v)
    begin(game, "home")
    assert "error" in response(game, mvp.PREFIX + case.OPEN + " · №1")
    assert "followup" not in game[0].engine.get_full_state()["mvp"]


@pytest.mark.parametrize(
    "choose,place,reply,trust_key,outcome",
    [(case.INFORMAL, "hall", case.REPLY_HOUSE, "house", "local"),
     (case.FORMAL, "desk", case.REPLY_OFFICE, "office", "formal")],
)
def test_paths_have_distinct_next_interaction_after_reload(game, choose, place, reply, trust_key, outcome):
    repair(game)
    step(game, case.OPEN)
    visit(game, "hall")
    step(game, case.HOUSE)
    if place == "desk":
        visit(game, "desk")
        step(game, case.OFFICE)
    before = game[0].engine.get_full_state()["character"]["credits"]
    v = step(game, choose, stream=False)
    assert v["character"]["credits"] == before
    assert v["mvp"]["followup"]["outcome"] == outcome
    assert reply not in labels(v)
    assert game[0].engine.state.corridor["mvp"]["arrival_day"] == 6
    v = reload(game)
    assert v["mvp"]["followup"]["outcome"] == outcome
    v = step(game, mvp.WAIT)
    other = case.REPLY_OFFICE if reply == case.REPLY_HOUSE else case.REPLY_HOUSE
    assert reply in labels(v) and other not in labels(v)
    before_trust = game[0].engine.state.corridor["trust"][trust_key]
    ending = step(game, reply)
    assert ending["mvp"]["followup"]["read_reply"]
    assert reply not in labels(ending)
    assert game[0].engine.state.corridor["trust"][trust_key] == min(5, before_trust + 1)
    assert reload(game)["mvp"]["followup"] == ending["mvp"]["followup"]
    assert "error" in response(game, reply)
    assert game[0].engine.state.corridor["trust"][trust_key] == min(5, before_trust + 1)
    assert game[0].engine.state.corridor["mvp"]["repairs"] == 2
    game[2].generate.assert_not_called()


@pytest.mark.parametrize("decline,outcome", [(False, "expired"), (True, "leave")])
def test_passing_keeps_unclaimed_case_optional_and_preserves_arrival(game, decline, outcome):
    v = repair(game)
    if decline:
        v = step(game, case.DROP)
    while v["mvp"]["day"] < 6:
        v = step(game, mvp.WAIT)
    assert v["mvp"]["followup"]["outcome"] == outcome
    assert not set(case.VERBS) & set(labels(v))
    assert v["mvp"]["shipment_arrived"]
    assert game[0].engine.state.corridor["mvp"]["arrival_day"] == 6
    assert all(k not in v["mvp"]["followup"]["destinations"] for k in ("Окно 3", "Общая прачечная"))
    assert reload(game)["mvp"]["followup"]["outcome"] == outcome


def test_05_save_before_arrival_offers_act_without_repaying_repair(game):
    v = repair(game)
    credits = v["character"]["credits"]
    game[0].engine.state.corridor["mvp"].pop("followup")
    v = reload(game)
    assert case.OPEN in labels(v)
    assert v["character"]["credits"] == credits
    assert "followup" not in game[0].engine.state.corridor["mvp"]
    opened = step(game, case.OPEN)
    assert case.OPEN not in labels(opened)
    assert opened["character"]["credits"] == credits


def select_path(game, formal=False):
    repair(game)
    step(game, case.OPEN)
    visit(game, "hall")
    step(game, case.HOUSE)
    if formal:
        visit(game, "desk")
        step(game, case.OFFICE)
    return step(game, case.FORMAL if formal else case.INFORMAL)


def to_day(game, day):
    v = game[0].engine.get_full_state()
    while v["mvp"]["day"] < day:
        v = step(game, mvp.WAIT)
    return v


@pytest.mark.parametrize("carry", [True, False])
def test_neighborhood_issue_uses_real_stock_only_on_collection(game, carry):
    select_path(game)
    v = to_day(game, 6)
    before = game[0].engine.state.corridor["mvp"]
    assert before["filters"] == 6
    assert v["mvp"]["followup"]["issuance"]["status"] == "at_depot"
    assert case.HANDOVER not in labels(v)
    assert "error" in response(game, case.HANDOVER)
    v = visit(game, "depot")
    v = reload(game)
    if carry:
        assert case.HANDOVER in labels(v)
        v = step(game, case.HANDOVER)
        assert v["mvp"]["followup"]["issuance"]["status"] == "by_player"
        assert "error" in response(game, case.HANDOVER)
        assert game[0].engine.state.corridor["mvp"]["filters"] == 5
    v = to_day(game, 7)
    expected = "by_player" if carry else "by_neighbors"
    assert v["mvp"]["followup"]["issuance"]["status"] == expected
    assert case.HANDOVER not in labels(v)
    assert reload(game)["mvp"]["followup"]["issuance"]["status"] == expected
    assert game[0].engine.state.corridor["mvp"]["filters"] == 5
    assert sum("Восьмой дом ·" in entry for entry in v["corridor"]["journal"]) == 2


def test_bureau_reserves_one_on_arrival_without_collecting_optional_reply(game):
    v = select_path(game, formal=True)
    assert "issuance" not in v["mvp"]["followup"]
    to_day(game, 5)
    reload(game)
    v = to_day(game, 6)
    assert v["mvp"]["followup"]["issuance"]["status"] == "at_office"
    assert not v["mvp"]["followup"]["read_reply"]
    assert game[0].engine.state.corridor["mvp"]["filters"] == 5
    assert "error" in response(game, case.HANDOVER)
    reload(game)
    v = to_day(game, 7)
    assert v["mvp"]["followup"]["issuance"]["status"] == "by_office"
    assert v["mvp"]["shipment_arrived"]
    assert game[0].engine.state.corridor["mvp"]["filters"] == 5
    assert reload(game)["mvp"]["followup"]["issuance"]["status"] == "by_office"
    assert game[0].engine.state.corridor["mvp"]["filters"] == 5


def test_06_committed_save_can_catch_up_with_single_allocation(game):
    select_path(game, formal=True)
    run = game[0].engine.state.corridor
    shipment = run["mvp"]
    shipment["arrived"] = True
    shipment["filters"] = 6
    minute = shipment["start"] + 6 * mvp.DAY
    assert case.advance(run, shipment, minute)
    assert shipment["followup"]["issuance"] == "by_office"
    assert shipment["filters"] == 5
    assert not case.advance(run, shipment, minute)
    assert shipment["filters"] == 5
