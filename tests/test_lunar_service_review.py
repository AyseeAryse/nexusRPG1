"""A soldier's filing can change one real civic allocation, not a cargo order."""
from copy import deepcopy

import pytest

from src.systems import citylife, economic_scale, economy_audit, households, lunar_filters, lunar_service_review as review, solar_exchange
from tests.test_corridor import game  # noqa: F401
from tests.test_living_economy_profile import clean_env

DAY = 1440


def books(e):
    return e.state.citylife[lunar_filters.KEY]


def advance_cutoff(e):
    s = e.state
    day = s.citylife["epoch"] + (s.citylife["blocks"] + 1) * 5
    e._advance_time(day * DAY + 480 - e._campaign_minute())


def stress(e, stock):
    """Use existing modules ahead of schedule and pre-load the repair backlog."""
    s = e.state
    w = books(e)
    assert stock <= w["stock"]
    w["issued"] += w["stock"] - stock
    w["stock"] = stock
    area = s.citylife["districts"][w["hub"]]
    area["firms"][w["workshop"]].update(queue=11, jobs=0)
    area["backed"] = 0
    next_block = s.citylife["blocks"] + 1
    area["seed"] = next(n for n in range(100) if households.council({**area, "seed": n}, next_block)[0] != 1)


def prepare(game, monkeypatch):
    clean_env(monkeypatch)
    monkeypatch.setenv(economic_scale.PROFILE_ENV, economic_scale.LIVING_PROFILE)
    api, client, _, paths = game
    api.engine = e = type(api.engine)(**{**paths, "economy_profile": True})
    assert client.post("/api/character/create", json={"origin":"ORIGIN_EARTH_SLUMS",
        "specialization":"SPEC_SOLDIER","age":30}).status_code == 200
    assert "game_state" in client.post("/api/game/start", json={"name":"Хару"}).get_json()
    assert client.post("/api/map/move", json={"planet":"Луна","district":"Перемычка"}).get_json()["success"]
    s = e.state
    w = books(e)
    zone = e.streets[tuple(s.current_location[k] for k in citylife.GEO)]
    address = zone["sites"][w["workshop"]]["rooms"][0]["address"]
    enter = next(r["label"] for r in e._city_view()["rooms"] if r["address"] == address)
    assert "error" not in client.post("/api/action", json={"action":enter}).get_json()
    assert not review.options(e)
    while s.citylife["blocks"] < 3:
        advance_cutoff(e)
    stress(e, 1)
    advance_cutoff(e)
    assert w["reports"][-1]["issued"] == 2 and w["reports"][-1]["unserved"] == ["green"]
    stress(e, 0)
    choices = client.get("/api/world").get_json()["lunar_service_reviews"]
    assert len(choices) == 1 and choices[0]["waiting_cycles"] == 1
    assert "Зелёная секция" in choices[0]["title"]
    return e, choices[0]["action"]


def test_next_real_issuance_moves_one_module_with_same_supply_and_cost_basis(game, monkeypatch):
    e, action = prepare(game, monkeypatch)
    _, client, model, _ = game
    assert e.save_game("same-lunar-queue")["success"]
    at = e._campaign_minute()
    results = {}
    for path in (None, "/api/action", "/api/action/stream"):
        assert e.load_game("same-lunar-queue")["success"]
        w = books(e)
        c = e.state.character
        money, inv, j = c["credits"], deepcopy(e.state.inventory), deepcopy(e.state.economic_ledger)
        if path:
            response = client.post(path, json={"action":action}).get_json()
            assert "Заявка зарегистрирована" in response["narrative"]
            assert e._campaign_minute() == at + review.MINUTES
            assert not review.options(e)
            assert deepcopy(e.state.economic_ledger) == j and money == c["credits"] and inv == e.state.inventory
            assert not w["reports"][-1].get(review.KEY)
            assert e.save_game("accepted-civil-review")["success"]
            assert e.load_game("accepted-civil-review")["success"]
            assert client.post(path, json={"action":action}).get_json()["error"]
            assert review.KEY in books(e)
            assert "распределение ещё не изменилось" in client.get("/api/world").get_json()["lunar_service_review_notice"]
        advance_cutoff(e)
        w = books(e)
        row = w["reports"][-1]
        assert review.KEY not in w
        assert economy_audit.inspect(e.state)["balanced"]
        assert w["stock"] == w["initial"] + w["remanufactured"] + w["received"] - w["issued"]
        results[path] = row
        world = client.get("/api/world").get_json()
        assert world["lunar_service_review_notice"] is None
        view = world["filter_news"][-1]
        assert view["text"] in e._build_system_prompt("Читаю итог гражданской сверки")
        if path:
            assert view[review.KEY]["result"] == "changed"
            assert "Гражданская смена" in view["text"] and "Хару" not in view["text"]
            assert client.post(path, json={"action":action}).get_json()["error"]
            assert client.post("/api/map/move",json={"planet":"Земля"}).get_json()["success"]
            assert not client.get("/api/world").get_json()["filter_news"]
            assert "Гражданская смена дала" not in e._build_system_prompt("Что случилось на Луне?")
    control, played = results[None], results["/api/action"]
    assert played == results["/api/action/stream"]
    assert set(control["unserved"]) - set(played["unserved"]) == {"green"}
    assert set(played["unserved"]) - set(control["unserved"]) == {"link"}
    for field in ("issued","received","repaired","stock","cost"):
        assert control[field] == played[field]
    assert control["issued"] == 1
    # The opening can use narration; the filing and settlement are rules-only.
    assert model.generate.call_count == 1


def test_stock_disappears_after_filing_no_renewal_and_no_material_debit(game, monkeypatch):
    e, action = prepare(game, monkeypatch)
    _, client, _, _ = game
    assert not client.post("/api/action/stream", json={"action":action}).get_json().get("error")
    # Loss of available parts before the real cutoff, after the request exists.
    monkeypatch.setattr(solar_exchange, "repair_capacity", lambda _s, _planned: 0)
    advance_cutoff(e)
    w = books(e)
    row = w["reports"][-1]
    assert row["issued"] == row["repaired"] == 0
    assert row[review.KEY]["result"] == "no_stock"
    assert review.KEY not in w
    assert e.save_game("expired-after-shortage")["success"]
    assert e.load_game("expired-after-shortage")["success"]
    assert client.post("/api/action", json={"action":action}).get_json()["error"]
    advance_cutoff(e)
    assert review.KEY not in books(e)["reports"][-1]


@pytest.mark.parametrize("barrier", ["wrong_room", "minor", "civilian", "equal_deadline", "wrong_campaign"])
def test_rejects_stale_or_ineligible_filing_without_time_or_money(game, monkeypatch, barrier):
    e, action = prepare(game, monkeypatch)
    _, client, _, _ = game
    s = e.state
    if barrier == "wrong_room":
        s.current_location["place"] = "Чужой пост"
    elif barrier == "minor":
        s.character["age"] = 17
    elif barrier == "civilian":
        s.character["specialization"] = "SPEC_PILOT"
    elif barrier == "equal_deadline":
        cutoff = (books(e)["reports"][-1]["day"] + 5) * DAY + 480
        e._advance_time(cutoff - review.MINUTES - e._campaign_minute())
    else:
        action = action.replace(s.id, "old-campaign", 1)
    before = deepcopy((s.economic_ledger, s.game_time))
    assert client.post("/api/action/stream", json={"action":action}).get_json()["error"]
    assert before == (s.economic_ledger, s.game_time) and review.KEY not in books(e)


def test_equal_wait_full_coverage_and_old_cutoff_keep_base_order():
    queue = [{"zone": "a"}, {"zone": "b"}]
    base = {"reports": [{"block": 3, "unserved": ["a", "b"]}],
            "district_names": {"a": "А", "b": "Б"}}
    for issued, cutoff, verdict in ((1, 300, "no_priority"), (2, 300, "standard"), (1, 301, "expired")):
        w = {**base, review.KEY: {"zone":"b","block":4,"cutoff":cutoff,"filed_minute":260}}
        keep, result = review.settle(w, queue, issued, 4, 300)
        assert keep == queue and review.KEY not in w and result["result"] == verdict
