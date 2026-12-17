"""
AI RPG Server - Flask web application.
"""
import json
import os
import random
from pathlib import Path
from threading import Lock
from flask import Flask, render_template, request, jsonify, Response, g
from src.core.engine import AIResponseError, GameEngine
from src.world.location import merge_location, planet_arrival
from src.systems import ceres_company_accounts, civic_shift, civil_role, economic_scale, public_accounts
from src.systems.game_systems import (QuestTracker, FactionSystem, PsychologySystem,
                                      PerkSystem, LevelUpSystem, CraftingSystem,
                                      LocationEvents)
from src import config
from src.systems import corridor, mvp, supply, ghetto, households, lunar_filters, lunar_service_review, market_network, solar_exchange, freight_watch, restart_council, garden_docket, ceres_treasury
from src.systems.district_factions import local_context, shop_offer

PROJECT_ROOT = Path(__file__).resolve().parents[2]
app = Flask(
    __name__,
    template_folder=str(PROJECT_ROOT / "templates"),
    static_folder=str(PROJECT_ROOT / "static"),
)

import logging, traceback
logging.basicConfig(filename="server_errors.log", level=logging.ERROR,
                    format="%(asctime)s %(levelname)s %(message)s")

@app.errorhandler(Exception)
def handle_exception(e):
    """Global error handler — catch all unhandled exceptions."""
    tb = traceback.format_exc()
    logging.error(f"Unhandled exception: {e}\n{tb}")
    # Return JSON for API routes, HTML for pages
    if request.path.startswith("/api/"):
        return jsonify({"error": "Внутренняя ошибка сервера"}), 500
    return "<h1>500 Internal Server Error</h1>", 500

@app.errorhandler(404)
def handle_404(e):
    if request.path.startswith("/api/"):
        return jsonify({"error": f"Маршрут не найден: {request.path}"}), 404
    return render_template("index.html")

@app.errorhandler(405)
def handle_405(e):
    return jsonify({"error": f"Метод {request.method} не разрешён для {request.path}"}), 405

engine: GameEngine = None
game_lock = Lock()


@app.before_request
def lock_game():
    if request.path.startswith("/api/"):
        if not game_lock.acquire(blocking=False):
            return jsonify({"error": "Предыдущий ход ещё обрабатывается. Повтори запрос чуть позже."}), 409
        g.game_locked = True


@app.after_request
def keep_lock_for_stream(response):
    # The request context ends before the response body is sent.
    if not response.is_streamed or not g.pop("game_locked", False):
        return response
    held = True

    def release():
        nonlocal held
        if held:
            held = False
            game_lock.release()

    def finish(iterator):
        try:
            yield from iterator
        finally:
            release()

    response.response = finish(response.response)
    response.call_on_close(release)
    return response


@app.teardown_request
def unlock_game(_error):
    if g.pop("game_locked", False):
        game_lock.release()

def init_engine():
    global engine
    engine = GameEngine()
    return engine

# ---- Pages ----
@app.route("/")
def index():
    return render_template("index.html")

# ---- API: Status & Settings ----
@app.route("/health")
def health():
    """Liveness probe: no AI/backend connections required."""
    return jsonify({"status": "ok"})


@app.route("/api/status")
def api_status():
    ai_status = engine.ai.check_connection()
    ai_status["current_model"] = engine.ai.model  # выбранная модель
    if ai_status.get("status") == "ok" and engine.ai.backend in ("ollama", "lmstudio"):
        models = ai_status.get("models") or []
        if engine.ai.model not in models:
            ai_status.update(status="disconnected", hint=(
                "Сервер запущен, но выбранной модели нет. Открой настройки и выбери установленную модель."
                if models else "Сервер запущен, но не видит ни одной модели."
            ))
    return jsonify({
        "ai": ai_status,
        "game_files": len(engine.kb.files),
        "saves": len(engine.list_saves()),
    })

@app.route("/api/models/auto", methods=["POST"])
def api_auto_model():
    """Discover default local services without downloads or external requests."""
    from src.ai.connector import AIConnector
    current = engine.ai
    defaults = {
        "ollama": "http://127.0.0.1:11434",
        "lmstudio": "http://127.0.0.1:1234/v1",
    }
    known = set(defaults.values()) | {x.replace("127.0.0.1", "localhost") for x in defaults.values()}
    if current.backend not in defaults or current.base_url.rstrip("/") not in known:
        return jsonify({"configured": False, "reason": "custom"})
    for backend in (current.backend, *[x for x in defaults if x != current.backend]):
        candidate = AIConnector()
        candidate.backend, candidate.base_url, candidate.api_key = backend, defaults[backend], ""
        models = [x for x in candidate.list_models(timeout=1) if x and "embed" not in x.lower()]
        if not models:
            continue
        candidate.model = current.model if current.backend == backend and current.model in models else models[0]
        engine.ai = candidate
        config.AI_BACKEND = backend
        if backend == "ollama":
            config.OLLAMA_MODEL, config.OLLAMA_BASE_URL = candidate.model, candidate.base_url
        else:
            config.LMSTUDIO_MODEL, config.LMSTUDIO_BASE_URL = candidate.model, candidate.base_url
        return jsonify({"configured": True, "backend": backend, "model": candidate.model})
    return jsonify({"configured": False, "reason": "no_models"})


@app.route("/api/mvp/options", methods=["POST"])
def api_mvp_options():
    """The narrator can order legal choices, not invent or execute them."""
    view = mvp.view(engine)
    if not view or not view["actions"]:
        return jsonify({"options": [], "source": "game"})
    items = view["actions"]
    ids = list(range(len(items)))[:3]
    source = "game"
    # Cap the probe so an offline companion cannot block the game for a full turn.
    if engine.ai.check_connection().get("status") == "ok":
        try:
            raw = engine.ai.generate(
                system_prompt="Выбери до трёх полезных действий из списка. Ответь только JSON-массивом индексов с нуля.",
                messages=[{"role": "user", "content": view["note"] + "\n" + json.dumps([x["title"] for x in items], ensure_ascii=False)}],
                max_tokens=22, temperature=0.1, timeout=8,
            )
            order = json.loads(raw)
            if isinstance(order, list) and order and all(type(i) is int and 0 <= i < len(items) for i in order):
                ids = list(dict.fromkeys(order + ids))[:3]
                source = "ai"
        except (TypeError, ValueError):
            pass
    return jsonify({"options": [items[i] for i in ids], "source": source})


@app.route("/api/models")
def api_models():
    """Preview a default local backend without committing settings."""
    backend = request.args.get("backend")
    if backend in ("ollama", "lmstudio"):
        from src.ai.connector import AIConnector
        candidate = AIConnector()
        candidate.backend = backend
        default = config.OLLAMA_BASE_URL if backend == "ollama" else config.LMSTUDIO_BASE_URL
        requested = request.args.get("url", "").strip()
        # Preview is limited to the configured URL or the common local addresses.
        local = {"http://127.0.0.1:11434", "http://localhost:11434",
                 "http://127.0.0.1:1234/v1", "http://localhost:1234/v1"}
        candidate.base_url = requested.rstrip("/") if requested.rstrip("/") in local else default
        current = config.OLLAMA_MODEL if backend == "ollama" else config.LMSTUDIO_MODEL
        return jsonify({"models": candidate.list_models(timeout=2), "current": current, "backend": backend})
    return jsonify({"models": engine.ai.list_models(), "current": engine.ai.model, "backend": engine.ai.backend})


@app.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    if request.method == "GET":
        return jsonify({
            "backend": config.AI_BACKEND,
            "ollama_url": config.OLLAMA_BASE_URL,
            "ollama_model": config.OLLAMA_MODEL,
            "lmstudio_url": config.LMSTUDIO_BASE_URL,
            "lmstudio_model": config.LMSTUDIO_MODEL,
            "cloud_url": getattr(config, 'CLOUD_API_URL', ''),
            "cloud_model": getattr(config, 'CLOUD_API_MODEL', ''),
            "temperature": config.AI_TEMPERATURE,
            "max_tokens": config.AI_MAX_TOKENS,
        })

    data = request.json
    if "backend" in data:
        config.AI_BACKEND = data["backend"]
    if "model" in data and data["model"]:
        if config.AI_BACKEND == "ollama":
            config.OLLAMA_MODEL = data["model"]
        elif config.AI_BACKEND == "cloud_api":
            config.CLOUD_API_MODEL = data["model"]
        else:
            config.LMSTUDIO_MODEL = data["model"]
    if "ollama_url" in data:
        config.OLLAMA_BASE_URL = data["ollama_url"]
    if "lmstudio_url" in data:
        config.LMSTUDIO_BASE_URL = data["lmstudio_url"]
    if "cloud_url" in data and data["cloud_url"]:
        config.CLOUD_API_URL = data["cloud_url"]
    if "cloud_key" in data and data["cloud_key"]:
        config.CLOUD_API_KEY = data["cloud_key"]
    if "temperature" in data:
        config.AI_TEMPERATURE = float(data["temperature"])
    if "max_tokens" in data:
        config.AI_MAX_TOKENS = int(data["max_tokens"])

    from src.ai.connector import AIConnector
    engine.ai = AIConnector()
    return jsonify({"status": "ok"})

# ---- API: Character Creation ----
@app.route("/api/presets")
def api_presets():
    return jsonify(engine.get_presets())

@app.route("/api/creation-data")
def api_creation_data():
    """Return all data needed for enhanced character creation."""
    return jsonify(engine.get_creation_data())

@app.route("/api/character/create", methods=["POST"])
def api_create_character():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Данные персонажа должны быть объектом JSON."}), 400
    preset_id = data.get("preset_id")
    if preset_id and preset_id != "custom":
        result = engine.create_character_from_preset(preset_id)
    else:
        result = engine.create_custom_character(data)
    if "error" in result:
        return jsonify(result), 400
    engine.state.phase = "character_creation"
    return jsonify(result)

@app.route("/api/game/start", methods=["POST"])
def api_start_game():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Данные новой игры должны быть объектом JSON."}), 400
    name = data.get("name", "Путник")
    if not isinstance(name, str) or not name.strip():
        return jsonify({"error": "Укажи имя персонажа."}), 400
    result = engine.start_game(name.strip(), episode=data.get("episode"))
    if "error" in result:
        return jsonify(result), 400
    return jsonify(result)

# ---- API: Gameplay ----
def _requested_action():
    data = request.get_json(silent=True)
    action = data.get("action") if isinstance(data, dict) else None
    return action if isinstance(action, str) and action.strip() else None


def _outdated_episode_turn():
    revision = request.get_json().get("corridor_revision")
    if revision is not None and (not engine.state.corridor or revision != engine.state.corridor["revision"]):
        return True
    expected = request.get_json().get("episode_stage")
    if expected is None:
        return False
    progress = engine.state.critical_shipment
    if not progress or progress["stage"] != expected:
        return True
    if "opened_minute" in progress:
        view = engine._critical_shipment_view()
        return not view or _requested_action().strip() not in view["actions"] or engine.combat_engine.in_combat
    return False


@app.route("/api/action", methods=["POST"])
def api_action():
    action = _requested_action()
    if not action:
        return jsonify({"error": "Действие не указано"}), 400
    if _outdated_episode_turn():
        return jsonify({"error": "Состояние эпизода уже изменилось.", "game_state": engine.get_full_state()}), 409
    result = engine.process_player_action(action)
    return jsonify(result)

@app.route("/api/action/stream", methods=["POST"])
def api_action_stream():
    action = _requested_action()
    if not action:
        return jsonify({"error": "Действие не указано"}), 400
    if _outdated_episode_turn():
        return jsonify({"error": "Состояние эпизода уже изменилось.", "game_state": engine.get_full_state()}), 409

    game = engine
    checkpoint = game.capture_turn()

    def rollback():
        nonlocal checkpoint
        if checkpoint is not None:
            game.restore_turn(checkpoint)
            checkpoint = None

    try:
        prepared = game._prepare_player_action(action)
        if "immediate" in prepared:
            return jsonify(prepared["immediate"])
        dice = prepared["mechanical_result"]
        mechanical = prepared["mech_action_result"]
        subsystem = prepared["subsystem_result"]
        system_prompt = game._build_system_prompt(action, dice, mechanical, subsystem)
    except Exception:
        rollback()
        raise

    def event(kind, data):
        return f"data: {json.dumps({'type': kind, 'data': data}, ensure_ascii=False)}\n\n"

    def generate():
        nonlocal checkpoint
        try:
            tokens = []
            # Hide legacy blocks even when the marker crosses stream chunks.
            pending = ""
            marker = "[STATE]"
            hidden = False
            mvp_narration = mvp.state_for(game.state) is not None
            for token in game.ai.generate_stream(
                system_prompt=system_prompt,
                messages=game.state.conversation_history[-(4 if mvp_narration else 10):],
                **({"max_tokens": 96} if mvp_narration else {}),
            ):
                if token.startswith("[ОШИБКА"):
                    raise AIResponseError("Ведущий прервал ответ. Ход отменён, его можно повторить.")
                tokens.append(token)
                if hidden:
                    continue
                pending += token
                if marker in pending:
                    pending = pending.partition(marker)[0]
                    hidden = True
                cut = len(pending)
                if not hidden:
                    for size in range(1, len(marker)):
                        if pending.endswith(marker[:size]):
                            cut -= size
                            break
                if cut:
                    yield event("token", pending[:cut])
                pending = pending[cut:]
            if pending:
                yield event("token", pending)

            parsed, finalized = game.resolve_ai_turn(action, "".join(tokens))
            world = game.state.world_context
            effects = [("dice", dice), ("mechanical", mechanical), ("subsystem", subsystem)]
            if world.get("news") or world.get("rumors") or world.get("economic_event"):
                effects.append(("world_event", world))
            messages = [event(kind, data) for kind, data in effects if data]
            messages.append(event("done", {
                "game_state": game.get_full_state(),
                "state_changes": parsed.get("state_changes", {}),
                "defeat": finalized["defeat"],
                "level_up": finalized["level_up"],
                "rep_changes": world.get("rep_changes", ""),
                "new_quest": world.get("new_quest"),
                "chain_offer": world.get("chain_offer"),
                "mechanical_action": mechanical,
                "subsystem": subsystem,
                "property_income": prepared["income_result"],
            }))
            checkpoint = None
            yield from messages
        except AIResponseError as exc:
            rollback()
            yield event("error", {"error": str(exc)})
        except Exception:
            rollback()
            logging.exception("Failed to complete a streamed game turn")
            yield event("error", {"error": "Не удалось завершить ход. Его можно повторить."})
        finally:
            rollback()

    response = Response(
        generate(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
    response.call_on_close(rollback)
    return response

@app.route("/api/state")
def api_state():
    return jsonify(engine.get_full_state())

@app.route("/api/inventory")
def api_inventory():
    return jsonify(engine.get_inventory())

@app.route("/api/quests")
def api_quests():
    return jsonify(engine.get_quests())

# ---- API: Save / Load ----
@app.route("/api/saves")
def api_list_saves():
    return jsonify(engine.list_saves())

@app.route("/api/save", methods=["POST"])
def api_save():
    data = request.json
    result = engine.save_game(data.get("slot_name"))
    return jsonify(result)

@app.route("/api/load", methods=["POST"])
def api_load():
    data = request.json
    slot_name = data.get("slot_name")
    if not slot_name:
        return jsonify({"error": "Имя сохранения не указано"}), 400
    result = engine.load_game(slot_name)
    return jsonify(result)

@app.route("/api/save/delete", methods=["POST"])
def api_delete_save():
    data = request.json
    return jsonify(engine.delete_save(data.get("slot_name")))

# ---- API: Shop & Economy ----
@app.route("/api/shop")
def api_shop():
    if ghetto.active(engine.state):
        return jsonify({"error":"В этой главе нет открытой торговли."}), 403
    if mvp.state_for(engine.state):
        return jsonify({"items": [], "error": "Торговля доступна у местных продавцов."}), 403
    return jsonify(shop_offer(engine))


@app.route("/api/shop/buy", methods=["POST"])
def api_shop_buy():
    """Buy an item from the shop."""
    if ghetto.active(engine.state):
        return jsonify({"error":"В этой главе нет открытой торговли."}), 403
    data = request.json
    item_id = data.get("item_id", "")
    if mvp.state_for(engine.state):
        result, status = mvp.purchase(engine, item_id, data.get("quote"))
        return jsonify(result), status
    items = shop_offer(engine)["items"]
    item = next((i for i in items if i["id"] == item_id), None)
    if not item:
        return jsonify({"error": "Предмет не найден или недоступен"}), 404
    credits = engine.state.character.get("credits", 0)
    if "quote" in data and data["quote"] != item["price"]:
        return jsonify({"error": "Цена изменилась. Обнови витрину."}), 409
    if credits < item["price"]:
        return jsonify({"error": f"Недостаточно кредитов. Нужно: ₡{item['price']:,}, у вас: ₡{credits:,}"}), 400
    settled = solar_exchange.sale(engine.state, item, engine._campaign_minute())
    if not settled and not supply.sale(engine.state, item, engine._campaign_minute()):
        engine.state.character["credits"] = credits - item["price"]
    engine.state.inventory.append({
        "id": item["id"], "name": item["name"], "qty": 1,
        "type": item["category"], "stats": item["stats"],
        "rarity": item["rarity"],
    })
    return jsonify({
        "success": True,
        "game_state": engine.get_full_state(),
        "message": f"Куплено: {item['name']} за ₡{item['price']:,}",
        "credits": engine.state.character["credits"],
        "item": item,
    })

@app.route("/api/shop/sell", methods=["POST"])
def api_shop_sell():
    """Sell an item from inventory (50% of base price)."""
    if ghetto.active(engine.state):
        return jsonify({"error":"В этой главе нет открытой торговли."}), 403
    data = request.json
    if mvp.state_for(engine.state):
        return jsonify({"error": "Скупка в этом плейтесте недоступна."}), 403
    inv_index = data.get("index", -1)
    if inv_index < 0 or inv_index >= len(engine.state.inventory):
        return jsonify({"error": "Предмет не найден в инвентаре"}), 404
    item = engine.state.inventory[inv_index]
    if civil_role.personal_document(item):
        return jsonify({"error": civil_role.CUSTODY_MESSAGE}), 400
    if item.get("id") in solar_exchange.MANAGED_ITEMS or economic_scale.no_buyback(engine.state,item.get("id")):
        return jsonify({"error": "Товары из распределительного резерва не выкупают обратно."}), 400
    # Find base price
    from src.world.simulation import BASE_SHOP_ITEMS
    base_price = 0
    for cat, items in BASE_SHOP_ITEMS.items():
        for bi in items:
            if bi["id"] == item.get("id", ""):
                base_price = bi["base_price"]
                break
    sell_price = max(100, int(base_price * 0.5 * engine.state.world_sim.price_modifier))
    engine.state.character["credits"] = engine.state.character.get("credits", 0) + sell_price
    removed = engine.state.inventory.pop(inv_index)
    return jsonify({
        "success": True,
        "message": f"Продано: {removed['name']} за ₡{sell_price:,}",
        "credits": engine.state.character["credits"],
    })

# ═══════════════════════════════════════════════════
# IMPLANT INSTALLATION SYSTEM
# ═══════════════════════════════════════════════════

# Structured skill bonuses for all implants (parsed from stats text)
IMPLANT_SKILL_MAP = {
    "I_NEURO_BASIC":  {"skill_bonuses": {"hacking": 1}, "humanity_cost": 2, "surgery_dc": 8},
    "I_OPTICS":       {"skill_bonuses": {"education": 1}, "humanity_cost": 3, "surgery_dc": 10},
    "I_ARM_CYBER":    {"skill_bonuses": {"combat": 1}, "attr_bonuses": {"strength": 2}, "humanity_cost": 5, "surgery_dc": 12},
    "I_REFLEX_BOOST": {"skill_bonuses": {}, "attr_bonuses": {"reflexes": 1}, "humanity_cost": 4, "surgery_dc": 14},
    "I_NANOBLOOD":    {"skill_bonuses": {}, "hp_regen": 2, "humanity_cost": 6, "surgery_dc": 15},
    "I_NEURO_ADV":    {"skill_bonuses": {"hacking": 2, "technology": 1}, "humanity_cost": 4, "surgery_dc": 12},
    "I_LEGS_CYBER":   {"skill_bonuses": {"stealth": 1}, "attr_bonuses": {"dexterity": 2}, "humanity_cost": 5, "surgery_dc": 13},
    "I_SKIN_ARMOR":   {"skill_bonuses": {}, "defense_bonus": 4, "humanity_cost": 7, "surgery_dc": 16},
    "I_LUNG_FILTER":  {"skill_bonuses": {"survival": 1}, "attr_bonuses": {"endurance": 1}, "humanity_cost": 3, "surgery_dc": 10},
    "I_BONE_LACING":  {"skill_bonuses": {}, "attr_bonuses": {"strength": 1, "endurance": 1}, "hp_bonus": 15, "humanity_cost": 8, "surgery_dc": 16},
    "I_EMOTION_CHIP": {"skill_bonuses": {"diplomacy": 2}, "attr_bonuses": {"willpower": -1}, "humanity_cost": 4, "surgery_dc": 14},
    "I_COMBAT_CHIP":  {"skill_bonuses": {"combat": 2}, "attr_bonuses": {"reflexes": 1}, "humanity_cost": 5, "surgery_dc": 14},
    "I_MEMORY_BANK":  {"skill_bonuses": {"education": 1}, "attr_bonuses": {"intelligence": 1}, "humanity_cost": 3, "surgery_dc": 11},
    "I_THERMAL_EYES": {"skill_bonuses": {"education": 1}, "humanity_cost": 3, "surgery_dc": 11},
    "I_SUBVOCAL":     {"skill_bonuses": {}, "humanity_cost": 1, "surgery_dc": 7},
    # v3 implants
    "v3_cyber_eyes_upgrade": {"skill_bonuses": {"education": 2}, "humanity_cost": 4, "surgery_dc": 12},
    "v3_subdermal_armor":    {"skill_bonuses": {}, "defense_bonus": 3, "humanity_cost": 6, "surgery_dc": 15},
    "v3_reflex_booster":     {"skill_bonuses": {}, "attr_bonuses": {"reflexes": 2}, "humanity_cost": 5, "surgery_dc": 14},
    "v3_cortex_bomb":        {"skill_bonuses": {}, "humanity_cost": 10, "surgery_dc": 18},
    "v3_synth_blood":        {"skill_bonuses": {"survival": 1}, "hp_regen": 1, "humanity_cost": 4, "surgery_dc": 13},
    "v3_muscle_wire":        {"skill_bonuses": {"combat": 1}, "attr_bonuses": {"strength": 2}, "humanity_cost": 6, "surgery_dc": 14},
}
# Default for unknown implants
IMPLANT_DEFAULT = {"skill_bonuses": {}, "humanity_cost": 3, "surgery_dc": 12}

SURGERY_FEE_BASE = 5000  # Base surgery cost
SELF_SURGERY_DC_PENALTY = 4  # Extra DC if no doctor nearby

@app.route("/api/implant/list")
def api_implant_list():
    """List installed and available (in inventory) implants."""
    installed = []
    available = []
    for i, item in enumerate(engine.state.inventory):
        if item.get("type") == "implants" or item.get("category") == "implants":
            data = dict(item)
            data["inv_index"] = i
            implant_info = IMPLANT_SKILL_MAP.get(item.get("id", ""), IMPLANT_DEFAULT)
            data["skill_bonuses"] = implant_info.get("skill_bonuses", {})
            data["attr_bonuses"] = implant_info.get("attr_bonuses", {})
            data["humanity_cost"] = implant_info.get("humanity_cost", 3)
            data["surgery_dc"] = implant_info.get("surgery_dc", 12)
            if item.get("installed"):
                installed.append(data)
            else:
                available.append(data)
    # Check if near a clinic/doctor
    loc = engine.state.current_location
    near_clinic = _check_clinic_nearby(loc)
    return jsonify({
        "installed": installed,
        "available": available,
        "near_clinic": near_clinic,
        "surgery_fee": SURGERY_FEE_BASE,
        "humanity": engine.state.character.get("humanity", 100),
        "max_implant_slots": 6,
        "used_slots": len(installed),
    })

def _check_clinic_nearby(loc):
    """Check if current location has medical services."""
    place = loc.get("place", "").lower()
    district = loc.get("district", "").lower()
    medical_words = ["клиник", "госпиталь", "больниц", "медик", "лаборатор", "doctor", "медцентр"]
    if any(w in place for w in medical_words) or any(w in district for w in medical_words):
        return True
    # Check district services
    dist_data = engine.galaxy_map.get_district(
        loc.get("planet",""), loc.get("city",""), loc.get("district",""))
    if dist_data:
        for est in dist_data.get("establishments", []):
            services = est.get("services", [])
            if any(s in services for s in ["healing", "surgery", "implant_install", "implant_check"]):
                return True
    return False

@app.route("/api/implant/install", methods=["POST"])
def api_implant_install():
    """Install an implant from inventory. Requires surgery check."""
    data = request.json or {}
    inv_index = data.get("inv_index", -1)
    if inv_index < 0 or inv_index >= len(engine.state.inventory):
        return jsonify({"error": "Имплант не найден в инвентаре"}), 404

    item = engine.state.inventory[inv_index]
    if item.get("type") != "implants" and item.get("category") != "implants":
        return jsonify({"error": "Это не имплант"}), 400
    if item.get("installed"):
        return jsonify({"error": "Имплант уже установлен"}), 400

    # Check implant slots
    installed_count = sum(1 for i in engine.state.inventory if i.get("installed") and
                         (i.get("type") == "implants" or i.get("category") == "implants"))
    if installed_count >= 6:
        return jsonify({"error": "Все 6 слотов имплантов заняты. Сначала удалите имплант."}), 400

    # Get implant data
    implant_info = IMPLANT_SKILL_MAP.get(item.get("id", ""), IMPLANT_DEFAULT)
    surgery_dc = implant_info["surgery_dc"]

    # Surgery fee
    credits = engine.state.character.get("credits", 0)
    loc = engine.state.current_location
    near_clinic = _check_clinic_nearby(loc)
    fee = SURGERY_FEE_BASE if near_clinic else 0

    if near_clinic and credits < fee:
        return jsonify({"error": f"Недостаточно кредитов для операции: нужно ₡{fee:,}"}), 400

    if not near_clinic:
        surgery_dc += SELF_SURGERY_DC_PENALTY  # Self-surgery is harder

    # Surgery check: medicine skill + intelligence
    from src.core.engine import DiceRoller
    med_skill = engine.state.character.get("skills", {}).get("medicine", 0)
    intel = engine.state.character.get("attributes", {}).get("intelligence", 5)

    if near_clinic:
        # Doctor does it — use base DC, auto-bonus +3
        med_skill = max(med_skill, 4)  # Doctor has at least skill 4

    result = DiceRoller.skill_check(med_skill, intel, surgery_dc)

    # Pay fee
    if near_clinic:
        engine.state.character["credits"] = credits - fee

    # Apply humanity cost
    humanity_cost = implant_info["humanity_cost"]

    if result["success"]:
        # Successful installation
        item["installed"] = True
        item["skill_bonuses"] = implant_info.get("skill_bonuses", {})
        item["attr_bonuses"] = implant_info.get("attr_bonuses", {})

        # Apply attribute bonuses permanently
        for attr, val in implant_info.get("attr_bonuses", {}).items():
            engine.state.character.setdefault("attributes", {})[attr] = \
                engine.state.character.get("attributes", {}).get(attr, 5) + val

        # Apply HP bonus
        if "hp_bonus" in implant_info:
            engine.state.character["max_hp"] = engine.state.character.get("max_hp", 50) + implant_info["hp_bonus"]
            engine.state.character["current_hp"] = engine.state.character.get("current_hp", 50) + implant_info["hp_bonus"]

        # Reduce humanity
        engine.state.character["humanity"] = max(0,
            engine.state.character.get("humanity", 100) - humanity_cost)

        # Side effects for high humanity cost
        side_effects = []
        if humanity_cost >= 7:
            side_effects.append("Кошмары на 3 дня (+5 стресс)")
            engine.state.character["stress"] = min(100,
                engine.state.character.get("stress", 0) + 5)
        if engine.state.character.get("humanity", 100) < 30:
            side_effects.append("⚠️ Человечность критически низкая! Риск киберпсихоза.")

        return jsonify({
            "success": True,
            "message": f"✅ Имплант «{item['name']}» успешно установлен!",
            "surgery_roll": result,
            "humanity_lost": humanity_cost,
            "humanity": engine.state.character.get("humanity", 100),
            "credits": engine.state.character.get("credits", 0),
            "side_effects": side_effects,
            "bonuses": {
                "skills": implant_info.get("skill_bonuses", {}),
                "attributes": implant_info.get("attr_bonuses", {}),
            },
        })
    else:
        # Failed surgery
        damage = random.randint(3, 10)
        engine.state.character["current_hp"] = max(1,
            engine.state.character.get("current_hp", 50) - damage)
        # Still lose some humanity from attempt
        engine.state.character["humanity"] = max(0,
            engine.state.character.get("humanity", 100) - (humanity_cost // 2))

        complications = []
        if result["quality"] == "critical_failure":
            complications.append("☠ Имплант повреждён при установке! Потерян.")
            engine.state.inventory.pop(inv_index)  # Implant destroyed
            complications.append(f"Получено {damage * 2} урона.")
            engine.state.character["current_hp"] = max(1,
                engine.state.character.get("current_hp", 50) - damage)
        else:
            complications.append(f"Получено {damage} урона от неудачной операции.")
            complications.append("Попробуйте снова или найдите клинику.")

        return jsonify({
            "success": False,
            "message": f"❌ Операция не удалась!",
            "surgery_roll": result,
            "damage": damage,
            "complications": complications,
            "humanity": engine.state.character.get("humanity", 100),
            "credits": engine.state.character.get("credits", 0),
        })

@app.route("/api/implant/remove", methods=["POST"])
def api_implant_remove():
    """Remove an installed implant."""
    data = request.json or {}
    inv_index = data.get("inv_index", -1)
    if inv_index < 0 or inv_index >= len(engine.state.inventory):
        return jsonify({"error": "Имплант не найден"}), 404

    item = engine.state.inventory[inv_index]
    if not item.get("installed"):
        return jsonify({"error": "Этот имплант не установлен"}), 400

    implant_info = IMPLANT_SKILL_MAP.get(item.get("id", ""), IMPLANT_DEFAULT)

    # Remove attribute bonuses
    for attr, val in implant_info.get("attr_bonuses", {}).items():
        engine.state.character.setdefault("attributes", {})[attr] = \
            engine.state.character.get("attributes", {}).get(attr, 5) - val

    # Remove HP bonus
    if "hp_bonus" in implant_info:
        engine.state.character["max_hp"] = max(10, engine.state.character.get("max_hp", 50) - implant_info["hp_bonus"])
        engine.state.character["current_hp"] = min(
            engine.state.character.get("current_hp", 50),
            engine.state.character.get("max_hp", 50))

    # Restore some humanity
    humanity_restore = implant_info.get("humanity_cost", 3) // 2
    engine.state.character["humanity"] = min(100,
        engine.state.character.get("humanity", 100) + humanity_restore)

    item["installed"] = False
    item.pop("skill_bonuses", None)
    item.pop("attr_bonuses", None)

    loc = engine.state.current_location
    near_clinic = _check_clinic_nearby(loc)
    fee = SURGERY_FEE_BASE // 2 if near_clinic else 0
    if near_clinic:
        engine.state.character["credits"] = engine.state.character.get("credits", 0) - fee

    return jsonify({
        "success": True,
        "message": f"🔧 Имплант «{item['name']}» удалён",
        "humanity_restored": humanity_restore,
        "humanity": engine.state.character.get("humanity", 100),
        "credits": engine.state.character.get("credits", 0),
    })

@app.route("/api/world")
def api_world():
    """Get current world state — news, rumors, economy."""
    street = engine._city_view() or {}
    return jsonify({
        "district_news": [*ghetto.public_feed(engine.state, engine._campaign_minute()), *(street.get("incident") or {}).get("receipts", [])],
        "supply_news": supply.feed(engine.state),
        "filter_news": lunar_filters.feed(engine.state),
        "lunar_service_reviews": lunar_service_review.options(engine),
        "lunar_service_review_notice": lunar_filters.civil_review_notice(engine.state),
        "cargo_news": market_network.feed(engine.state),
        "solar_news": solar_exchange.feed(engine.state),
        "solar_trade": solar_exchange.view(engine.state),
        "freight_watch": freight_watch.options(engine),
        "restart_petitions": restart_council.options(engine),
        "garden_proposals": garden_docket.options(engine),
        "ceres_offers": ceres_treasury.options(engine),
        "ceres_investment": ceres_treasury.investment(engine.state),
        "price_scale": economic_scale.view(engine.state),
        "public_accounts_available": public_accounts.available(engine.state),
        "market": market_network.public_market(engine.state, supply.tariff(engine.state.orbit) if supply.local(engine.state) else None),
        "regional_news": households.regional_feed(engine.state),
        "civic_shift": civic_shift.view(engine),
        "news_history": engine.state.world_sim.news_history[-5:],
        "price_modifier": engine.state.world_sim.price_modifier,
        "instability": engine.state.world_sim.instability,
        "turn_count": engine.state.world_sim.turn_count,
        "last_context": engine.state.world_context,
    })

@app.get("/api/world/public-accounts")
def api_public_accounts():
    return jsonify(public_accounts.view(engine.state, engine._campaign_minute()))


@app.get("/api/world/company-accounts")
def api_company_accounts():
    report = ceres_company_accounts.statement(engine.state)
    if report is None:
        return jsonify({"error": "Выписка здесь недоступна."}), 404
    return jsonify(report), 200, {"Cache-Control": "no-store"}


# ---- API: Knowledge Base ----
@app.route("/api/kb/files")
def api_kb_files():
    return jsonify(engine.kb.list_files())

@app.route("/api/kb/file/<filename>")
def api_kb_file(filename):
    data = engine.kb.get_file(filename)
    if data is None:
        return jsonify({"error": "Файл не найден"}), 404
    return jsonify(data)

# ---- API: Galaxy Map ----
@app.route("/api/map")
def api_map():
    """Get galaxy map overview — planets, routes."""
    planets = engine.galaxy_map.list_planets()
    loc = engine.state.current_location
    routes = engine.galaxy_map.get_routes_from(loc.get("planet", ""))
    return jsonify({
        "planets": planets,
        "current_location": loc,
        "routes": routes,
    })

@app.route("/api/map/location")
def api_map_location():
    """Get current location details — districts, establishments."""
    loc = engine.state.current_location
    planet = loc.get("planet", "")
    city = loc.get("city", "")
    district = loc.get("district", "")

    districts = engine.galaxy_map.list_districts(planet, city)
    establishments = engine.galaxy_map.list_establishments(planet, city, district)
    description = engine.galaxy_map.get_location_description(planet, city, district)
    routes = engine.galaxy_map.get_routes_from(planet)
    cities = engine.galaxy_map.list_cities(planet)

    district_graph = ghetto.graph(engine) if ghetto.active(engine.state) else None
    run = engine.state.corridor
    if run and corridor.local(engine.state):
        data = engine.kb.get_file(corridor.FILE)
        current = corridor.position(engine.state, data)
        moves = {dest: {"label": label, "minutes": cost} for label, cost, dest, event, _ in
                 corridor.options(engine.state, data, engine._campaign_minute()) if dest and not event}
        hints = {"home": "Только для жильцов дома.", "tech": "Нужен допуск техника.",
                 "city": "Нужен допуск сотрудника бюро.", "visit": "Нужно разрешение на приём."}
        district_graph = {
            "current": current,
            "nodes": [{"id": key, "name": room["name"], "building": room["building"],
                       "locked": not corridor.allowed(run, room["key"]),
                       "access_hint": hints.get(room["key"], "Для этой комнаты нужен допуск.")
                       if not corridor.allowed(run, room["key"]) else "",
                       "move": moves.get(key)} for key, room in data["rooms"].items()],
            "edges": list(corridor.roads(run, data)),
            "routes": {key: {"minutes": cost, "steps": path} for key, (cost, path)
                       in corridor.paths(run, data, current).items()} if current else {},
        }
    return jsonify({
        "district_graph": district_graph,
        "location": loc,
        "description": description,
        "districts": districts,
        "establishments": establishments,
        "cities": cities,
        "routes": routes,
    })

@app.route("/api/map/move", methods=["POST"])
def api_map_move():
    """Move to a new district, city, or place."""
    if ghetto.active(engine.state):
        return jsonify({"error":"Выбери доступный переход на карте главы."}), 409
    episode = engine.state.critical_shipment
    if episode and "opened_minute" not in episode and episode["stage"] != "arrived":
        return jsonify({"error": "В эпизоде перемещение определяется выбором в сцене."}), 409
    data = request.json or {}
    district = data.get("district")
    city = data.get("city")
    planet = data.get("planet")
    place = data.get("place", "")
    if any(v is not None and not isinstance(v, str) for v in (planet, city, district, place)):
        return jsonify({"error": "Нужны названия из карты."}), 400
    if planet == "Церера":
        planet = "Пояс астероидов"
    if isinstance(place, str) and " › Жилой двор " in place:
        return jsonify({"error": "В гости можно прийти по приглашению."}), 409
    if place and any(place == room["address"] for zone in getattr(engine, "streets", {}).values()
                     for site in zone["sites"] for room in site["rooms"]):
        return jsonify({"error": "Используй действие входа в помещение."}), 409

    loc = engine.state.current_location
    previous_loc = dict(loc)
    # Validate the whole destination before charging travel time or incrementing revision.
    target = planet or loc.get("planet")
    cities = engine.galaxy_map.list_cities(target)
    destination = city or (loc.get("city") if target == loc.get("planet") else next(iter(cities), None))
    if city and city not in cities:
        return jsonify({"error": "Города нет на карте выбранной планеты."}), 400
    if district and district not in {d["name"] for d in engine.galaxy_map.list_districts(target, destination)}:
        return jsonify({"error": "Района нет в выбранном городе."}), 400
    if engine.state.corridor:
        if engine.combat_engine.in_combat or place:
            return jsonify({"error": "Сейчас нельзя войти напрямую. Выбери действие района."}), 409
        if planet and planet != loc.get("planet") and planet not in engine.galaxy_map.get_routes_from(loc.get("planet", "")):
            return jsonify({"error": "Нет маршрута."}), 400
        engine.state.corridor["revision"] += 1

    if place:
        # Free play has ordinary establishments as well as scene-controlled rooms.
        if (target != loc["planet"] or destination != loc["city"] or
                (district and district != loc["district"]) or
                engine.state.phase != "playing" or engine.combat_engine.in_combat):
            return jsonify({"error": "Сначала доберись до нужного района."}), 409
        public = engine.galaxy_map.list_establishments(target, destination, loc["district"])
        if not any(e["name"] == place and not e.get("room") and not e.get("citylife") for e in public):
            return jsonify({"error": "Этого места нет в списке общедоступных заведений."}), 400
        if loc.get("place") == place:
            return jsonify({"error": "Персонаж уже здесь."}), 409

    # If moving to another planet — check routes, advance time
    if planet and planet != loc.get("planet"):
        flight = planet_arrival(engine.galaxy_map, loc["planet"], planet, city, district)
        if not flight:
            return jsonify({"error": f"Нет маршрута до {planet}"}), 400
        arrival, hours = flight
        arrival["place"] = place
        new_city, new_district = arrival["city"], arrival["district"]
        engine.state.current_location = arrival
        engine._advance_time(hours * 60)
        engine._tick_world()
        # Space travel event
        space_event = LocationEvents.on_planet_travel()
        # Auto-spawn NPC at new location
        new_npc = engine.state.npc_registry.generate_npc(planet=planet, importance="minor")
        return jsonify({
            "success": True,
            "travel_hours": hours,
            "message": f"Перелёт до {planet} занял {hours} часов. Прибытие: {new_city}, {new_district}.",
            "location": engine.state.current_location,
            "game_time": engine.state.game_time,
            "travel_event": space_event,
            "new_npc": new_npc.get("name"),
        })

    # Moving within same planet
    travel_event = None
    travel_minutes = 8 if place else 0
    if city and city != loc.get("city"):
        travel_minutes = 120
        loc["city"] = city
        districts = engine.galaxy_map.list_districts(loc["planet"], city)
        loc["district"] = district or (districts[0]["name"] if districts else "?")
        travel_event = LocationEvents.on_district_change("Средний")
    elif district and district != loc.get("district"):
        travel_minutes = 30
        # Get district security for event chance
        dist_data = engine.galaxy_map.get_district(loc.get("planet",""), loc.get("city",""), district)
        security = dist_data.get("security", "Средний") if dist_data else "Средний"
        loc["district"] = district
        travel_event = LocationEvents.on_district_change(security)

    loc["place"] = place
    # Do not carry Japan across an intra-Earth city change.
    engine.state.current_location = merge_location(previous_loc, {
        "planet": loc["planet"], "city": loc["city"],
        "district": loc["district"], "place": loc["place"],
    })
    loc = engine.state.current_location

    if travel_minutes:
        engine._advance_time(travel_minutes)
        engine._tick_world()

    # Maybe auto-spawn NPC in new district (30% chance)
    import random
    new_npc_name = None
    if random.random() < 0.3:
        npc = engine.state.npc_registry.generate_npc(
            planet=loc.get("planet", "Земля"), importance="minor"
        )
        new_npc_name = npc.get("name")

    return jsonify({
        "success": True,
        "location": loc,
        "game_time": engine.state.game_time,
        "travel_event": travel_event,
        "new_npc": new_npc_name,
    })

# ---- API: NPC Registry ----
@app.route("/api/npcs")
def api_npcs():
    """Get known NPCs from registry."""
    npcs = engine.state.npc_registry.get_known_npcs(limit=len(engine.state.npc_registry.npcs))
    return jsonify({
        "npcs": npcs,
        "total": len(engine.state.npc_registry.npcs),
    })

@app.route("/api/npc/generate", methods=["POST"])
def api_npc_generate():
    """Generate a new NPC."""
    data = request.json or {}
    planet = data.get("planet", engine.state.current_location.get("planet", "Земля"))
    role = data.get("role")
    faction = data.get("faction")
    importance = data.get("importance", "minor")

    npc = engine.state.npc_registry.generate_npc(
        planet=planet, role=role, faction=faction, importance=importance
    )
    return jsonify({"npc": npc})

# ---- API: Crafting ----
@app.route("/api/crafting/recipes")
def api_crafting_recipes():
    """Get available crafting recipes with can-craft status."""
    if ghetto.active(engine.state):
        return jsonify({"recipes": [], "materials": [], "note": "В этой главе у героя нет открытых чертежей."})
    if mvp.state_for(engine.state):
        return jsonify({"recipes": [], "materials": [], "note": "В этом плейтесте у героя нет открытых чертежей. Ремонт фильтра доступен технику через «Варианты»."})
    recipes = CraftingSystem.get_recipes()
    results = []
    for r in recipes:
        check = CraftingSystem.can_craft(r["id"], engine.state.inventory, engine.state.character)
        results.append({
            "recipe": r,
            "can_craft": check["can_craft"],
            "missing": check.get("missing_materials", []),
            "skill_value": check.get("skill_value", 0),
        })
    return jsonify({"recipes": results, "materials": CraftingSystem.get_materials()})

@app.route("/api/crafting/craft", methods=["POST"])
def api_craft():
    """Attempt to craft an item."""
    data = request.json or {}
    if ghetto.active(engine.state) or mvp.state_for(engine.state):
        return jsonify({"error": "У героя нет открытого чертежа."}), 409
    recipe_id = data.get("recipe_id", "")
    result = CraftingSystem.craft(recipe_id, engine.state.inventory, engine.state.character, engine.dice)
    return jsonify(result)

# ---- API: Perks & Level Up ----
@app.route("/api/perks")
def api_perks():
    """Get character perks and available perks."""
    owned = engine.state.character.get("perks", [])
    in_playtest = bool(ghetto.active(engine.state) or mvp.state_for(engine.state))
    available = [] if in_playtest else PerkSystem.get_available_perks(engine.state.character, count=3)
    return jsonify({
        "owned": owned,
        "available": available,
        "note": "Перки — бонусы развития. В этом плейтесте выбор новых перков отключён: сейчас последствия зависят от роли и решений." if in_playtest else "",
        "unspent_skill_points": engine.state.character.get("unspent_skill_points", 0),
    })

@app.route("/api/perks/select", methods=["POST"])
def api_select_perk():
    """Select a perk."""
    data = request.json or {}
    if ghetto.active(engine.state) or mvp.state_for(engine.state):
        return jsonify({"error": "Выбор перков в этом плейтесте отключён."}), 409
    perk_id = data.get("perk_id", "")
    perk = PerkSystem.apply_perk(engine.state.character, perk_id)
    if perk:
        return jsonify({"success": True, "perk": perk})
    return jsonify({"success": False, "error": "Перк не найден или уже выбран"}), 400

@app.route("/api/levelup/spend", methods=["POST"])
def api_spend_skill_point():
    """Spend a skill point."""
    data = request.json or {}
    skill = data.get("skill", "")
    ok = LevelUpSystem.spend_skill_point(engine.state.character, skill)
    if ok:
        return jsonify({
            "success": True,
            "skill": skill,
            "new_value": engine.state.character["skills"][skill],
            "remaining": engine.state.character.get("unspent_skill_points", 0),
        })
    return jsonify({"success": False, "error": "Нет очков или навык не найден"}), 400

# ---- API: Psychology ----
@app.route("/api/psychology")
def api_psychology():
    """Get character psychology state."""
    char = engine.state.character
    stress = char.get("stress", 30)
    humanity = char.get("humanity", 60)
    return jsonify({
        "stress": stress,
        "humanity": humanity,
        "stress_effect": PsychologySystem.get_stress_effect(stress),
        "humanity_effect": PsychologySystem.get_humanity_effect(humanity),
        "skill_modifier": PsychologySystem.get_skill_modifier(char),
        "social_modifier": PsychologySystem.get_social_modifier(char),
    })

# ---- API: Factions ----
@app.route("/api/factions")
def api_factions():
    """Get faction reputation."""
    reps = engine.state.faction_reputation
    result = []
    for faction, rep in sorted(reps.items(), key=lambda x: -abs(x[1])):
        result.append({
            "faction": faction,
            "reputation": rep,
            "standing": FactionSystem.get_standing(rep),
        })
    return jsonify({"factions": result, **local_context(engine)})

# ---- API: Quest Management ----
@app.route("/api/quest/add", methods=["POST"])
def api_add_quest():
    """Add a new quest."""
    data = request.json or {}
    quest = QuestTracker.create_quest(
        title=data.get("title", "Новое задание"),
        description=data.get("description", ""),
        giver=data.get("giver", ""),
        reward_credits=data.get("reward_credits", 0),
        reward_xp=data.get("reward_xp", 100),
    )
    engine.state.active_quests.append(quest)
    return jsonify({"quest": quest})

@app.route("/api/quest/advance", methods=["POST"])
def api_advance_quest():
    """Advance quest to next stage."""
    data = request.json or {}
    quest_id = data.get("quest_id", "")
    for q in engine.state.active_quests:
        if q.get("id") == quest_id:
            if q.get("episode") or q.get("source_id"):
                return jsonify({"error": "Эта задача изменяется действиями в эпизоде."}), 409
            engine.advance_quest(q)
            return jsonify({"quest": q})
    return jsonify({"error": "Квест не найден"}), 404


@app.route("/api/quest/generate", methods=["POST"])
def api_generate_quest():
    """Generate a procedural quest on demand."""
    data = request.json or {}
    preferred_type = data.get("type")
    quest = engine.quest_generator.generate_quest(
        player_level=engine.state.character.get("level", 1),
        location=engine.state.current_location,
        preferred_type=preferred_type,
        faction_standings=engine.state.faction_reputation,
    )
    engine.state.active_quests.append(quest)
    return jsonify({"quest": quest})


@app.route("/api/world/events")
def api_world_events():
    """Get active world events, crises, and consequences."""
    return jsonify({
        "active_crises": [
            {"text": c["text"], "category": c["category"], "severity": c["severity"]}
            for c in engine.world_ticker.active_crises if not c.get("resolved")
        ],
        "recent_events": [
            {"text": e["text"], "category": e["category"]}
            for e in engine.world_ticker.event_history[-10:]
        ],
        "locked_areas": getattr(engine.world_ticker, 'locked_areas', []),
        "pending_consequences": len(engine.consequences.pending),
        "triggered_consequences": [
            {"text": c["text"], "severity": c["severity"]}
            for c in engine.consequences.triggered[-5:]
        ],
    })


@app.route("/api/consequence/log", methods=["POST"])
def api_log_consequence():
    """Log a player action for consequence tracking."""
    data = request.json or {}
    action_type = data.get("action_type", "")
    details = data.get("details", {})
    details["turn"] = engine.state.world_sim.turn_count
    engine.consequences.log_action(action_type, details)
    return jsonify({"success": True, "pending": len(engine.consequences.pending)})


# ════════════════════════════════════════════════════════════
#  SUBSYSTEM ENDPOINTS — Hacking, Investigation, Companions, Ship, Property
# ════════════════════════════════════════════════════════════

@app.route("/api/hacking/targets")
def api_hack_targets():
    """Location-aware hacking targets."""
    loc = engine.state.current_location
    district = loc.get("district", "")
    place = loc.get("place", "")
    dist_data = engine.galaxy_map.get_district(
        loc.get("planet",""), loc.get("city",""), district)
    security = dist_data.get("security", "medium") if dist_data else "medium"
    dist_type = dist_data.get("type", "") if dist_data else ""
    services = []
    if dist_data:
        for est in dist_data.get("establishments", []):
            services.extend(est.get("services", []))

    targets = []
    # Basic terminal — always available where there's tech
    has_tech = any(s in str(services).lower() for s in ["торговля","ремонт","информация","заказ","наём","банк","сервер","данные","лаборатория"])
    if has_tech or place:
        targets.append({"id":"terminal","name":"Терминал","desc":"Простой терминал, мало данных","difficulty":"Простой","requires_skill":0})
    # Security — in secured areas
    if security in ("high","very_high","maximum") or any(s in dist_type.lower() for s in ["правительств","военн","лаборатор","корпоратив"]):
        targets.append({"id":"security","name":"Охранная система","desc":"Камеры, замки, сигнализация","difficulty":"Средний","requires_skill":2})
    # Corporate — in corporate/commercial districts
    if any(s in dist_type.lower() for s in ["корпоратив","торгов","коммерч","финанс"]) or any(s in str(services).lower() for s in ["банк","корпорац","биржа"]):
        targets.append({"id":"corporate","name":"Корпоративная сеть","desc":"Ценные данные, высокая защита","difficulty":"Сложный","requires_skill":4})
    # Military — only in military/government zones
    if any(s in dist_type.lower() for s in ["военн","правительств"]) or security in ("maximum","very_high"):
        targets.append({"id":"military","name":"Военная система","desc":"Секретные данные, опасно","difficulty":"Экстремальный","requires_skill":6})
    # Black market data — in underworld/criminal areas
    if security in ("none","low") or any(s in dist_type.lower() for s in ["крим","подпол","нижн","чёрн"]):
        targets.append({"id":"blacknet","name":"Чёрная сеть","desc":"Нелегальные данные, контакты","difficulty":"Средний","requires_skill":3})

    # Fallback: at least show terminal in any establishment
    if not targets and place:
        targets.append({"id":"terminal","name":"Местный терминал","desc":"Базовый доступ","difficulty":"Простой","requires_skill":0})

    location_name = f"{district}" + (f" → {place}" if place else "")
    return jsonify({"targets": targets, "location_name": location_name, "security": security})

@app.route("/api/hacking/start", methods=["POST"])
def api_hack_start():
    data = request.json or {}
    target = data.get("target_type", "terminal")
    char = engine.state.character
    hacking = char.get("skills", {}).get("hacking", 0)
    stealth = char.get("skills", {}).get("stealth", 0)
    result = engine.hacking.start_hack(target, hacking, stealth)
    return jsonify(result)

@app.route("/api/hacking/action", methods=["POST"])
def api_hack_action():
    data = request.json or {}
    action = data.get("action", "crack_ice")
    result = engine.hacking.hack_action(action)
    return jsonify(result)

@app.route("/api/investigation/open", methods=["POST"])
def api_investigation_open():
    data = request.json or {}
    result = engine.investigation.open_case(
        case_type=data.get("type"),
        custom_name=data.get("name")
    )
    return jsonify(result)

@app.route("/api/investigation/clue", methods=["POST"])
def api_investigation_clue():
    data = request.json or {}
    result = engine.investigation.add_clue(
        case_id=data.get("case_id", ""),
        clue_text=data.get("text", ""),
        source=data.get("source", ""),
        reliability=data.get("reliability", "medium"),
    )
    return jsonify(result)

@app.route("/api/investigation/suspect", methods=["POST"])
def api_investigation_suspect():
    data = request.json or {}
    result = engine.investigation.add_suspect(
        case_id=data.get("case_id", ""),
        suspect_name=data.get("name", ""),
        motive=data.get("motive", ""),
        evidence=data.get("evidence", ""),
    )
    return jsonify(result)

@app.route("/api/investigation/conclude", methods=["POST"])
def api_investigation_conclude():
    data = request.json or {}
    result = engine.investigation.conclude_case(
        case_id=data.get("case_id", ""),
        conclusion=data.get("conclusion", ""),
        suspect_name=data.get("suspect", ""),
    )
    return jsonify(result)

@app.route("/api/investigation/list", methods=["GET"])
def api_investigation_list():
    return jsonify({
        "active": engine.investigation.active_cases,
        "closed_count": len(engine.investigation.closed_cases),
    })

@app.route("/api/companions/available", methods=["GET"])
def api_companions_available():
    loc = engine.state.current_location
    recruits = engine.companions.get_available_recruits(loc)
    loc_name = f"{loc.get('city', '')}, {loc.get('district', '')}"
    return jsonify({"recruits": recruits, "team_size": len(engine.companions.companions),
                    "max": engine.companions.MAX_COMPANIONS,
                    "location": loc_name})

@app.route("/api/companions/recruit", methods=["POST"])
def api_companions_recruit():
    data = request.json or {}
    # Build companion dict from data
    companion = data.get("companion", {})
    credits = engine.state.character.get("credits", 0)
    result = engine.companions.recruit(companion, credits)
    if "cost" in result:
        engine.state.character["credits"] = credits - result["cost"]
    return jsonify(result)

@app.route("/api/companions/dismiss", methods=["POST"])
def api_companions_dismiss():
    data = request.json or {}
    result = engine.companions.dismiss(data.get("companion_id", ""))
    return jsonify(result)

@app.route("/api/companions/team", methods=["GET"])
def api_companions_team():
    return jsonify({"companions": engine.companions.companions,
                    "combat_bonus": engine.companions.get_combat_bonus()})

@app.route("/api/ship/info", methods=["GET"])
def api_ship_info():
    if engine.ship.ship:
        return jsonify({"ship": engine.ship.ship})
    return jsonify({"ship": None})

@app.route("/api/ship/buy", methods=["POST"])
def api_ship_buy():
    data = request.json or {}
    result = engine.ship.buy_ship(data.get("class", "shuttle"), data.get("name"))
    return jsonify(result)

@app.route("/api/ship/upgrade", methods=["POST"])
def api_ship_upgrade():
    data = request.json or {}
    result = engine.ship.install_upgrade(data.get("upgrade_id", ""))
    return jsonify(result)

@app.route("/api/ship/cargo/load", methods=["POST"])
def api_ship_cargo_load():
    data = request.json or {}
    result = engine.ship.load_cargo(data.get("item", ""), data.get("qty", 1))
    return jsonify(result)

@app.route("/api/ship/refuel", methods=["POST"])
def api_ship_refuel():
    if not engine.ship.ship:
        return jsonify({"error": "Нет корабля"})
    s = engine.ship.ship
    needed = s["fuel_max"] - s["fuel"]
    cost = needed * 5  # 5₡ per unit
    credits = engine.state.character.get("credits", 0)
    if credits < cost:
        return jsonify({"error": f"Нужно {cost}₡, у вас {credits}₡"})
    engine.state.character["credits"] = credits - cost
    s["fuel"] = s["fuel_max"]
    return jsonify({"refueled": True, "cost": cost, "fuel": s["fuel"]})

@app.route("/api/ship/repair", methods=["POST"])
def api_ship_repair():
    result = engine.ship.repair()
    if "cost" in result:
        engine.state.character["credits"] = engine.state.character.get("credits", 0) - result["cost"]
    return jsonify(result)

@app.route("/api/property/buy", methods=["POST"])
def api_property_buy():
    data = request.json or {}
    result = engine.property.buy_property(
        data.get("type", "apartment"),
        data.get("location", engine.state.current_location),
        data.get("name"),
    )
    return jsonify(result)

@app.route("/api/property/list", methods=["GET"])
def api_property_list():
    return jsonify({"properties": engine.property.properties})

@app.route("/api/property/income", methods=["GET"])
def api_property_income():
    return jsonify(engine.property.collect_income())

@app.route("/api/property/store", methods=["POST"])
def api_property_store():
    data = request.json or {}
    result = engine.property.store_item(data.get("property_id", ""), data.get("item", ""))
    return jsonify(result)


@app.route("/api/content/stats", methods=["GET"])
def api_content_stats():
    """Return total content counts for debugging/display."""
    from src.systems.game_systems import PERK_DATABASE, CRAFTING_RECIPES, TRAVEL_EVENTS, SPACE_EVENTS
    from src.world.simulation import BASE_SHOP_ITEMS
    from src.world.procedural import QUEST_TEMPLATES, WORLD_EVENT_TEMPLATES
    from src.content.v4_legacy import (
        get_all_origins_v4, get_all_formative_years_v4,
        get_all_specializations_v4, get_total_tiered_events,
    )
    from src.systems.quests import QUEST_CHAINS
    from src.systems.companions import COMPANIONS
    from src.content.v5_legacy import UNIQUE_NPCS
    total_shop = sum(len(v) for v in BASE_SHOP_ITEMS.values())
    chain_stages = sum(len(c["stages"]) for c in QUEST_CHAINS)
    return jsonify({
        "origins": len(get_all_origins_v4()),
        "formative_years": len(get_all_formative_years_v4()),
        "specializations": len(get_all_specializations_v4()),
        "perks": len(PERK_DATABASE),
        "recipes": len(CRAFTING_RECIPES),
        "travel_events": len(TRAVEL_EVENTS),
        "space_events": len(SPACE_EVENTS),
        "shop_items": total_shop,
        "shop_categories": {k: len(v) for k, v in BASE_SHOP_ITEMS.items()},
        "quest_templates": len(QUEST_TEMPLATES),
        "world_event_types": len(WORLD_EVENT_TEMPLATES),
        "tiered_events": get_total_tiered_events(),
        "tiered_events_tiers": 8,
        "quest_chains": len(QUEST_CHAINS),
        "quest_chain_stages": chain_stages,
        "companions": len(COMPANIONS),
        "unique_npcs": len(UNIQUE_NPCS),
        "subsystems": ["hacking", "investigation", "companions", "ship", "property",
                       "quest_chains", "world_effects", "auto_reputation"],
    })


# ---- Run ----
if __name__ == "__main__":
    init_engine()
    print(f"\n{'='*60}")
    print(f"  NEXUS RPG Server")
    print(f"  http://localhost:{config.PORT}")
    print(f"  Backend: {config.AI_BACKEND} | Model: {engine.ai.model}")
    print(f"  Game files: {len(engine.kb.files)}")
    print(f"{'='*60}\n")
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
