"""Reproduce the comparison in the atlas. No external AI or real save directories."""

import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.core.engine import GameEngine
from src.systems import corridor, season


def playthrough(role, branch):
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch("src.core.engine.AIConnector") as ai,
    ):
        engine = GameEngine(saves_dir=tmp + "/saves", db_dir=tmp + "/db")
        engine.create_custom_character({"origin": "ORIGIN_EARTH_SLUMS"})
        view = engine.start_game("Рэй", "season450/" + role)["game_state"]

        def act(label):
            result = engine.process_player_action(corridor.PREFIX + label)
            if "error" in result:
                raise ValueError(result["error"])
            return result["game_state"]

        while view["corridor"]["day"] <= 90:
            day = view["corridor"]["day"]
            visible = view["corridor"]["season"]
            if branch is not None and visible["card"]:
                labels = [item["label"] for item in visible["actions"] if item["story"]]
                view = act(labels[branch].removeprefix(corridor.PREFIX))
            if day <= 7:
                if day <= 4:
                    act(season.WORK)
                view = act("До следующего утра")
            else:
                view = act(season.PLAN)
        ai.return_value.generate.assert_not_called()
        result = engine.state.corridor["season"]["months"]
        assert result[-1]["shifts"] == 55
        return result


if __name__ == "__main__":
    runs = {
        role: [playthrough(role, b) for b in [0, 1, None]]
        for role in ["home", "tech", "city"]
    }
    (ROOT / "docs/worldbuilding/SEASON_2387_RUNS.json").write_text(
        json.dumps(runs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
