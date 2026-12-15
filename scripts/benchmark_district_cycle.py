"""Compare the five-day district simulation with and without incident hooks."""

from copy import deepcopy
import json
from statistics import median
from time import perf_counter
from tracemalloc import get_traced_memory, reset_peak, start, stop

from src.core.engine import GameEngine
from src.systems import households, citylife


def measure():
    engine = GameEngine()
    engine.create_custom_character({"origin":"ORIGIN_EARTH_SLUMS","specialization":"SPEC_ENGINEER"})
    engine.state.id = "district-audit"
    engine.start_game("Аки", "corridor/home")
    state = engine.state
    zone_data = engine.streets
    old_zone_data = {geo: {**zone, "incident_rules": []} for geo, zone in zone_data.items()}
    at = engine._campaign_minute()
    output = []
    for days in (5, 90):
        for tag, zones in (("without_rules", old_zone_data), ("with_rules", zone_data)):
            timings = []
            for _ in range(9):
                temp = deepcopy(state)
                begin = perf_counter()
                target = at + households.DAY * days
                households.advance(temp, zones, target, citylife.day_at(target),
                                   lambda s, n: citylife.expire(s, n))
                timings.append((perf_counter() - begin)*1000)
            temp = deepcopy(state)
            start()
            reset_peak()
            households.advance(temp,zones,target,citylife.day_at(target),lambda s,n: citylife.expire(s,n))
            _, peak = get_traced_memory()
            stop()
            output.append(dict(days=days, mode=tag, median_ms=round(median(timings),3),
                               simulation_peak_bytes=peak,
                               citylife_json_bytes=len(json.dumps(temp.citylife,ensure_ascii=False).encode())))
    return output


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
