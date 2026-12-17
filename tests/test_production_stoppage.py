"""A finance diagnosis must not hide missing materials or missed meals."""
from src.systems import economic_ledger as ledger, production_stoppage as stops
from src.systems import solar_exchange as trade
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


def test_physically_empty_marshals_paid_cash_and_recovery_after_reload(game, monkeypatch):
    monkeypatch.delenv("NEXUS_ECONOMY_PRESET", raising=False)
    api, client, s, _ = standard(game)
    e, m, j = api.engine, s.solar_exchange, s.economic_ledger
    stock, opening, cfg = m["stock"], m["opening"], m["cfg"]
    stock["mars_parts"] = opening["mars_parts"] = 0
    stock["mars_food"] = opening["mars_food"] = 0
    stock["belt_food"] = opening["belt_food"] = 0
    # The northern routes are closed; payloads don't arrive while we compare.
    cfg["closures"] = [[route, 0, 900] for route in cfg["route_capacity"]]
    op = cfg["operating_accounts"]["mars"]
    assert ledger.balance(j, op) >= cfg["production"]["mars_crop_operating_cost"]
    step(e, 120)
    local(e, "farm")
    world = client.get("/api/world").get_json()
    first = world["solar_trade"][stops.KEY]
    assert first == {"event": "active", "started": 120, "changed": 120,
                     "initial": ["no_fitted_part"], "latest": ["no_fitted_part"]}
    assert "на линии нет пригодной оснастки" in world["solar_trade"]["production_status_line"]
    assert "средствами" not in world["solar_trade"]["production_status_line"]
    assert "Теплицы Белого Сада: простой с дня 120" in e._build_system_prompt("Читаю сводку")
    local(e, "deck")
    peer = client.get("/api/world").get_json()["solar_trade"][stops.KEY]
    assert peer["initial"] == ["crew_unfed"]  # available materials and cash do not feed a shift
    assert op not in repr(peer) and ledger.balance(j, op) > 0

    assert e.save_game("stopped")["success"]
    outcomes = []
    for funded in (True, False, True):
        assert e.load_game("stopped")["success"]
        s, m = e.state, e.state.solar_exchange
        j = s.economic_ledger
        # Test-only placement of one certified part before the next cutoff.
        m["stock"]["mars_parts"] += 1
        m["opening"]["mars_parts"] += 1
        if not funded:
            ledger.open_account(j, "fixture:paid-utility", 0, "invoice")
            ledger.transfer(j, "fixture:power", op, "fixture:paid-utility", ledger.balance(j, op),
                            e._campaign_minute(), "Paid earlier invoice", "fixture:power")
        step(e, 30)
        local(e, "farm")
        w = client.get("/api/world").get_json()
        episode = w["solar_trade"][stops.KEY]
        if funded:
            assert episode["event"] == "resumed"
            assert episode["ended"] == 150 and episode["first_output"] > 0
            assert "после простоя" in repr(w["solar_news"])
            assert m["stock"]["mars_parts"] == 0
        else:
            assert episode["started"] == 120 and episode["initial"] == ["no_fitted_part"]
            assert episode["changed"] == 150 and episode["latest"] == ["cycle_unfunded"]
            assert m["stock"]["mars_parts"] == 1
        assert ledger.reconcile(j)
        outcomes.append(episode)
    assert outcomes[0] == outcomes[2]


def test_bounded_transition_record_has_no_false_recovery_when_warehouse_is_full():
    m = {"epoch": 100}
    assert stops.observe(m, "belt", 120, ["no_feedstock", "crew_unfed"], 0)["event"] == "stopped"
    assert stops.observe(m, "belt", 121, ["no_feedstock", "crew_unfed"], 0) is None
    assert stops.observe(m, "belt", 122, [], 0, idle=True) is None
    assert stops.public(m, "belt")["event"] == "active"
    assert stops.observe(m, "belt", 130, [], 2)["event"] == "resumed"
    assert stops.public(m, "belt")["ended"] == 30
    assert stops.observe(m, "belt", 180, ["crew_unfed"], 0)["event"] == "stopped"
    assert stops.observe(m, "belt", 190, [], 3)["event"] == "resumed"
    assert len(m[stops.KEY]["belt"]) == 2 and m[stops.KEY]["belt"]["previous"]["started"] == 180
