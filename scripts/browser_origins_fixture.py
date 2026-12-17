"""Isolated, local review server with reproducible campaign checkpoints."""
import argparse
import importlib
import os
from pathlib import Path
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINTS = {
    "qa-l01-credit-disclosure": "Луна: приёмка и погашение ссуды из накладной",
    "qa-ceres-dividend": "Магнат: выплата только за принятую руду после защиты оборотки",
    "qa-ceres-distress": "Магнат: выкуп действующего имущественного права",
    "qa-lunar-civil-review": "Военный специалист: гражданская заявка на распределение",
    "qa-lunar-recovery": "Луна: оплаченная переработка физического лома",
    "qa-production-stoppage": "Марс: простой и его наблюдаемая причина",
    "qa-mars-utility": "Марс: оплата воды, смен и энергии",
    "qa-ceres-reserve": "Церера: выдача из реального пускового запаса",
    "qa-luna-nf31-refit": "NF31: местная оснастка без новой детали Цереры",
    "qa-ceres-water-loop": "Церера: приёмка проверенной оборотной воды",
    "qa-ceres-workshop-water": "Церера: вода из накопителя очищается на деньги мастерских",
    "qa-ceres-workshop-freight": "Церера: оплаченное мастерскими сухое сырьё",
    "qa-ceres-ration-cofinance": "Церера: мастерские и оператор вместе оплачивают готовые пайки",
    "qa-ceres-nutrient-route": "Церера: оплаченная доставка смеси из Нью-Токио через Луну",
    "qa-ceres-local-food": "Церера: платная приёмка местного продовольствия",
    "qa-solar-trainee": "Стажёр: подписанная наставником портовая практика",
}


class OfflineNarrator:
    """No network methods, credentials, prompts to models or synthetic successes."""

    backend = "review-offline"
    base_url = ""
    model = "off"
    reason = "Проверочная сборка: ведущий отключён. Используйте игровые действия."

    def __init__(self, *_args, **_kwargs):
        pass

    def check_connection(self, *_args, **_kwargs):
        return {"status": "disconnected", "backend": self.backend, "hint": self.reason, "models": []}

    def list_models(self, *_args, **_kwargs):
        return []

    def generate(self, *_args, **_kwargs):
        return "[ОШИБКА] " + self.reason

    def generate_stream(self, *_args, **_kwargs):
        yield self.generate()


class Environment:
    def setenv(self, key, value):
        os.environ[key] = value

    def delenv(self, key, raising=False):
        os.environ.pop(key, None)


def build_review(scratch):
    """Dedicated process setup: isolate saves, data, logging and LLM settings."""
    os.chdir(scratch)
    os.environ.update(PYTHON_DOTENV_DISABLED="1", AI_BACKEND="review-offline",
                     OLLAMA_URL="", OLLAMA_MODEL="off", LMSTUDIO_URL="", LMSTUDIO_MODEL="off",
                     CLOUD_API_URL="", CLOUD_API_MODEL="off", CLOUD_API_KEY="",
                     AI_TEMPERATURE="0.0", AI_MAX_TOKENS="2048", AI_CONTEXT_WINDOW="8192",
                     GAME_DATA_DIR=str(ROOT / "game_data" / "active"),
                     SAVES_DIR=str(scratch / "saves"), DATABASE_DIR=str(scratch / "db"),
                     HOST="127.0.0.1", PORT="18745", DEBUG="false")
    # Imports after isolation so .env, launcher paths and relative logging cannot
    # select the regular game's files. The connector is disabled in this process.
    from src.core import engine as core
    from src.ai import connector
    from src.systems import academic, agroluna_local, citylife, economic_scale, lunar_recovery, mars_water_recovery, solar_exchange, solar_restart
    from tests.test_academic import choose
    from tests.test_agroluna_local import prepare as prepare_refit
    from tests.test_freight_watch import get_order
    from tests.test_magnate_concession import prepare, prepare_distribution
    from tests.test_lunar_service_review import prepare as prepare_review
    from tests.test_lunar_recovery import scenario as prepare_recovery
    from tests.test_ceres_local_food import setup_liners as prepare_food
    from tests.test_ceres_nutrient_corridor import review_corridor
    from tests.test_ceres_water_loop import review_water
    from tests.test_ceres_ration_cofinance import review_cofinance
    from tests.test_ceres_workshop_freight import review_freight
    from tests.test_ceres_workshop_water import review_workshop_water
    from src.systems import ceres_nutrients
    from tests.test_corridor_credit_custody import prepare_freight_disclosure
    from tests.test_ceres_reserve_release import prepare as prepare_release
    from tests.test_economic_scale import standard
    from tests.test_solar_exchange import local, step
    from flask import jsonify, request

    core.AIConnector = connector.AIConnector = OfflineNarrator
    api = importlib.import_module("src.server.app")
    os.environ[economic_scale.PROFILE_ENV] = economic_scale.LIVING_PROFILE
    os.environ["NEXUS_MARS_PREVENTIVE_SERVICE_PILOT"] = "0"
    os.environ[mars_water_recovery.SETTLEMENT_FLAG] = "0"
    os.environ[lunar_recovery.FLAG] = "0"
    os.environ[solar_restart.RELIEF_FLAG] = "0"
    os.environ[agroluna_local.FLAG] = "0"
    os.environ["NEXUS_CERES_LOCAL_FOOD_PILOT"] = "0"
    os.environ["NEXUS_CERES_RETURN_LINERS_PILOT"] = "0"
    os.environ["NEXUS_CERES_NUTRIENT_CORRIDOR_PILOT"] = "0"
    os.environ["NEXUS_CERES_WATER_LOOP_PILOT"] = "0"
    os.environ["NEXUS_CERES_RATION_COFINANCE_PILOT"] = "0"
    os.environ["NEXUS_CERES_WORKSHOP_FREIGHT_PILOT"] = "0"
    os.environ["NEXUS_CERES_WORKSHOP_WATER_PILOT"] = "0"
    paths = dict(saves_dir=str(scratch / "saves"), db_dir=str(scratch / "db"),
                 economy_profile=True)
    api.app.config["NEXUS_REVIEW_MODE"] = True

    @api.app.get("/api/review")
    def review_manifest():
        return jsonify({"mode": "local-review", "live_model": False, "separate_saves": True,
                        "profile": economic_scale.LIVING_PROFILE, "checkpoints": CHECKPOINTS})

    @api.app.before_request
    def keep_review_offline():
        if request.path == "/api/settings" and request.method == "POST":
            return jsonify({"error": OfflineNarrator.reason}), 409

    api.engine = core.GameEngine(**paths)
    with api.app.test_client() as client:
        _, _, engine, *_ = prepare((api, client, None, paths), Environment(), "ORIGIN_EARTH_TECH_MOGUL")
        assert engine.save_game("qa-ceres-distress")["success"]
        _, _, engine, *_ = prepare_distribution((api, client, None, paths), Environment())
        assert engine.save_game("qa-ceres-dividend")["success"]
        engine, _ = prepare_review((api, client, None, paths), Environment())
        assert engine.save_game("qa-lunar-civil-review")["success"]
        os.environ.pop(economic_scale.PROFILE_ENV,None)
        api.engine = core.GameEngine(**{**paths,"economy_profile":False})
        engine, _ = prepare_freight_disclosure((api, client, None, paths))
        assert engine.save_game("qa-l01-credit-disclosure")["success"]
        os.environ[economic_scale.PROFILE_ENV] = economic_scale.LIVING_PROFILE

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
        ctx = (api, client, None, paths)
        _, _, s, accepted = get_order(ctx)
        engine = api.engine
        s.character.update(specialization="SPEC_STUDENT", age=21)
        assert academic.start(s, engine.streets, engine.kb.get_file(citylife.FILE), engine._campaign_minute())
        for op in ("archive", "read", "return", "submit", "wait", "observatory", "practical"):
            choose(ctx, op)
        day = s.solar_exchange["last_day"]
        step(engine, accepted["due"] - day)
        local(engine, "farm")
        assert engine.save_game("qa-solar-trainee")["success"]
        os.environ[agroluna_local.FLAG] = "1"
        prepare_refit(ctx)
        engine = api.engine
        step(engine, 149)
        assert engine.save_game("qa-luna-nf31-refit")["success"]
        os.environ[agroluna_local.FLAG] = "0"
        prepare_food(ctx, Environment())
        engine = api.engine
        step(engine, 989)
        assert engine.save_game("qa-ceres-local-food")["success"]
        os.environ["NEXUS_CERES_LOCAL_FOOD_PILOT"] = "0"
        os.environ["NEXUS_CERES_RETURN_LINERS_PILOT"] = "0"
        os.environ.pop(economic_scale.PROFILE_ENV, None)
        _, _, s = review_corridor(ctx, Environment())
        os.environ[economic_scale.PROFILE_ENV] = economic_scale.LIVING_PROFILE
        engine = api.engine
        trade = s.solar_exchange
        for _ in range(240):
            cargo = trade["ceres_nutrient_corridor"]["order"]
            if cargo and cargo["phase"] == "belt":
                break
            step(engine,5)
        assert cargo and cargo["phase"] == "belt"
        turn = cargo["due"] * 1440 + 480
        engine._advance_time(turn - engine._campaign_minute() - 1440)
        assert engine.save_game("qa-ceres-nutrient-route")["success"]
        os.environ["NEXUS_CERES_NUTRIENT_CORRIDOR_PILOT"] = "0"
        os.environ["NEXUS_CERES_LOCAL_FOOD_PILOT"] = "0"
        os.environ.pop(economic_scale.PROFILE_ENV,None)
        _, _, s = review_water(ctx,Environment())
        os.environ[economic_scale.PROFILE_ENV] = economic_scale.LIVING_PROFILE
        engine=api.engine
        loop=s.solar_exchange["ceres_water_loop"]
        for _ in range(80):
            if loop["pending"]:
                break
            step(engine,30)
        assert loop["pending"] and not loop["accepted"]
        turn=loop["pending"]["due"]*1440+480
        engine._advance_time(turn-engine._campaign_minute()-1440)
        assert engine.save_game("qa-ceres-water-loop")["success"]
        for flag in ("WATER_LOOP","RETURN_LINERS","LOCAL_FOOD"):
            os.environ[f"NEXUS_CERES_{flag}_PILOT"]="0"
        os.environ.pop(economic_scale.PROFILE_ENV,None)
        review_cofinance(ctx,Environment())
        assert api.engine.save_game("qa-ceres-ration-cofinance")["success"]
        os.environ[economic_scale.PROFILE_ENV] = economic_scale.LIVING_PROFILE
        for flag in ("WATER_LOOP","RETURN_LINERS","LOCAL_FOOD","RATION_COFINANCE"):
            os.environ[f"NEXUS_CERES_{flag}_PILOT"]="0"
        os.environ.pop(economic_scale.PROFILE_ENV,None)
        _, _, s = review_freight(ctx, Environment())
        engine = api.engine
        trade = s.solar_exchange
        day = trade["last_day"]
        ceres_nutrients.after_terminal(s, day, {"day":day,"filter_points":0,"food_points":0,"capacity":1})
        book = trade[ceres_nutrients.KEY]
        assert book["order"] and book["order"]["workshop"]
        for _ in range(200):
            cargo = book["order"]
            if cargo and cargo["phase"] == "belt":
                break
            step(engine,5)
        assert cargo and cargo["phase"] == "belt"
        turn=cargo["due"]*1440+480
        engine._advance_time(turn-engine._campaign_minute()-1440)
        assert engine.save_game("qa-ceres-workshop-freight")["success"]
        os.environ[economic_scale.PROFILE_ENV] = economic_scale.LIVING_PROFILE
        for flag in ("WATER_LOOP","RETURN_LINERS","LOCAL_FOOD","RATION_COFINANCE","WORKSHOP_FREIGHT","NUTRIENT_CORRIDOR"):
            os.environ[f"NEXUS_CERES_{flag}_PILOT"]="0"
        os.environ.pop(economic_scale.PROFILE_ENV,None)
        _, _, s = review_workshop_water(ctx, Environment())
        engine = api.engine
        state = s.solar_exchange["ceres_water_loop"]
        turn = state["pending"]["due"]*1440+480
        engine._advance_time(turn-engine._campaign_minute()-1440)
        assert engine.save_game("qa-ceres-workshop-water")["success"]
        os.environ[economic_scale.PROFILE_ENV] = economic_scale.LIVING_PROFILE
        for flag in ("WATER_LOOP","RETURN_LINERS","LOCAL_FOOD","RATION_COFINANCE","WORKSHOP_FREIGHT","WORKSHOP_WATER","NUTRIENT_CORRIDOR"):
            os.environ[f"NEXUS_CERES_{flag}_PILOT"]="0"
    api.engine = core.GameEngine(**paths)
    return api.app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path, nargs="?", help="Optional empty folder, never the normal saves directory.")
    parser.add_argument("--port", type=int, help="Loopback port; 0 chooses an available port.")
    args = parser.parse_args()
    if args.port is not None and not 0 <= args.port <= 65535:
        parser.error("Port must be between 0 and 65535.")
    if args.scratch is None:
        scratch = Path(mkdtemp(prefix="nexus-2387-review-")).resolve()
    else:
        scratch = args.scratch.expanduser().resolve()
        if scratch in {ROOT, ROOT / "saves", ROOT / "database", ROOT / "config_data"}:
            parser.error("The sandbox is not a regular game directory.")
        scratch.mkdir(parents=True, exist_ok=True)
        if any(scratch.iterdir()):
            parser.error("Use an empty scratch directory; this fixture never mixes campaigns.")
    port = args.port if args.port is not None else (18745 if args.scratch else 0)
    from werkzeug.serving import make_server
    app = build_review(scratch)
    with make_server("127.0.0.1", port, app, threaded=True) as server:
        print(f"REVIEW_URL=http://127.0.0.1:{server.server_port}", flush=True)
        print(f"REVIEW_DATA={scratch}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
