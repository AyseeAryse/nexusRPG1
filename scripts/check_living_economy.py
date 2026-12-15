"""Measure natural incidence, memory window and lot conservation without a player."""

import json
from collections import Counter
from statistics import median, quantiles
from time import perf_counter
from tracemalloc import get_traced_memory, start, stop

from src.core.engine import GameEngine
from src.systems import citylife, households


def run(seeds=24, days=360):
    count = Counter()
    timings = []
    sizes = []
    max_history = 0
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
            households.advance(s, e.streets, target, citylife.day_at(target), citylife.expire)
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
            households.advance(s, e.streets, target, citylife.day_at(target), citylife.expire)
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
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
