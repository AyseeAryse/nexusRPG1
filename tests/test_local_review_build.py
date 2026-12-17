"""Review must be safe to launch alongside an existing game and model server."""
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from scripts.browser_origins_fixture import CHECKPOINTS, ROOT

CALL = [sys.executable, "-m", "scripts.browser_origins_fixture"]


def test_review_refuses_existing_nonempty_sandbox_without_touching_files(tmp_path):
    marker = tmp_path / "existing.json"
    marker.write_text("do not use", encoding="utf-8")
    result = subprocess.run(CALL + [str(tmp_path)], cwd=ROOT, text=True, capture_output=True, timeout=10)
    assert result.returncode == 2 and "empty scratch" in result.stderr
    assert list(tmp_path.iterdir()) == [marker] and marker.read_text(encoding="utf-8") == "do not use"


def test_review_process_ignores_model_configuration_and_existing_save_paths(tmp_path):
    regular = tmp_path / "normal-saves"
    regular.mkdir()
    marker = regular / "my_campaign.json"
    marker.write_text("private campaign marker", encoding="utf-8")
    db = tmp_path / "normal-db"
    env = {**os.environ, "SAVES_DIR": str(regular), "DATABASE_DIR": str(db),
           "GAME_DATA_DIR": str(db), "AI_BACKEND": "cloud_api",
           "CLOUD_API_URL": "http://127.0.0.1:2/private", "CLOUD_API_KEY": "fixture-sentinel"}
    inbox = Queue()
    scratch = tmp_path / "isolated-review"
    with subprocess.Popen(CALL + [str(scratch), "--port", "0"], cwd=ROOT, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace") as process:
        def lines():
            for line in process.stdout:
                inbox.put(line.strip())
            inbox.put(None)

        Thread(target=lines, daemon=True).start()
        startup = []
        try:
            while True:
                line = inbox.get(timeout=25)
                assert line is not None, "\n".join(startup)
                startup.append(line)
                if line.startswith("REVIEW_URL="):
                    url = line.split("=", 1)[1]
                    break
            assert url.startswith("http://127.0.0.1:")
            assert "fixture-sentinel" not in "\n".join(startup)

            def read(path):
                with urlopen(url + path, timeout=4) as r:
                    return json.load(r)

            manifest = read("/api/review")
            assert manifest["checkpoints"] == CHECKPOINTS
            assert manifest["separate_saves"] and not manifest["live_model"]
            assert read("/api/status")["ai"]["backend"] == "review-offline"
            assert read("/api/settings")["cloud_url"] == ""
            assert {r["slot_name"] for r in read("/api/saves")} == set(CHECKPOINTS)
            with pytest.raises(HTTPError) as rejected:
                urlopen(Request(url + "/api/settings", data=b'{"backend":"cloud_api"}',
                                headers={"Content-Type": "application/json"}), timeout=4)
            assert rejected.value.code == 409
            assert read("/api/status")["ai"]["backend"] == "review-offline"
        except Empty:
            pytest.fail("Review did not start: " + "\n".join(startup))
        finally:
            process.terminate()
            process.wait(timeout=10)
    assert marker.read_text(encoding="utf-8") == "private campaign marker"
    assert not db.exists() and (scratch / "server_errors.log").exists()
