"""Emit an index of loader decisions and observed named reads in one smoke run."""

import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ai.knowledge_base import KnowledgeBase
from src.core.engine import GameEngine
from src.systems.district_factions import key, shop_offer


def audit():
    paths = sorted((ROOT / "game_data/active").rglob("*.json"))
    reads = set()
    getter = KnowledgeBase.get_file

    def get_file(kb, name):
        value = getter(kb, name)
        if value is not None:
            reads.update(k for k, v in kb.files.items() if value is v)
        return value

    with (
        TemporaryDirectory() as tmp,
        patch("src.core.engine.AIConnector") as narrator,
        patch.object(KnowledgeBase, "get_file", get_file),
    ):
        narrator.return_value.generate.return_value = "Утро."
        game = GameEngine(saves_dir=tmp + "/saves", db_dir=tmp + "/db")
        for p in game.get_presets():
            game.create_character_from_preset(p["id"])
        for episode in (None, "season450/home", "corridor/tech", "corridor/city"):
            game.create_custom_character(
                {"origin": "ORIGIN_EARTH_SLUMS", "specialization": "SPEC_ENGINEER"}
            )
            game.start_game("Аки", episode)
            game.get_full_state()
            game._build_system_prompt("Смотрю на часы")
            shop_offer(game)
        loaded = game.kb.files
        source = loaded["FACTIONS_MASTER.json"]
        factions = source.get("data", source)["factions"]
        counts = Counter(key(row["name"]) for row in factions)
        used = {
            name
            for world in game.galaxy_map.map.values()
            for city in world["cities"].values()
            for district in city["districts"].values()
            for name in district.get("factions", [])
        }
        matches = sorted(n for n in used if counts[key(n)] == 1)
        report = {
            "files": len(paths),
            "loaded": sum(p.name in loaded for p in paths),
            "named_reads": len(reads),
            "factions": len(factions),
            "unique_ids": len({f["id"] for f in factions}),
            "unique_names": len(counts),
            "local_matches": matches,
            "paths": {
                str(p.relative_to(ROOT)): (
                    "get_file"
                    if p.name in reads
                    else "loaded"
                    if p.name in loaded
                    else "alternate"
                )
                for p in paths
            },
        }
        return report


if __name__ == "__main__":
    data = audit()
    (ROOT / "docs/audits/DATA_PATHS_2387.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print({k: v for k, v in data.items() if k != "paths"})
