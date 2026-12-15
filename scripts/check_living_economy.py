"""Measure natural incidence, memory window and lot conservation without a player."""

import json
from collections import Counter
from statistics import median, quantiles
from time import perf_counter
from tracemalloc import get_traced_memory, start, stop

from src.core.engine import GameEngine
from src.systems import households, lunar_filters


def run(seeds=24, days=360):
    count = Counter()
    timings = []
    sizes = []
    max_history = 0
    moon_peak_reports = 0
    max_peak = 0
    first = []
    for n in range(seeds):
        e = GameEngine()
        e.create_custom_character({"origin": "ORIGIN_EARTH_SLUMS"})
        e.state.id = f"living-economy:{n}"
        e.start_game("Тест", "corridor/home")
        s = e.state
        at = e._campaign_minute()
        first_delay = None
        t0 = perf_counter()
        for step in range(1, days//households.BLOCK+1):
            target = at + step * households.BLOCK * households.DAY
            e._advance_time(target - e._campaign_minute())
            w = s.citylife[lunar_filters.KEY]
            assert w["stock"] == w["initial"] + w["received"] + w["remanufactured"] - w["issued"]
            lunar = w["reports"][-1]
            count["lunar_changed_filters"] += lunar["issued"]
            count["lunar_delayed_replacements"] += len(lunar["unserved"])
            count["lunar_arrivals"] += lunar["received"] > 0
            moon_peak_reports = max(moon_peak_reports, len(w["reports"]))
            o = s.orbit
            r = o["receipts"][-1]
            assert o["stock"] == 12 + o["delivered"] + o["imports"] - o["used"] - o["sold"]
            assert o["made"] == o["delivered"] + (o["contract"]["qty"] if o["contract"] else 0)
            max_history = max(max_history, len(o["receipts"]))
            count["steps"] += 1
            count["delays"] += r["delayed"]
            count["shortages"] += r["short"] > 0
            count["imports"] += r["imported"] > 0
            count["regional_funding"] += sum(bool(zone.get("target")) for zone in s.citylife["regions"].values())
            if r["delayed"] and first_delay is None:
                first_delay = target // households.DAY - at // households.DAY
        timings.append((perf_counter() - t0) * 1000)
        if first_delay is not None:
            first.append(first_delay)
        sizes.append(len(json.dumps([s.citylife, s.orbit], ensure_ascii=False).encode()))
        if n == 0:
            start()
            target = at + 2 * days * households.DAY
            e._advance_time(target - e._campaign_minute())
            _, max_peak = get_traced_memory()
            stop()
    return {
        "seeds": seeds, "days_per_seed": days, **count,
        "seeds_with_a_delay": len(first),
        "first_delay_game_day_median": median(first) if first else None,
        "year_ms_median": round(median(timings), 1),
        "year_ms_p95": round(quantiles(timings, n=20)[-1], 1),
        "extra_year_peak_bytes": max_peak,
        "max_economy_json_bytes": max(sizes),
        "max_local_reports": max_history,
        "max_lunar_reports": moon_peak_reports,
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
