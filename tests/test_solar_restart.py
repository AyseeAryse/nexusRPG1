"""Finite physical cold start after a real late-campaign collapse."""

from copy import deepcopy

from src.systems import economic_ledger as ledger, solar_exchange as trade, solar_restart as restart
from tests.test_corridor import game  # noqa:F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import step


def test_cold_start_preserves_the_real_goods_and_repayments_from_a_save(game):
    api, client, s, _ = standard(game)
    e = api.engine
    m = s.solar_exchange
    # Integrated test fixture: mature shared route, physical cold store,
    # stocked scrap/ore and credit, but no Mars parts or regular crew meals.
    step(e, 450)
    j = s.economic_ledger
    mars = m["cfg"]["operating_accounts"]["mars"]
    ledger.open_account(j, "fixture:prior-operating-bills", 0, "Earlier expenses in simulated shock")
    m["cfg"]["freight_tender"]["limited_windows"] = []
    # Resolve existing orders without accumulating unreal claims; this is a
    # new loan only after ordinary Mars parts already in transit are absent.
    for row in m["orders"]:
        val = row["value"] + row["freight"]
        ledger.transfer(j, row["id"]+":fixture-refund", trade.ESCROW, row["buyer"], val,
                        e._campaign_minute(), "Test disruption: in-flight order cancelled and restored", "fixture")
        store = f"{row['origin']}_{row['cargo']}"
        m["stock"][store] += row["qty"]
        m["totals"][f"sent_{store}"] -= row["qty"]
    m["orders"] = []
    ledger.transfer(j, "fixture:mars-loss", mars, "fixture:prior-operating-bills",
                    ledger.balance(j,mars) - 2_768, e._campaign_minute(), "Earlier expenses", "fixture")
    for key, qty in {"mars_parts":0, "mars_food":0, "belt_food":12, "belt_parts":0}.items():
        # Shift fixture initial positions, preserving the stock identities.
        m["opening"][key] += qty - m["stock"][key]
        m["stock"][key] = qty
    m[restart.KEY]["reserved"] = 12
    assert client.post("/api/save", json={"slot_name":"cold-start"}).get_json()["success"]
    outcomes = {}
    target = None
    for tag in ("on","off"):
        assert client.post("/api/load", json={"slot_name":"cold-start"}).get_json()["success"]
        s = e.state
        m, j = s.solar_exchange, s.economic_ledger
        if tag == "off":
            m.pop(restart.KEY)
        before = (m["totals"]["made_mars_food"], m["totals"].get("used_ore",0), m["totals"].get("used_scrap",0))
        if tag == "on":
            for _ in range(30):
                step(e, 30)
                c = m[restart.KEY]["contract"]
                if c:
                    break
            assert c and c["accepted"] is None and c["advance"] > 0
            ref = c["ref"]
            assert ledger.balance(j, restart.ESCROW) == c["advance"]
            assert ref + ":advance" not in j["entries"]
            assert client.post("/api/save", json={"slot_name":"revival-in-transit"}).get_json()["success"]
            assert client.post("/api/load", json={"slot_name":"revival-in-transit"}).get_json()["success"]
            s = e.state
            m, j = s.solar_exchange, s.economic_ledger
            c = m[restart.KEY]["contract"]
            step(e, 100)
            assert c["accepted"] is not None and ledger.balance(j, restart.ESCROW) == 0
            assert j["entries"][ref+":advance"]["payer"] == restart.ESCROW
            target = m["last_day"] + 650
        step(e, target - m["last_day"])
        outcomes[tag] = (m["totals"]["made_mars_food"] - before[0],
                         m["totals"].get("used_ore",0) + m["totals"].get("used_scrap",0) - before[1] - before[2])
        if tag == "on":
            assert m[restart.KEY]["contract"]["paid"] > 0
            assert sum(key.endswith(":hold") and key.startswith("solar:restart:") for key in j["entries"]) == 1
            assert all(r["reference"] == ref for k,r in j["entries"].items() if k.endswith(":restart-setoff"))
            assert ledger.reconcile(j)
    assert outcomes["on"][0] > outcomes["off"][0] and outcomes["on"][1] > outcomes["off"][1]
