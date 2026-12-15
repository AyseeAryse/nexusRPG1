"""A single authoritative firm, an open district and the real stream API."""

from copy import deepcopy
import pytest

from src.systems import citylife, district_incidents, households
from tests.test_corridor import game, begin, play, reload
from tests.test_citylife import choose, enter, street


def option(view, kind):
    return next(x for x in view["incident"]["actions"] if x["kind"] == kind)


def open_backlog(game):
    begin(game, "home")
    server = game[0]
    e = server.engine
    zone = e.streets[tuple(e.state.current_location[k] for k in citylife.GEO)]
    area = households.district(e.state, zone)
    # A reproducible fixture sets initial demand pressure. Both subsequent
    # settlements use the unmodified shipping rules and one actual firm.
    for i, f in enumerate(area["firms"]):
        f["queue"] = 13 if i == 0 else 0
    selected = None
    for seed in range(1000):
        trial = deepcopy(area)
        trial["seed"] = seed
        households.settle(trial, zone, 1)
        if trial["firms"][0]["queue"] < 6:
            continue
        ignored, worked, civic = (deepcopy(trial) for _ in range(3))
        worked["firms"][0]["jobs"] += 1
        civic["backed"] = 1
        for model in (ignored, worked, civic):
            households.settle(model, zone, 2)
        q = ignored["firms"][0]["queue"]
        if q - worked["firms"][0]["queue"] == 2 and 7 <= q <= 9 and civic["measure"] == 1 and ignored["measure"] != 1:
            selected = seed
            break
    assert selected is not None
    area["seed"] = selected
    e._advance_time(5 * households.DAY)
    incident = street(game)["incident"]["current"]
    assert incident and incident["id"].startswith("ind:1:0:")
    return zone


def qualified(game, zone, rank=3):
    hero = game[0].engine.state.character
    hero.update(origin="ORIGIN_EARTH_JOURNALIST",formative_years="",specialization="")
    hero["skills"][zone["sites"][0]["skill"]] = rank
    enter(game, 0)
    choose(game, "talk")
    return street(game)


def with_contact(game):
    choose(game, "take")
    enter(game, 1)
    choose(game, "finish")
    enter(game, 0)
    return street(game)


def press_wait(game):
    view = street(game)
    label = next(a["label"] for a in view["actions"] if a["op"] == "skip")
    return play(game,label)["citylife"]


def test_same_event_three_profiles_and_local_information(game):
    zone = open_backlog(game)
    local = street(game)["incident"]
    assert [a["kind"] for a in local["actions"]] == ["read"] and not local["witness"]
    # Typed plain wording and button are resolved against the same current set.
    assert district_incidents.matching(local, "Посмотреть очередь!") == district_incidents.matching(
        local,local["actions"][0]["label"]
    )
    skilled = qualified(game,zone)["incident"]
    assert skilled["current"]["id"] == local["current"]["id"] and skilled["witness"]
    assert {a["kind"] for a in skilled["actions"]} == {"read","work"}
    familiar = with_contact(game)["incident"]
    game[0].engine.state.character["skills"][zone["sites"][0]["skill"]] = 0
    familiar = street(game)["incident"]
    assert familiar["current"]["id"] == local["current"]["id"]
    assert {a["kind"] for a in familiar["actions"]} == {"read","support"}


def compare_fixture(game, zone):
    # Choose one test seed where +4 council votes matters, using the ACTUAL
    # coupled supply/household clock with the prepared relationships and reserve.
    # This is not a guarantee or a special-case seed for production gameplay.
    api = game[0]
    e = api.engine
    area = households.district(e.state, zone)
    site_id = area["pressure_incident"]["site"]
    area["firms"][site_id]["jobs"] = 0
    # Make competing civic pressures explicit instead of relying on the
    # random UUID's household incomes to keep the opening vote contestable.
    for home in area["homes"]:
        home.update(cash=130, ties=2)
    q0 = area["firms"][site_id]["queue"]
    remaining = street(game)["incident"]["current"]["remaining"]
    for seed in range(1000):
        base = e.capture_turn()
        predicted = {}
        for variant in ("ignore","work","support"):
            sample = households.district(e.state, zone)
            sample["seed"] = seed
            if variant=="work":
                sample["firms"][site_id]["jobs"] += 1
            if variant=="support":
                sample["backed"] = 1
            e._advance_time(remaining)
            predicted[variant] = deepcopy(households.district(e.state, zone)["pressure_receipts"][-1])
            e.restore_turn(deepcopy(base))
        n, w, c = (predicted[k] for k in ("ignore","work","support"))
        if n[4] - w[4] == 2 and n[6] > w[6] and not n[7] and c[7]:
            households.district(e.state, zone)["seed"] = seed
            return q0
    raise AssertionError("Fixture must offer a measurable vote and own-work contrast")


def test_one_slot_three_results_and_persisted_local_news(game):
    zone = open_backlog(game)
    qualified(game,zone)
    with_contact(game)
    initial = play(game,"прочитать районную доску")["citylife"]["incident"]
    assert {x["kind"] for x in initial["actions"]} == {"work","support"}
    api, client, model, _ = game
    q0 = compare_fixture(game,zone)
    assert api.engine.save_game("cycle-compare").get("success")
    results, wages = {}, {}
    for branch in ("ignore","work","support"):
        assert not api.engine.load_game("cycle-compare").get("error")
        view = street(game)
        if branch != "ignore":
            alt = option(view,branch)
            wording = "помочь разобрать очередь" if branch=="work" else alt["label"]
            r = client.post("/api/action/stream",json={"action":wording}).get_json()
            assert r["game_state"]["citylife"]["incident"]["current"]["submitted"]
            stale = client.post("/api/action",json={"action":alt["label"]}).get_json()
            assert stale.get("error")
        press_wait(game)
        news = client.get("/api/world").get_json()["district_news"]
        assert len(news) == 1 and "подтверждено" not in news[0]["text"].lower()
        assert news[0]["before"] == q0 and news[0]["source"] == "Районная доска"
        assert not any(name in news[0]["text"] for name in ("Аки", "Ты помог", "Ты не вмешался"))
        results[branch] = news[0]
        journal = street(game)["life"]["diary"]
        assert any(news[0]["text"] in row for row in journal)
        assert reload(game)["citylife"]["incident"]["receipts"] == news
        assert client.get("/api/world").get_json()["district_news"] == news
        choose(game, "talk")
        choose(game, "take")
        wages[branch] = api.engine.state.citylife["task"]["pay"]
        assert wages[branch] == 45 + 9 + news[0]["bonus"]
    assert wages["work"] < wages["ignore"]
    assert results["work"]["after"] == results["ignore"]["after"] - 2
    assert results["work"]["bonus"] < results["ignore"]["bonus"]
    assert results["support"]["extra"] and not results["ignore"]["extra"]
    assert results["support"]["id"] == results["work"]["id"] == results["ignore"]["id"]
    assert client.post("/api/map/move",json={"district":"Восточная гавань"}).status_code==200
    assert not any(item["id"] == results["support"]["id"]
                   for item in client.get("/api/world").get_json()["district_news"])
    assert ("Подтверждённая сводка района · " + results["support"]["text"]) not in api.engine._build_system_prompt("Смотрю на доску")
    model.generate.assert_not_called()


def test_calendared_resolution_matches_long_and_split_waits(game):
    zone = open_backlog(game)
    api = game[0]
    assert api.engine.save_game("clock-compare").get("success")
    api.engine._advance_time(10 * households.DAY)
    once = deepcopy(households.district(api.engine.state,zone))
    api.engine.load_game("clock-compare")
    for i in range(10):
        api.engine._advance_time(households.DAY)
    assert households.district(api.engine.state,zone) == once


def test_trip_and_wait_close_the_same_district_ledger(game):
    zone = open_backlog(game)
    api, client, _, _ = game
    e = api.engine
    remaining = street(game)["incident"]["current"]["remaining"]
    e._advance_time(remaining - 60)
    e.save_game("trip-counterfactual")
    r = client.post("/api/map/move", json={"planet":"Луна"})
    assert r.status_code == 200 and r.get_json()["travel_hours"] > 1
    hours = r.get_json()["travel_hours"]
    by_travel = deepcopy(households.district(e.state,zone))
    assert by_travel["pressure_receipts"]
    e.load_game("trip-counterfactual")
    e._advance_time(hours * 60)
    assert households.district(e.state,zone) == by_travel
