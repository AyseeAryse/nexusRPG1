"""Measure active lifepath coverage and exercise every workplace offline.

Locations are set directly in the employer probe. Travel tests live in test_citylife.
Only the narrator is mocked. No real saves or databases are accessed.
"""

import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core.engine import GameEngine
from src.systems import citylife


def lifepaths(engine):
    creation = engine.get_creation_data()
    skills = {s["skill"] for z in engine.streets.values() for s in z["sites"]}
    for key, field in (
        ("origins", "origin"),
        ("formative_years", "formative_years"),
        ("specializations", "specialization"),
    ):
        aligned = targeted = 0
        rows = creation[key]
        for row in rows:
            aligned += any(
                row.get("skill_mods", {}).get(skill, 0) > 0 for skill in skills
            )
            engine.state.active_quests = []
            # Isolate each axis. Universal contracts do not count as a tailored start.
            engine._assign_starting_quests(
                row["id"] if field == "origin" else "",
                row["id"] if field == "specialization" else "",
            )
            targeted += len(engine.state.active_quests) > 1
        print(
            f"{key} · {len(rows)} · профиль работы {aligned} · адресный старт {targeted}"
        )


def workplaces(engine):
    regions = Counter()
    types = set()

    def play(label):
        response = engine.process_player_action(label)
        if response.get("error"):
            raise RuntimeError((label, response["error"]))
        return response["game_state"]["citylife"]

    def select(actions, op):
        return play(next(a["label"] for a in actions if a["op"] == op))

    for geo, zone in engine.streets.items():
        for i, site in enumerate(zone["sites"]):
            engine.create_custom_character({"origin": "ORIGIN_EARTH_SLUMS"})
            engine.state.id = "review"
            engine.start_game("Аки", "corridor/home")
            engine.state.current_location = dict(zip(citylife.GEO, geo), place="")
            city = play(engine._city_view()["rooms"][2 * i]["label"])
            city = select(city["actions"], "talk")
            for op in ("past", "hire", "shift", "morning", "shift"):
                city = select(city["life"]["actions"], op)
            assert city["life"]["case"]
            city = select(city["life"]["actions"], "queue")
            assert "case" not in city["life"]
            assert engine.state.character["xp"] == 80
            types.add(site["name"])
            regions[geo[0]] += 1
    print(
        f"Две смены и решение по заказу · {sum(regions.values())} предприятий · {len(types)} типов"
    )
    print(dict(regions))


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, patch("src.core.engine.AIConnector") as model:
        game = GameEngine(saves_dir=tmp + "/saves", db_dir=tmp + "/db")
        lifepaths(game)
        workplaces(game)
        model.return_value.generate.assert_not_called()
