"""Run 30 real narration turns against an already-running loopback model.

From the repo root: python -m scripts.playtest_mvp_model --model-url http://127.0.0.1:1234/v1 --model-name local-model
Does not use a game server, personal saves, or cloud credentials.
"""

import argparse
import importlib
import json
import statistics
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse


def run(url, name):
    from src.ai.connector import AIConnector
    from src.core.engine import GameEngine
    from src.systems import mvp

    api = importlib.import_module("src.server.app")
    prompts = [
        "Стою у двери и слушаю шум в коридоре.",
        "Смотрю в окно. Что видно с моего места?",
        "Какие сведения доступны моей роли?",
        "Что сейчас известно о грузе?",
        "Провожу рукой по металлической двери.",
        "Как здесь пахнет после дождя?",
        "Что я вижу рядом, не покидая комнату?",
        "Какое объявление о поставке мне доступно?",
        "Оглядываюсь, не начиная никакого дела.",
        "Смотрю на часы. Опиши тишину вокруг.",
    ]

    def action(client, text):
        result = client.post("/api/action", json={"action": text})
        payload = result.get_json()
        if result.status_code != 200 or not payload or "error" in payload:
            raise RuntimeError(f"Action did not complete: {text}: {result.status_code}")
        return payload

    turns = []
    with tempfile.TemporaryDirectory(prefix="nexus-mvp-") as folder:
        paths = dict(saves_dir=str(Path(folder) / "saves"), db_dir=str(Path(folder) / "db"))
        api.engine = GameEngine(**paths)
        ai = AIConnector()
        ai.backend, ai.base_url, ai.model, ai.api_key = "lmstudio", url.rstrip("/"), name, ""
        api.engine.ai = ai
        for role in ("home", "tech", "city"):
            with api.app.test_client() as client:
                client.post("/api/character/create", json={"origin": "ORIGIN_EARTH_SLUMS"})
                game = client.post("/api/game/start", json={"name":"Аки","episode":f"mvp/{role}"})
                if game.status_code != 200 or "error" in game.get_json():
                    raise RuntimeError(f"Could not start role {role}")
                action(client, mvp.READ)
                action(client, mvp.WAIT)
                for i, prompt in enumerate(prompts):
                    if i == 5:
                        action(client, mvp.ROLES[role]["verb"])
                        assert client.post("/api/save", json={"slot_name": role}).get_json()["success"]
                        api.engine = GameEngine(**paths)
                        api.engine.ai = ai
                        assert client.post("/api/load", json={"slot_name": role}).get_json()["success"]
                    snapshot = api.engine.get_full_state()
                    before = api.engine._campaign_minute()
                    started = time.monotonic()
                    first = None
                    if i % 2:
                        response = client.post("/api/action/stream", json={"action":prompt}, buffered=False)
                        answer, done = "", None
                        try:
                            for raw in response.response:
                                for line in raw.decode().splitlines():
                                    if not line.startswith("data: "):
                                        continue
                                    data = json.loads(line[6:])
                                    if data["type"] == "token":
                                        if first is None:
                                            first = time.monotonic() - started
                                        answer += data["data"]
                                    if data["type"] == "done":
                                        done = data["data"]
                        finally:
                            response.close()
                        assert done, (role, i, "missing done")
                        new = done["game_state"]
                    else:
                        result = action(client, prompt)
                        answer, new = result["narrative"], result["game_state"]
                    elapsed = time.monotonic() - started
                    assert answer.strip() and "[STATE]" not in answer, (role, i)
                    for key in ("character", "location", "inventory_count", "active_quests"):
                        assert snapshot[key] == new[key], (role, i, key)
                    assert snapshot["mvp"]["month"] == new["mvp"]["month"]
                    assert api.engine._campaign_minute() == before + 10, (role, i, "clock")
                    turns.append(dict(role=role, turn=i + 1, streamed=bool(i % 2),
                                      seconds=round(elapsed, 2),
                                      first_token=round(first, 2) if first is not None else None,
                                      narrative=answer))
                    print(f"{role} {i + 1:02}: {elapsed:.2f} s", flush=True)
    return {
        "model": name, "turns": len(turns),
        "median_full_seconds": statistics.median(x["seconds"] for x in turns),
        "median_stream_first_seconds": statistics.median(x["first_token"] for x in turns if x["streamed"]),
        "details": turns,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-url", required=True)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    url = urlparse(args.model_url)
    if url.hostname not in ("127.0.0.1", "localhost", "::1") or url.scheme != "http":
        parser.error("Use an existing local HTTP model on loopback.")
    result = run(args.model_url, args.model_name)
    if args.output:
        # Never overwrite earlier results.
        with args.output.open("x", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({k:v for k,v in result.items() if k != "details"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
