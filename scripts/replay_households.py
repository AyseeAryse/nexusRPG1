"""Run a reproducible 10-year, no-player baseline without an AI connection."""

import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.core.engine import GameEngine


def sample(engine, days):
    areas = list(engine.state.citylife["districts"].values())
    homes = [h for area in areas for h in area["homes"]]
    cash = [h["cash"] for h in homes]
    results = [h["previous"][1] for h in homes]
    assert all(h["done"] + h["missed"] == days // 15 for h in homes)
    return dict(
        days=days,
        homes=len(homes),
        median=int(median(cash)),
        debt=sum(x < 0 for x in cash),
        solved=results.count("solved"),
        delayed=results.count("delayed"),
        decisions=sum(sum(area["influence"]) for area in areas),
        projects=sum(h["done"] + h["missed"] for h in homes),
    )


def replay():
    with TemporaryDirectory() as tmp, patch("src.core.engine.AIConnector") as ai:
        engine = GameEngine(saves_dir=tmp + "/saves", db_dir=tmp + "/db")
        engine.create_custom_character({"origin": "ORIGIN_EARTH_SLUMS"})
        engine.state.id = "balance"
        engine.start_game("Аки", "corridor/home")
        previous = 0
        report = []
        for day in (15, 30, 90, 360, 1080, 3600):
            engine._advance_time((day - previous) * 1440)
            report.append(sample(engine, day))
            previous = day
        ai.return_value.generate.assert_not_called()
        return report


if __name__ == "__main__":
    path = ROOT / "docs/worldbuilding/HOUSEHOLD_RUNS.json"
    path.write_text(
        json.dumps(replay(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
