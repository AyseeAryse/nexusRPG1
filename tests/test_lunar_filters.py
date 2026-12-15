"""Two regions, one game calendar, no scripted fork in the lunar workshop."""

import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from src.core.engine import GameEngine
from src.systems import citylife, corridor, households, lunar_filters, market_network
from tests.test_citylife import street, enter, choose
from tests.test_corridor import begin, game, play, reload

DAY = 1440


def conserved(w):
    assert w["stock"] == w["initial"] + w["remanufactured"] + w["received"] - w["issued"]


def reserve(e):
    return e.state.citylife[lunar_filters.KEY]


def test_earth_ship_enters_lunar_reserve_once_at_actual_cutoff(game):
    begin(game, "home")
    api, client, _, _ = game
    e = api.engine
    assert e.save_game("before-lunar-ship")["success"]
    # The unanswered existing shipment arrives on day 6, not day 5. One huge
    # advance processes both morning settlements but cannot backdate the arrival.
    e._advance_time(10 * DAY)
    w = reserve(e)
    big = deepcopy(w)
    assert [r["received"] for r in w["reports"]] == [0, 3]
    assert w["registered"] and w["received"] == 3
    conserved(w)
    assert e.load_game("before-lunar-ship")["success"]
    for _ in range(10):
        e._advance_time(DAY)
    assert reserve(e) == big
    assert not client.get("/api/world").get_json()["filter_news"]
    assert lunar_filters.SOURCE not in e._build_system_prompt("Читаю объявления")
    r = client.post("/api/map/move",json={"planet":"Луна"}).get_json()
    assert r["success"]
    received = client.get("/api/world").get_json()["filter_news"][-1]
    assert received["received"] == 3 and received["text"] in e._build_system_prompt("Что со сменой?")
    assert lunar_filters.SOURCE in received["source"]
    assert reload(game)["citylife"]["filters"]["reports"][-1] == received
    api.engine._advance_time(30 * DAY)
    assert len(reserve(api.engine)["reports"]) == 4
    # The original shipment never repeats; additional cargo may arrive under
    # the regular procurement programme.
    calloff = api.engine.state.citylife[market_network.KEY]["received"]
    assert reserve(api.engine)["received"] == 3 + calloff
    conserved(reserve(api.engine))


def fork(game):
    begin(game, "home")
    api, client, _, _ = game
    assert client.post("/api/map/move",json={"planet":"Луна","district":"Перемычка"}).get_json()["success"]
    e = api.engine
    e._advance_time(15 * DAY)
    s = e.state
    z = e.streets[tuple(s.current_location[k] for k in citylife.GEO)]
    w = reserve(e)
    # Isolate a low-stock scenario without introducing a test-only transition.
    w["issued"] += w["stock"]
    w["stock"] = 0
    area = households.district(s, z)
    site = w["workshop"]
    area["firms"][site].update(queue=11, jobs=0)
    area["backed"] = None
    for h in area["homes"]:
        h.update(cash=130, ties=2)
    for seed in range(100):
        candidate = {**area, "seed": seed}
        if households.council(candidate, 4)[0] != 1 and households.council({**candidate, "backed":1}, 4)[0] == 1:
            area["seed"]=seed
            break
    else:
        raise AssertionError("No seed with a meaningful council vote")
    households.district_incidents.seed(area, z, 3,
        (s.citylife["epoch"] + 20) * DAY + 480, site, subject="filters")
    assert street(game)["incident"]["current"]["public"].endswith("не покрыть плановые замены.")
    s.character["skills"][z["sites"][site]["skill"]] = 3
    enter(game, 2 * site)
    who = next(x["who"] for x in street(game)["actions"] if x["op"]=="talk")
    play(game, next(x["label"] for x in street(game)["actions"] if x["op"]=="talk" and x["who"]==who))
    # Return the next morning to the same duty worker in the other room.
    e._advance_time(DAY)
    enter(game, 2 * site + 1)
    play(game, next(x["label"] for x in street(game)["actions"] if x["op"]=="talk" and x["who"]==who))
    assert {x["kind"] for x in street(game)["incident"]["actions"]} == {"read","work","support"}
    return z


def test_filter_work_vote_and_ignore_real_cost_and_district_options(game):
    z = fork(game)
    api, client, ai, _ = game
    assert api.engine.save_game("filters-choice")["success"]
    branches = {}
    for mode in ("ignore","support","work"):
        assert api.engine.load_game("filters-choice")["success"]
        e = api.engine
        s=e.state
        current=street(game)["incident"]
        action=next((a for a in current["actions"] if a["kind"]==mode),None)
        if action:
            play(game, "помочь разобрать очередь" if mode=="work" else action["label"])
            assert client.post("/api/action",json={"action":action["label"]}).get_json()["error"]
        before_cash = s.character["credits"]
        action=next(a["label"] for a in street(game)["actions"] if a["op"]=="skip")
        step=play(game,action)
        row=client.get("/api/world").get_json()["filter_news"][-1]
        assert row == step["citylife"]["filters"]["reports"][-1]
        assert before_cash == s.character["credits"]
        bills = {u["zone"]: sum(h["expenses"] for h in s.citylife["districts"][u["zone"]]["homes"]) for u in reserve(e)["users"]}
        branches[mode]=(row,bills)
        conserved(reserve(e))
    assert [branches[x][0]["repaired"] for x in ("ignore","support","work")]==[1,2,2]
    assert [branches[x][0]["cost"] for x in ("ignore","support","work")]==[60,30,30]
    assert not branches["work"][0]["extra_shift"] and branches["support"][0]["extra_shift"]
    before, actual = branches["ignore"]
    after, _ = branches["work"]
    assert len(set(before["unserved"])-set(after["unserved"])) == 1
    assert all("filter_emergency" not in h for area in api.engine.state.citylife["districts"].values() for h in area["homes"])
    # Isolate the fee, retaining precisely the same stock, queued service call,
    # school/household outcomes and random values as the ordinary ignore run.
    e=api.engine
    assert e.load_game("filters-choice")["success"]
    settle=lunar_filters.settle
    def without_fee(state, *args, **kwargs):
        settle(state, *args, **kwargs)
        for area in state.citylife["districts"].values():
            for home in area["homes"]:
                home.pop("filter_emergency", None)
    with patch.object(lunar_filters,"settle",without_fee):
        play(game,next(a["label"] for a in street(game)["actions"] if a["op"]=="skip"))
    normal={u["zone"]:sum(h["expenses"] for h in e.state.citylife["districts"][u["zone"]]["homes"])
            for u in reserve(e)["users"]}
    assert sum(actual.values()) - sum(normal.values()) == before["cost"]
    ai.generate.assert_not_called()


def test_old_slot_or_authored_mvp_does_not_double_book_shipment(game):
    begin(game,"home")
    api, _, _, paths=game
    e=api.engine
    e._advance_time(10*DAY)
    assert e.state.critical_shipment["stage"] == "arrived"
    assert e.save_game("before-feature")["success"]
    p=Path(paths["saves_dir"])/"before-feature.json"
    old=json.loads(p.read_text())
    del old["state"]["citylife"][lunar_filters.KEY]
    p.write_text(json.dumps(old,ensure_ascii=False))
    api.engine=e=GameEngine(**paths)
    assert e.load_game("before-feature")["success"]
    assert reserve(e)["stock"]==6 and reserve(e)["registered"]
    e._advance_time(10*DAY)
    assert reserve(e)["received"]==0
    conserved(reserve(e))


def test_no_filter_facts_from_other_planet_or_from_the_model(game):
    begin(game,"home")
    _,client,model,_=game
    r=client.post("/api/action",json={"action":"Что с фильтрами?"}).get_json()
    assert r["narrative"]=="Эта сводка доступна в Южнополярной колонии."
    assert client.post("/api/map/move",json={"planet":"Луна"}).get_json()["success"]
    play(game,"Подождать сутки")
    for _ in range(10):
        play(game,"Подождать сутки")
    latest=client.get("/api/world").get_json()["filter_news"][-1]
    model._connected=True
    model.generate.return_value='{"angle":"work","stock":900}'
    r=client.post("/api/action/stream",json={"action":"сцена у доски фильтров"}).get_json()
    assert r["narrative"].startswith("На экране")
    assert latest["text"] in r["narrative"] and "900" not in r["narrative"]


def test_authored_mvp_only_keeps_its_original_stock(game):
    _,client,_,_=game
    client.post("/api/character/create",json={"origin":"ORIGIN_EARTH_SLUMS"})
    assert client.post("/api/game/start",json={"name":"Аки","episode":"mvp/tech"}).get_json()["game_state"]["mvp"]
    e=game[0].engine
    assert lunar_filters.KEY not in e.state.citylife
    e._advance_time(20*DAY)
    assert not client.get("/api/world").get_json()["filter_news"]


def test_actual_route_choices_change_reserve_and_travel_does_not_duplicate(game):
    begin(game,"tech")
    api,client,_,_=game
    e=api.engine
    # In this story-based startup, the inspector's real legacy shipment
    # actions are only offered at the existing bench.
    play(game, corridor.PREFIX + "Идти · Испытательный стенд")
    assert e.save_game("lunar-earth-fork")["success"]
    outcomes={}
    for choice in ("Передать акт инспектору","Согласовать замену и новый рейс"):
        e.load_game("lunar-earth-fork")
        play(game,"Сверить накладную с актом испытаний")
        play(game,choice)
        e._advance_time(10*DAY)
        outcomes[choice]=deepcopy(reserve(e))
    assert [w["received"] for w in outcomes.values()]==[3,4]
    for w in outcomes.values():
        conserved(w)
    e.load_game("lunar-earth-fork")
    e._advance_time(6*DAY)
    e.save_game("after-arrival")
    jump=client.post("/api/map/move",json={"planet":"Луна"}).get_json()
    assert jump["success"]
    via_travel=deepcopy(reserve(e))
    e.load_game("after-arrival")
    e._advance_time(jump["travel_hours"]*60)
    assert reserve(e)==via_travel
