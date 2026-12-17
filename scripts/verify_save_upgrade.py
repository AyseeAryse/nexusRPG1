"""Replay an actual older Nexus checkout's save, in isolated new folders."""
import argparse
import json
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[1]
DRIVER = r"""
import importlib, json, sys
from hashlib import sha256
from pathlib import Path
from src.core.engine import GameEngine
from src.systems import economy_audit

mode, directory = sys.argv[1:3]
work = Path(directory)
api = importlib.import_module("src.server.app")
api.engine = e = GameEngine(saves_dir=str(work/"saves"), db_dir=str(work/"db"))

def fingerprint(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",",":")).encode()
    return sha256(data).hexdigest()

def report():
    s = e.state
    audit = economy_audit.inspect(s)
    assert audit["balanced"], audit["checks"]
    ledger = s.economic_ledger
    assert s.solar_exchange and s.citylife and s.orbit
    return {
        "time": s.game_time, "hero_cash": s.character["credits"],
        "posting_count": len(ledger["entries"]),
        "postings": fingerprint(list(ledger["entries"].items())),
        "balances": fingerprint(ledger["accounts"]),
        "stock": s.solar_exchange["stock"], "orders": fingerprint(s.solar_exchange["orders"]),
        "totals": s.solar_exchange["totals"], "profile": s.economic_scale if hasattr(s, "economic_scale") else {},
    }

with api.app.test_client() as client:
    if mode == "create":
        assert client.post("/api/character/create", json={"origin":"ORIGIN_EARTH_CORP_HEIR","age":27}).status_code == 200
        e.state.id = "save-upgrade-2387-verified"
        assert "game_state" in client.post("/api/game/start", json={"name":"Проверка обновления"}).get_json()
        e._advance_time(560*1440)
        assert client.post("/api/save", json={"slot_name":"legacy-fork"}).get_json()["success"]
    else:
        assert client.post("/api/load", json={"slot_name":"legacy-fork"}).get_json()["success"]
    start = report()
    e._advance_time(30*1440)
    end = report()
    assert end["posting_count"] > start["posting_count"]
    if mode == "upgrade":
        assert client.post("/api/save", json={"slot_name":"upgraded"}).get_json()["success"]
        assert client.post("/api/load", json={"slot_name":"upgraded"}).get_json()["success"]
        assert report() == end
        assert client.post("/api/load", json={"slot_name":"legacy-fork"}).get_json()["success"]
        e._advance_time(10*1440)
        e._advance_time(20*1440)
        assert report() == end
    print("REPORT="+json.dumps({"before":start,"after":end},ensure_ascii=False))
"""


def run(root, work, mode):
    work.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("NEXUS_")}
    env.update(PYTHONPATH=str(root), PYTHON_DOTENV_DISABLED="1", AI_BACKEND="ollama",
               OLLAMA_URL="http://127.0.0.1:2", LMSTUDIO_URL="http://127.0.0.1:2/v1",
               CLOUD_API_URL="", CLOUD_API_KEY="", GAME_DATA_DIR=str(root/"game_data"/"active"),
               SAVES_DIR=str(work/"saves"), DATABASE_DIR=str(work/"db"))
    if mode == "upgrade":
        # Saved economy rules, not current profile switches, own the campaign.
        env["NEXUS_ECONOMY_PRESET"] = "solar-living-2387"
        env["NEXUS_CERES_RESERVE_RELEASE_PILOT"] = "1"
    def execute():
        proc = subprocess.run([sys.executable,"-c",DRIVER,mode,str(work)], cwd=work, env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=90)
        if proc.returncode:
            raise RuntimeError(proc.stdout[-5000:] + proc.stderr[-5000:])
        row = next(line for line in proc.stdout.splitlines() if line.startswith("REPORT="))
        return json.loads(row.split("=",1)[1])
    return execute


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_checkout", type=Path, help="Trusted older NexusRPG checkout (e.g. pinned main).")
    args = parser.parse_args()
    old = args.source_checkout.resolve()
    if old == ROOT or not (old/"src"/"core"/"engine.py").is_file():
        parser.error("Provide a different, trusted NexusRPG checkout.")
    work = Path(mkdtemp(prefix="nexus-save-upgrade-")).resolve()
    old_run = run(old, work/"reference", "create")
    new_run = run(ROOT, work/"current", "upgrade")
    original = work/"reference"/"saves"/"legacy-fork.json"
    control = old_run()
    target = work/"current"/"saves"
    target.mkdir()
    digest = original.read_bytes()
    copyfile(original, target/original.name)
    candidate = new_run()
    assert original.read_bytes() == digest == (target/original.name).read_bytes()
    for stage in ("before","after"):
        different = [k for k,v in control[stage].items() if candidate[stage][k] != v]
        if different:
            raise AssertionError(f"Mismatch {stage}: {', '.join(different)}")
    assert not candidate["after"]["profile"]
    print("Older save: stock, contracts, balances, ordered postings and time match after upgrade.")
    print("Posting count:", candidate["before"]["posting_count"], "→", candidate["after"]["posting_count"])
    print("Reload and 10+20 daily chunks match the 30-day continuation; old file unchanged.")
    print("Scratch:", work)


if __name__ == "__main__":
    main()
