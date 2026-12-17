"""Local-only browser QA fixture; never points at the player's saves."""
import argparse
import importlib
import os
from pathlib import Path

from src.core.engine import GameEngine
from src.systems import economic_scale
from tests.test_magnate_concession import prepare
from tests.test_lunar_service_review import prepare as prepare_review
from tests.test_lunar_recovery import scenario as prepare_recovery
from tests.test_ceres_reserve_release import prepare as prepare_release
from src.systems import lunar_recovery, mars_water_recovery, solar_exchange, solar_restart
from tests.test_economic_scale import standard
from tests.test_solar_exchange import local, step


class Environment:
    def setenv(self, key, value):
        os.environ[key] = value

    def delenv(self, key, raising=False):
        os.environ.pop(key, None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scratch", type=Path, help="An unused directory dedicated to this test.")
    parser.add_argument("--port", type=int, default=18745)
    args = parser.parse_args()
    args.scratch.mkdir(parents=True, exist_ok=True)
    if any(args.scratch.iterdir()):
        parser.error("Use an empty scratch directory; this fixture never mixes campaigns.")
    api = importlib.import_module("src.server.app")
    os.environ[economic_scale.PROFILE_ENV] = economic_scale.LIVING_PROFILE
    # Model narration is deliberately outside this deterministic regression.
    os.environ.update(AI_BACKEND="ollama", OLLAMA_URL="http://127.0.0.1:18746",
                      LMSTUDIO_URL="http://127.0.0.1:18747")
    paths = dict(saves_dir=str(args.scratch / "saves"), db_dir=str(args.scratch / "db"),
                 economy_profile=True)
    api.engine = GameEngine(**paths)
    with api.app.test_client() as client:
        _, _, engine, *_ = prepare((api, client, None, paths), Environment(), "ORIGIN_EARTH_TECH_MOGUL")
        assert engine.save_game("qa-ceres-distress")["success"]
        engine, _ = prepare_review((api, client, None, paths), Environment())
        assert engine.save_game("qa-lunar-civil-review")["success"]
        engine, _, day = prepare_recovery((api, client, None, paths), Environment())
        engine._advance_time(solar_exchange.moment(day)-engine._campaign_minute())
        assert engine.save_game("qa-lunar-recovery")["success"]
        os.environ.pop(lunar_recovery.FLAG, None)
        _, _, s, _ = standard((api, client, None, paths))
        engine = api.engine
        market = s.solar_exchange
        for item in ("mars_parts", "mars_food"):
            market["stock"][item] = market["opening"][item] = 0
        market["cfg"]["closures"] = [[route, 0, 900] for route in market["cfg"]["route_capacity"]]
        step(engine, 120)
        local(engine, "farm")
        assert engine.save_game("qa-production-stoppage")["success"]
        os.environ[mars_water_recovery.SETTLEMENT_FLAG] = "1"
        standard((api, client, None, paths))
        engine = api.engine
        step(engine, 120)
        local(engine, "farm")
        assert engine.save_game("qa-mars-utility")["success"]
        os.environ.pop(mars_water_recovery.SETTLEMENT_FLAG, None)
        os.environ[solar_restart.RELIEF_FLAG] = "1"
        engine, _ = prepare_release((api, client, None, paths))
        step(engine, 239)
        assert engine.save_game("qa-ceres-reserve")["success"]
        os.environ.pop(solar_restart.RELIEF_FLAG, None)
    api.engine = GameEngine(**paths)
    api.app.run(host="127.0.0.1", port=args.port, use_reloader=False)


if __name__ == "__main__":
    main()
