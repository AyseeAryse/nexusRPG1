"""Profile turn rollback on an existing save without modifying the original.

Run from repo root: python -m scripts.benchmark_turn_checkpoint /path/to/save.json
On Linux report process-wide peak RSS separately from checkpoint time.
"""
import argparse
import json
from pathlib import Path
from shutil import copyfile
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from src.core.engine import GameEngine
from src.systems import economic_ledger


def peak_rss_kib():
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    except OSError:
        pass
    return None


def run(path, repeats=5):
    with TemporaryDirectory() as tmp:
        engine = GameEngine(db_dir=str(Path(tmp) / "db"), saves_dir=tmp)
        copyfile(path, Path(tmp) / "profile.json")
        start = perf_counter()
        result = engine.load_game("profile")
        load_s = perf_counter() - start
        if not result.get("success"):
            raise RuntimeError(result.get("error", "Load failed"))
        loaded_peak = peak_rss_kib()
        ledger = engine.state.economic_ledger
        ids = tuple(ledger["entries"])
        times = []
        for _ in range(repeats):
            start = perf_counter()
            snapshot = engine.capture_turn()
            times.append(perf_counter() - start)
            engine.restore_turn(snapshot)
        peak = peak_rss_kib()
        restored = engine.state.economic_ledger
        if restored != ledger or tuple(restored["entries"]) != ids or not economic_ledger.reconcile(restored):
            raise RuntimeError("Checkpoint changed the ledger")
        return {"entries": len(ids), "save_bytes": path.stat().st_size, "load_seconds": round(load_s, 3),
                "checkpoint_median_ms": round(median(times) * 1000, 1),
                "after_load_peak_rss_kib": loaded_peak, "after_checkpoint_peak_rss_kib": peak}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("save", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.save), indent=2))
