"""Optional paired experiment. No campaign code can create this free input."""
import json
import os

import pytest

from src.systems import (
    ceres_food as food,
    ceres_nutrients as nutrients,
    ceres_ration_cofinance as cofinance,
    ceres_water_loop as water,
    economic_ledger as ledger,
    economy_audit,
)
from tests.test_corridor import game  # noqa: F401
from tests.test_economic_scale import standard
from tests.test_solar_exchange import step


def snapshot(state):
    market = state.solar_exchange
    field = market[food.KEY]
    totals = market["totals"]
    entries = state.economic_ledger["entries"]
    return {
        "day": market["last_day"] - market["epoch"],
        "phase": field["phase"],
        "water": field["water"],
        "tank": market[water.KEY]["tank"],
        "nutrient": field["nutrients"],
        "nutrient_delivery_pending": bool(market[nutrients.KEY]["order"]),
        "accepted_nutrients": market[nutrients.KEY]["accepted"],
        "rations": totals.get("made_belt_local_food", 0),
        "ceres_unserved": totals.get("unfed_belt", 0),
        "mars_unserved": totals.get("unfed_mars", 0),
        "lunar_repairs": totals.get("tracked_repairs", 0),
        "tokyo_served": state.orbit["used"],
        "harvests": field["harvests"],
        "paid_harvests": sum(
            row["amount"] for key, row in entries.items()
            if key.startswith(food.PREFIX + "harvest:")
        ),
        "operator_cash": ledger.balance(state.economic_ledger, food.payer(market)),
        "workshop_available": cofinance.available(state, market),
        "postings": len(entries),
    }


def test_225_year_independent_water_probe(game, monkeypatch):
    if os.environ.get("NEXUS_INDEPENDENT_WATER_SOAK") != "225":
        pytest.skip("set NEXUS_INDEPENDENT_WATER_SOAK=225 to run the paired probe")
    monkeypatch.setenv("NEXUS_ECONOMY_PRESET", "solar-living-2387")
    for flag in (food.FLAG, food.LINER_FLAG, nutrients.FLAG, water.FLAG,
                 cofinance.FLAG, cofinance.FREIGHT_FLAG, cofinance.WATER_FLAG):
        monkeypatch.setenv(flag, "1")
    baseline = {}
    summaries = {}
    survey_sample = food.sample
    for dose in (0, 120):
        with monkeypatch.context() as trial:
            api, _, state, _ = standard(game)
            step(api.engine, 200 * 365)
            before = snapshot(state)
            print("ST07_CHECKPOINT", dose, json.dumps(before), flush=True)
            if dose:
                assert before == baseline
                market = state.solar_exchange
                field = market[food.KEY]
                assert field["phase"] in ("ready", "depleted")
                assert field["proved"] >= market["cfg"][food.KEY]["minimum_water"]
                # Model one delivery of certified water, not an escrow payment or
                # new geology. Add the same dose to the audit's material input.
                field["proved"] += dose
                field["water"] += dose
                field["phase"] = "ready"
                trial.setattr(food, "sample", lambda seed, cfg: survey_sample(seed, cfg) + dose)
                assert economy_audit.inspect(state)["balanced"]
            else:
                baseline = before

            for year, years in ((201, 1), (205, 4), (225, 20)):
                step(api.engine, years * 365)
                result = snapshot(state)
                summaries[dose, year] = result
                print("ST07_RESULT", dose, year, json.dumps(result), flush=True)

    control, supplied = summaries[0, 225], summaries[120, 225]
    assert supplied["rations"] > control["rations"]
    assert supplied["paid_harvests"] > control["paid_harvests"]
    assert supplied["accepted_nutrients"] > control["accepted_nutrients"]
    assert supplied["ceres_unserved"] < control["ceres_unserved"]
    assert supplied["mars_unserved"] <= control["mars_unserved"]
    assert supplied["lunar_repairs"] >= control["lunar_repairs"]
    assert supplied["tokyo_served"] >= control["tokyo_served"]
    # One pulse must not become ongoing free stock while the site is depleted.
    assert not supplied["water"]
    assert supplied["rations"] == summaries[120, 205]["rations"]
