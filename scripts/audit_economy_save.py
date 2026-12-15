#!/usr/bin/env python3
"""Offline accountant's view; never routed to GM, API or public reports."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.engine import GameState
from src.systems.economy_audit import inspect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("save", type=Path)
    args = parser.parse_args()
    raw = json.loads(args.save.read_text(encoding="utf-8"))
    result = inspect(GameState.from_dict(raw["state"]))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["balanced"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
