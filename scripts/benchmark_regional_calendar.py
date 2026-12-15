"""Measure just the aggregate, not the full server, client, or narrator."""
import json
from statistics import median, quantiles
from time import perf_counter
import tracemalloc

from src.world import calendar_sim


def trial(days, rounds=80):
    samples = []
    start = calendar_sim.DAY * 20
    for _ in range(rounds):
        state = calendar_sim.new("benchmark", start)
        before = perf_counter()
        calendar_sim.advance(state, start + days * calendar_sim.DAY)
        samples.append((perf_counter() - before) * 1000)
    state = calendar_sim.new("benchmark", start)
    tracemalloc.start()
    tracemalloc.reset_peak()
    calendar_sim.advance(state, start + days * calendar_sim.DAY)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "days": days,
        "p50_ms": round(median(samples), 3),
        "p95_ms": round(quantiles(samples, n=20)[18], 3),
        "calendar_peak_bytes": peak,
        "serialized_calendar_bytes_utf8": len(json.dumps(state, ensure_ascii=False).encode("utf-8")),
    }


if __name__ == "__main__":
    print(json.dumps([trial(days) for days in (7, 90)], indent=2))
