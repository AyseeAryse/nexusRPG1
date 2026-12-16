"""One procedural workshop incident, three authority profiles, one real cash book."""
from copy import deepcopy

from src.systems import charter_budget as charter, citylife, district_incidents
from src.systems import economic_ledger as ledger, economy_audit, heir_freight, households
from src.systems import lunar_filters, polar_procurement as polar
from tests.test_citylife import street
from tests.test_corridor import game  # noqa:F401
from tests.test_solar_exchange import local, step

DAY = 1440


def stage(game):
    api, client, model, paths = game
    api.engine = type(api.engine)(**{**paths, "economy_profile": True})
    assert client.post("/api/character/create", json={"origin": heir_freight.ORIGIN, "age": 27}).status_code == 200
    api.engine.state.id = "l01-audit-5"
    assert client.post("/api/game/start", json={"name": "Рэй"}).status_code == 200
    s = api.engine.state
    step(api.engine, 30)
    assert charter.public_sponsors(s)["arrears"] == 3168
    w = s.citylife[lunar_filters.KEY]
    local(api.engine, w["hub"])
    zone = api.engine.streets[tuple(s.current_location[k] for k in citylife.GEO)]
    area = households.district(s, zone)
    site = w["workshop"]
    # Fixture: conserved previous issuance and a genuine expense outside this
    # repair programme, rather than overriding either authoritative balance.
    w["issued"] += w["stock"]
    w.update(stock=0, reserve_target=max(w["reserve_target"], 4))
    area["firms"][site].update(queue=14, jobs=0)
    area["backed"] = None
    day = citylife.day_at(api.engine._campaign_minute())
    district_incidents.seed(area, zone, s.citylife["blocks"], (day + 5) * DAY + 480, site, "filters")
    assert area["pressure_incident"]["site"] == site
    assert area["pressure_incident"]["subject"] == "filters"
    s.current_location["place"] = zone["sites"][site]["rooms"][0]["address"]
    s.citylife[charter.KEY]["policy"]["emergency"]["approvals"] = []
    j = s.economic_ledger
    ledger.open_account(j, "fixture:separate_lunar_obligation", 0, "Existing charge due from this programme")
    available = ledger.balance(j, polar.MAINTENANCE)
    assert available > 0
    ledger.transfer(j, "fixture:l01:unrelated_obligation", polar.MAINTENANCE,
                    "fixture:separate_lunar_obligation", available, api.engine._campaign_minute(),
                    "Fixture: earlier equipment invoice", "fixture")
    s.character["credits"] = 9000
    return api, client, model, zone, site


def options(game):
    return {a["kind"]: a for a in street(game)["incident"]["actions"]}


def test_one_lunar_incident_read_work_civic_audit_and_cash_are_different_authorities(game):
    api, client, model, zone, site = stage(game)
    s = api.engine.state
    assert set(options(game)) == {"read"}
    assert "не хватает средств" in street(game)["incident"]["current"]["public"]

    # Skill and a real local contact are separate from the hero's money.
    talk = next(x for x in street(game)["actions"] if x["op"] == "talk")
    assert client.post("/api/action", json={"action": talk["label"]}).status_code == 200
    technician_contact = next(n for n in s.npc_registry.npcs.values() if n["name"] == talk["who"])
    technician_contact["trust"] = 1
    s.character["skills"][zone["sites"][site]["skill"]] = 3
    assert set(options(game)) == {"read", "work"}

    technician_contact["trust"] = 3
    s.character["credits"] = 0
    assert set(options(game)) == {"read", "work", "audit", "support"}
    s.character["credits"] = 9000
    funded = options(game)["fund"]
    assert funded["quote"] == 528
    exchange = s.solar_exchange
    saved = (exchange["active"], exchange["lunar_service_slots"], exchange["stock"]["moon_parts"])
    exchange["active"], exchange["lunar_service_slots"], exchange["stock"]["moon_parts"] = True, 0, 0
    assert "fund" not in options(game)  # Credits do not substitute for parts.
    exchange["active"], exchange["lunar_service_slots"], exchange["stock"]["moon_parts"] = saved
    assert client.post("/api/save", json={"slot_name": "one-incident"}).get_json()["success"]
    start_book = deepcopy(s.economic_ledger)

    outcomes = {}
    authority = {}
    for label in ("ignore", "fund"):
        assert client.post("/api/load", json={"slot_name": "one-incident"}).get_json()["success"]
        s = api.engine.state
        audit_label = options(game)["audit"]["label"]
        assert "Запрос к администрации принят" in client.post("/api/action/stream", json={"action": audit_label}).get_json()["narrative"]
        assert "audit" not in options(game)
        assert s.economic_ledger == start_book
        if label == "fund":
            bad = funded["label"].replace("fund:528", "fund:527")
            assert client.post("/api/action", json={"action": bad}).get_json()["error"]
            answer = client.post("/api/action", json={"action": funded["label"]}).get_json()
            assert "528 ₡ зачислены" in answer["narrative"]
            assert "error" in client.post("/api/action/stream", json={"action": funded["label"]}).get_json()
            assert s.character["credits"] == 8472
            assert ledger.balance(s.economic_ledger, polar.MAINTENANCE) == 528
        step(api.engine, 5)
        news = client.get("/api/world").get_json()["filter_news"][-1]
        outcomes[label] = news["repaired"]
        contacts = {n["name"]: n["trust"] for n in s.npc_registry.npcs.values() if n.get("resident")}
        authority[label] = deepcopy((s.faction_reputation, s.relationships, contacts,
                                     s.active_quests, s.character["xp"], s.citylife.get("career")))
        assert economy_audit.inspect(s)["balanced"]
        assert s.character["credits"] == (8472 if label == "fund" else 9000)
        assert charter.public_sponsors(s)["arrears"] == 3168
        assert any("Ответ на запрос:" in line and "просрочка 3168" in line for line in s.citylife["diary"])
    assert outcomes == {"ignore": 0, "fund": 1}
    assert authority["ignore"] == authority["fund"]
    model.generate.assert_not_called()
