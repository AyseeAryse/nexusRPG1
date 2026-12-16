"""Independent player starts reach the same simulated public supply system."""
from copy import deepcopy

import pytest

from src.systems import economic_scale as scale, economy_audit, heir_freight, lunar_filters
from tests.test_academic import choose, launch_clerk
from tests.test_corridor import game  # noqa: F401
from tests.test_heir_freight import act, start


@pytest.mark.parametrize("route", ["clerk", "heir_company", "heir_observe"])
def test_origin_authority_and_public_supply(game, monkeypatch, route):
    api, client, model, paths = game
    monkeypatch.setenv(scale.PROFILE_ENV, scale.LIVING_PROFILE)
    for _, _, flag in scale.PILOTS:
        monkeypatch.delenv(flag, raising=False)
    paths = {**paths, "economy_profile": True}
    api.engine = type(api.engine)(**paths)
    paid = route == "heir_company"

    if route == "clerk":
        launch_clerk(game)
        choose(game, "request_packet")
        choose(game, "clerk_extension")
        choose(game, "wait_packet")
        choose(game, "register_packet")
        choose(game, "wait")
        state = client.get("/api/state").get_json()
        assert state["academic_case"]["decision"]["signed_by"] == "Хаяси Рэй"
        assert "evidence" not in state["academic_case"]
        assert not state["heir_freight"]
    else:
        assert start(game).status_code == 200
        state = client.get("/api/state").get_json()
        assert not state["academic_case"]
        assert "company" not in {a["op"] for a in state["heir_freight"]["actions"]}
        if paid:
            act(game, "mandate")
            act(game, "company")

    assert client.get("/api/world").get_json()["price_scale"]["preset"]["id"] == scale.LIVING_PROFILE
    assert not client.get("/api/world").get_json()["filter_news"]
    assert client.post("/api/save", json={"slot_name": "origin-before-delivery"}).get_json()["success"]

    def finish():
        e = api.engine
        for _ in range(10):
            response = client.post("/api/action", json={"action": "Подождать сутки"}).get_json()
            assert "error" not in response
        before_move = e._build_system_prompt("Читаю лунную сводку")
        assert "История, не новая поставка" not in before_move
        assert "Из земного рейса зачислено в резерв:" not in before_move
        assert client.post("/api/map/move", json={"planet": "Луна"}).get_json()["success"]
        public = client.get("/api/world").get_json()
        arrivals = [x for x in public["filter_news"] if x["received"]]
        assert len(arrivals) == 1
        row = arrivals[0]
        opened = e.state.citylife[lunar_filters.KEY]["opened_day"]
        assert (row["received"], row["day"] - opened) == ((4, 5) if paid else (3, 10))
        prompt = e._build_system_prompt("Читаю сводку")
        latest = public["filter_news"][-1]
        assert latest["text"] in prompt
        assert prompt.count("Из земного рейса зачислено в резерв:") == 1
        if paid:
            assert "История, не новая поставка: за 5 сут. до текущей сводки. Из земного рейса зачислено в резерв: 4." in prompt
            assert row["text"] not in prompt  # Don't recite then-current stock as present.
        else:
            assert "История, не новая поставка" not in prompt
        journal = e.state.economic_ledger
        receipt = journal["entries"].get(heir_freight.PAYMENT)
        assert (receipt["amount"] if receipt else 0) == (11_100 if paid else 0)
        assert economy_audit.inspect(e.state)["balanced"]
        return deepcopy((arrivals, journal, e.state.solar_exchange))

    first = finish()
    # A saved world, not the process's present environment, owns the profile.
    monkeypatch.delenv(scale.PROFILE_ENV)
    api.engine = type(api.engine)(**paths)
    assert client.post("/api/load", json={"slot_name": "origin-before-delivery"}).get_json()["success"]
    assert finish() == first
    model.generate.assert_not_called()
