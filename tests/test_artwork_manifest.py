import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "static" / "artwork"


def test_illustrations_resolve_to_canon_and_webp():
    canon = json.loads((ROOT / "game_data/active/world/corridor_2387.json").read_text(encoding="utf-8"))
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == 1
    assert set(manifest["locations"]) == set(canon["rooms"]) | set(canon["outposts"])
    assert set(manifest["npcs"]) == set(canon["people"])
    assert set(manifest["heroes"]) == set(canon["roles"])
    paths = []
    for group in ("locations", "npcs", "heroes"):
        for identity, cards in manifest[group].items():
            assert cards and cards[0]["variant"] == "default"
            if group == "heroes":
                assert all(re.fullmatch(rf"{identity}-[1-6]", card["id"]) for card in cards)
            for card in cards:
                src = card["src"]
                assert re.fullmatch(rf"{group}/[a-z0-9_\-]+\.webp", src)
                assert card["alt"].strip()
                data = (ASSETS / src).read_bytes()
                assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
                paths.append(src)
    assert len(paths) == len(set(paths)) >= 100
    assert {p.relative_to(ASSETS).as_posix() for p in ASSETS.rglob("*.webp")} == set(paths)


def test_artwork_is_served_by_game():
    from src.server.app import app

    client = app.test_client()
    response = client.get("/static/artwork/manifest.json")
    assert response.status_code == 200
    catalog = response.get_json()
    for family in ("locations", "npcs", "heroes"):
        for variants in catalog[family].values():
            for card in variants:
                response = client.get(f"/static/artwork/{card['src']}")
                assert response.status_code == 200 and response.mimetype == "image/webp"
