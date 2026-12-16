"""The hero can replace, not duplicate, one already-funded municipal shift."""

from copy import deepcopy
from unittest.mock import patch

from src.systems import civic_shift as shift, economic_ledger as ledger, economy_audit, households, regional_work
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_public_accounts import bookmap
from tests.test_solar_exchange import local, step

PILOT = "NEXUS_CERES_CIVIC_SHIFT_PILOT"
PLANET = "Пояс астероидов"


def setup_shift(game, monkeypatch):
    monkeypatch.setenv(PILOT, "1")
    api, client, s, _ = standard(game)
    e = api.engine
    geo, zone = next((g, z) for g,z in e.streets.items() if z["key"] == "prod")
    for f in s.citylife["districts"]["prod"]["firms"]:
        f.update(queue=14, lost=7)
    step(e, 5)
    award = s.citylife[regional_work.KEY]["live"][PLANET]
    assert award["zone"] == "prod" and award["slots"]
    idx = min(map(int,award["slots"]))
    site = zone["sites"][idx]
    e._set_local_start(geo,site["rooms"][0]["address"])
    s.character["age"] = 27
    s.character["skills"][site["skill"]] = 2
    data = client.get("/api/world").get_json()["civic_shift"]
    action = next(r["action"] for r in data["offer"] if r.get("action"))
    return e, client, site, award, data["minute_limit"], action


def test_same_award_pays_npc_or_worker_once_and_reload_preserves_work(game, monkeypatch):
    e,client,site,award,deadline,action = setup_shift(game, monkeypatch)
    ref = award["ref"]
    assert client.post("/api/save",json={"slot_name":"initial-work"}).get_json()["success"]
    outcomes = {}
    for kind, endpoint in (("normal","/api/action"),("stream","/api/action/stream"),("npc",None)):
        assert client.post("/api/load",json={"slot_name":"initial-work"}).get_json()["success"]
        s, j = e.state, e.state.economic_ledger
        cash = s.character["credits"]
        before = e._campaign_minute()
        if endpoint:
            result = client.post(endpoint,json={"action":action}).get_json()
            assert "error" not in result and "приёмки" in result["narrative"]
            assert e._campaign_minute() == before + 480
            assert j["entries"][ref+":reserve"]["amount"] == sum(award["slots"].values()) * 72
            assert ref+":player" not in j["entries"] and s.character["credits"] == cash
            assert client.get("/api/world").get_json()["civic_shift"]["submitted"]
            assert "Оплата не подтверждена" in e._build_system_prompt("Проверяю ведомость")
            assert "error" in client.post("/api/action",json={"action":action}).get_json()
            assert e._campaign_minute() == before + 480
            if kind == "stream":
                assert client.post("/api/save",json={"slot_name":"before-settlement"}).get_json()["success"]
                assert client.post("/api/load",json={"slot_name":"before-settlement"}).get_json()["success"]
                s, j = e.state, e.state.economic_ledger
        e._advance_time(deadline - e._campaign_minute())
        assert economy_audit.inspect(s)["balanced"]
        r = j["entries"].get(ref+":player")
        npc = [v["amount"] for k,v in j["entries"].items() if k.startswith(ref+":site:")]
        personal = 72 if endpoint else 0
        assert s.character["credits"] == cash + personal
        assert (r["payee"] if r else None) == (shift.WALLET if endpoint else None)
        assert r is None or r["amount"] == 72
        if endpoint:
            assert client.get("/api/world").get_json()["civic_shift"]["receipt"]["status"] == "accepted"
            assert "зарегистрированный подрядчик" in repr(client.get("/api/world").get_json()["regional_news"])
        assert bookmap(client)["regional_work"]["balanced"]
        result = s.citylife[regional_work.KEY]["receipts"][PLANET]
        outcomes[kind] = (result["used"],sum(npc)+personal,
                          [(f["queue"],f["closed"]) for f in s.citylife["districts"]["prod"]["firms"]])
        assert "error" in client.post("/api/action",json={"action":action}).get_json()
        assert s.character["credits"] == cash + personal
    assert outcomes["normal"] == outcomes["stream"] == outcomes["npc"]
    assert outcomes["npc"][0] > 0


def test_strict_cutoff_role_location_and_unneeded_release(game, monkeypatch):
    e,client,site,award,deadline,action = setup_shift(game, monkeypatch)
    s, j = e.state, e.state.economic_ledger
    for age, skill in ((17,2),(27,1)):
        s.character["age"] = age
        s.character["skills"][site["skill"]] = skill
        assert "error" in client.post("/api/action",json={"action":action}).get_json()
    s.character["age"],s.character["skills"][site["skill"]] = 27,2
    position = deepcopy(s.current_location)
    local(e,"deck")
    assert "error" in client.post("/api/action",json={"action":action}).get_json()
    s.current_location = position
    assert client.post("/api/save",json={"slot_name":"before-cutoff"}).get_json()["success"]
    e._advance_time(deadline-e._campaign_minute()-480)
    assert "error" in client.post("/api/action",json={"action":action}).get_json()
    assert e._campaign_minute() == deadline - 480
    assert client.post("/api/load",json={"slot_name":"before-cutoff"}).get_json()["success"]
    s, j = e.state,e.state.economic_ledger
    e._advance_time(deadline-e._campaign_minute()-481)
    assert "narrative" in client.post("/api/action",json={"action":action}).get_json()
    assert e._campaign_minute() == deadline - 1
    for firm in s.citylife["districts"]["prod"]["firms"]:
        firm.update(queue=0,lost=0,jobs=0)
    class Quiet:
        def randrange(self,*args):
            return 0
    with patch.object(households,"council",return_value=(0,Quiet())):
        e._advance_time(1)
    ref = award["ref"]
    assert ref+":player" not in j["entries"]
    assert j["entries"][ref+":release"]["amount"] == j["entries"][ref+":reserve"]["amount"]
    assert client.get("/api/world").get_json()["civic_shift"]["receipt"]["status"] == "unneeded"
    assert ledger.reconcile(j)
    assert economy_audit.inspect(s)["balanced"]


def test_old_save_does_not_show_work_pilot(game, monkeypatch):
    monkeypatch.delenv(PILOT, raising=False)
    api,client,s,_ = standard(game)
    local(api.engine,"prod")
    assert client.post("/api/save",json={"slot_name":"without-shift-policy"}).get_json()["success"]
    monkeypatch.setenv(PILOT,"1")
    assert client.post("/api/load",json={"slot_name":"without-shift-policy"}).get_json()["success"]
    assert client.get("/api/world").get_json()["civic_shift"] is None


def test_paid_ore_reaches_qualified_player_through_real_council_and_escrow(game, monkeypatch):
    from src.systems import ceres_royalty_works as civic, ceres_treasury as treasury

    monkeypatch.setenv(PILOT,"1")
    monkeypatch.setenv("NEXUS_CERES_ROYALTY_WORKS_PILOT","1")
    api,client,s,_ = standard(game)
    e,m,j = api.engine,s.solar_exchange,s.economic_ledger
    m["stock"]["belt_ore"] = m["opening"]["belt_ore"] = 9
    m.pop("freight_dividend",None)
    fund = regional_work.account(PLANET,"fund")
    sink = "fixture:older-fulfilled-works"
    ledger.open_account(j,sink,0,"Исполненные заказы в стартовой смете")
    ledger.transfer(j,"fixture:older-works",fund,sink,ledger.balance(j,fund)-24,
                    e._campaign_minute(),"Выполненные смены до площадки испытания","fixture:older")
    step(e,505)
    t = treasury.state(m)
    assert t["royalties"] > 0 and not t[civic.KEY]["paid"] and ledger.balance(j,fund) == 24
    geo,zone = next((g,z) for g,z in e.streets.items() if z["key"]=="prod")
    for firm in s.citylife["districts"]["prod"]["firms"]:
        firm.update(queue=14,lost=7)
    step(e,5)
    authorization = s.citylife[regional_work.KEY]["live"][PLANET]
    assert authorization["zone"] == "prod" and sum(authorization["slots"].values()) == 1
    ref = authorization["ref"]
    posted = j["entries"][civic.PREFIX + str(t[civic.KEY]["last"]["day"])]
    assert posted["amount"] == 48 and posted["payee"] == fund
    reserve = j["entries"][ref+":reserve"]
    assert reserve["payer_before"] == 72 and reserve["amount"] == 72
    slot = int(next(iter(authorization["slots"])))
    site = zone["sites"][slot]
    e._set_local_start(geo,site["rooms"][0]["address"])
    s.character["age"] = 27
    s.character["skills"][site["skill"]] = 3
    info = client.get("/api/world").get_json()["civic_shift"]
    action = next(row["action"] for row in info["offer"] if row.get("action"))
    before = s.character["credits"]
    assert "narrative" in client.post("/api/action",json={"action":action}).get_json()
    assert s.character["credits"] == before
    e._advance_time(info["minute_limit"]-e._campaign_minute())
    assert j["entries"][ref+":player"]["amount"] == 72 and s.character["credits"] == before + 72
    assert not any(key.startswith(ref+":site:") for key in j["entries"])
    assert j["entries"][ref+":player"]["payer_before"] >= 72
    assert economy_audit.inspect(s)["balanced"]
