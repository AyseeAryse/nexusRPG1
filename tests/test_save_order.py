"""The menu lists the last actual save, not the highest campaign ID."""
import json
from pathlib import Path

from tests.test_corridor import game  # noqa: F401


def test_save_picker_orders_real_save_dates_before_unparseable_legacy(game):
    _, client, _, paths = game
    root = Path(paths["saves_dir"])
    entries = [
        ("save_zz_1700000000", "2026-12-15T21:05:00"),
        ("save_aa_1800000000", "2026-12-16T01:05:00"),
        ("save_old_copy", "not-known"),
    ]
    for slot, date in entries:
        (root / f"{slot}.json").write_text(json.dumps({"slot_name": slot, "save_time": date}))
    visible = client.get("/api/saves").get_json()
    assert [r["slot_name"] for r in visible] == [entries[i][0] for i in (1, 0, 2)]
