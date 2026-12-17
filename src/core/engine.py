"""
Game Engine - Core game state, mechanics, AI GM orchestration.
"""
import json
import zlib
import os
import random
import re
import time
import uuid
import math
from copy import copy, deepcopy
from datetime import datetime
from tempfile import NamedTemporaryFile
from typing import Dict, List, Optional, Any, Tuple
from src import config
from src.ai import AIConnector, KnowledgeBase
from src.content import ORIGINS, FORMATIVE_YEARS, SPECIALIZATIONS
from src.content.v4_legacy import (
    get_all_origins_v4, get_all_formative_years_v4, get_all_specializations_v4, _game_time_to_hours,
)
from src.content.v3_legacy import get_all_shop_items_v3
from src.world import WorldSimulator, NPCRegistry, SPEECH_STYLES, GalaxyMap
from src.world.location import normalize_location
from src.systems import (QuestTracker, FactionSystem, PsychologySystem,
                          PerkSystem, LevelUpSystem, CraftingSystem,
                          LocationEvents)
from src.world.procedural import ProceduralQuestGenerator, WorldTicker, ConsequenceTracker
from src.systems import ceres_company_accounts, ceres_treasury, civic_shift, economic_ledger, economic_scale, mineral_market, public_accounts
from src.systems import local_payroll, district_incidents, lunar_filters, lunar_service_review, freight_watch, restart_council, garden_docket, opening_flight, supply_scene, heir_freight, polar_procurement, market_network, household_charges, ledger_storage, solar_exchange
from src.world import calendar_sim
from src.systems.subsystems import HackingSystem, InvestigationSystem, CompanionSystem, ShipSystem, PropertySystem
from src.systems import critical_shipment, corridor, season, neighborhood, citylife, households, continuity, engineer_job, supply, orbit, mvp, ghetto, academic
# V5: Quest chains, companions, unique NPCs, confirmed reputation changes, world effects
from src.systems.quests import QUEST_CHAINS, get_available_chains, get_chain_stage
from src.systems.companions import COMPANIONS, get_available_companions, get_companion_by_id, get_loyalty_level, get_companion_combat_bonus
from src.content import origin_context
from src.content.v5_legacy import UNIQUE_NPCS, WorldEffectsManager, apply_reputation_changes
# V6: Hard mechanics — buy/sell, travel, property income, conversation management
from src.systems.mechanics import (ShopMechanics, TravelSystem, PropertyIncomeManager,
    ConversationManager, detect_mechanical_action)
# V7: Combat engine, fail-forward, level up, subsystem triggers
from src.systems.combat import (CombatEngine, pick_enemies_for_encounter, apply_defeat,
    process_xp_gain, detect_subsystem_trigger)


# ══════════ BALANCE CONSTANTS ══════════
SKILL_CAPS = {
    # level_range: (max_skill, max_attribute)
    (1, 3): (4, 7),
    (4, 6): (6, 8),
    (7, 9): (8, 9),
    (10, 999): (10, 10),
}

PLAYER_TIERS = {
    # (min_credits, min_reputation) -> tier
    0: {"name": "Никто", "credits_min": 0, "event_role": "Свидетель, жертва обстоятельств"},
    1: {"name": "Местная известность", "credits_min": 50000, "event_role": "Мелкий участник, исполнитель"},
    2: {"name": "Региональное влияние", "credits_min": 500000, "event_role": "Значимый участник, может повлиять на исход"},
    3: {"name": "Системное влияние", "credits_min": 5000000, "event_role": "Ключевая фигура, может инициировать события"},
}

DC_TABLE = {
    "trivial": 6, "easy": 8, "medium": 10, "hard": 12,
    "very_hard": 14, "heroic": 16, "legendary": 18, "impossible": 20,
}

ORIGIN_BALANCE_BUDGET = {
    "обычное": {"attr_max": 3, "skill_max": 4},
    "необычное": {"attr_max": 3, "skill_max": 4},
    "редкое": {"attr_max": 3, "skill_max": 4},
    "легендарное": {"attr_max": 4, "skill_max": 5},
}


def get_skill_cap(level: int) -> tuple:
    """Returns (max_skill, max_attribute) for given character level."""
    for (lo, hi), caps in SKILL_CAPS.items():
        if lo <= level <= hi:
            return caps
    return (10, 10)


def get_player_tier(credits: int) -> int:
    """Returns player influence tier (0-3) based on credits."""
    tier = 0
    for t, info in PLAYER_TIERS.items():
        if credits >= info["credits_min"]:
            tier = t
    return tier


class DiceRoller:
    @staticmethod
    def roll(dice_str: str) -> Tuple[int, List[int]]:
        import re
        match = re.match(r"(\d+)d(\d+)([+-]\d+)?", dice_str.lower().strip())
        if not match: return (0, [])
        num, sides = int(match.group(1)), int(match.group(2))
        mod = int(match.group(3)) if match.group(3) else 0
        rolls = [random.randint(1, sides) for _ in range(num)]
        return (sum(rolls) + mod, rolls)

    @staticmethod
    def skill_check(skill_level: int, attribute_value: int, difficulty: int = 10) -> Dict:
        # Balanced formula: attr 5→0, 6→1, 7→1, 8→2, 9→2, 10→3
        attr_mod = (attribute_value - 4) // 2
        total_bonus = skill_level + attr_mod
        roll_total, rolls = DiceRoller.roll("2d6")
        result = roll_total + total_bonus
        is_crit_s = rolls == [6, 6]
        is_crit_f = rolls == [1, 1]
        success = (result >= difficulty or is_crit_s) and not is_crit_f
        margin = result - difficulty
        if is_crit_s: quality = "critical_success"
        elif is_crit_f: quality = "critical_failure"
        elif margin >= 5: quality = "great_success"
        elif margin >= 0: quality = "success"
        elif margin >= -4: quality = "failure"
        else: quality = "bad_failure"
        return {
            "rolls": rolls, "roll_total": roll_total, "bonus": total_bonus,
            "result": result, "difficulty": difficulty, "success": success,
            "margin": margin, "quality": quality,
        }


class GameState:
    def __init__(self):
        self.id = str(uuid.uuid4())[:8]
        self.created_at = datetime.now().isoformat()
        self.updated_at = self.created_at
        self.character: Dict = {}
        self.current_location: Dict = normalize_location({
            "planet": "Земля", "city": "Нью-Токио",
            "district": "Индустриальный коридор", "place": ""
        })
        self.game_time: Dict = {"year": 2387, "month": 3, "day": 15, "hour": 8, "minute": 0}
        self.active_quests: List[Dict] = []
        self.completed_quests: List[Dict] = []
        self.inventory: List[Dict] = []
        self.relationships: Dict[str, Dict] = {}
        self.faction_reputation: Dict[str, int] = {}
        self.in_combat: bool = False
        self.combat_state: Dict = {}
        self.conversation_history: List[Dict] = []
        self.max_history = 30
        self.session_events: List[Dict] = []
        self.phase: str = "menu"
        self.world_sim: WorldSimulator = WorldSimulator()
        self.world_context: Dict = {}  # latest world tick results
        self.npc_registry: NPCRegistry = NPCRegistry()
        self.critical_shipment: Optional[Dict] = None
        self.corridor: Optional[Dict] = None
        self.citylife = {}
        self.economic_ledger = {}
        self.economic_scale = {}
        self.solar_exchange = {}
        self.orbit = {}
        self.ghetto: Optional[Dict] = None
        self.regional_calendar: Optional[Dict] = None

    def to_dict(self) -> Dict:
        return {
            "id": self.id, "created_at": self.created_at,
            "updated_at": datetime.now().isoformat(),
            "character": self.character,
            "current_location": self.current_location,
            "game_time": self.game_time,
            "active_quests": self.active_quests,
            "completed_quests": self.completed_quests,
            "inventory": self.inventory,
            "relationships": self.relationships,
            "faction_reputation": self.faction_reputation,
            "in_combat": self.in_combat,
            "combat_state": self.combat_state,
            "conversation_history": self.conversation_history[-self.max_history:],
            "session_events": self.session_events[-50:],
            "phase": self.phase,
            "world_sim": self.world_sim.to_dict(),
            "npc_registry": self.npc_registry.to_dict(),
            "critical_shipment": self.critical_shipment,
            "corridor": self.corridor,
            "citylife": self.citylife,
            "economic_ledger": self.economic_ledger,
            "economic_scale": self.economic_scale,
            "solar_exchange": self.solar_exchange,
            "orbit": self.orbit,
            "ghetto": self.ghetto,
            "regional_calendar": self.regional_calendar,
            # Subsystem state — persisted since v5.0
            "_subsystems": {},  # placeholder, filled by GameEngine.save_game()
        }

    @classmethod
    def from_dict(cls, data: Dict) -> 'GameState':
        s = cls()
        for k in ['id','created_at','character','current_location','game_time',
                   'active_quests','completed_quests','inventory','relationships',
                   'faction_reputation','in_combat','combat_state',
                   'conversation_history','session_events','phase','critical_shipment','corridor','citylife','orbit','ghetto','regional_calendar']:
            if k in data:
                setattr(s, k, data[k])
        # Move the private journal off the bounded district snapshot. Old slots
        # preserve their exact opening positions and full event history.
        s.citylife = dict(s.citylife)
        old_book = s.citylife.pop("economic_ledger", {})
        s.economic_ledger = ledger_storage.unpack(data.get("economic_ledger", old_book))
        s.economic_scale = data.get("economic_scale") or {}
        old_exchange = s.citylife.pop(solar_exchange.KEY, {})
        s.solar_exchange = data.get(solar_exchange.KEY, old_exchange)
        # Older saves had planet/city/district only. Keep their city, district
        # and place intact while adding a geographic country where known.
        s.current_location = normalize_location(s.current_location)
        if 'world_sim' in data:
            s.world_sim = WorldSimulator.from_dict(data['world_sim'])
        if 'npc_registry' in data:
            s.npc_registry = NPCRegistry.from_dict(data['npc_registry'])
        return s


class AIResponseError(Exception):
    """The narrator did not produce a usable turn."""


class GameEngine:
    # Runtime campaign fields are checkpointed together, including subsystem state and cooldowns.
    _TURN_READ_ONLY_FIELDS = {"kb", "ai", "dice", "galaxy_map", "streets", "_creation_data"}

    def __init__(self, data_dir=None, saves_dir=None, db_dir=None, economy_profile=True):
        self.economy_profile = economy_profile
        self.data_dir = data_dir or config.GAME_DATA_DIR
        self.saves_dir = saves_dir or config.SAVES_DIR
        self.db_dir = db_dir or config.DATABASE_DIR
        self.kb = KnowledgeBase(self.data_dir, self.db_dir)
        self.ai = AIConnector()
        self.dice = DiceRoller()
        self._reset_campaign()
        os.makedirs(self.saves_dir, exist_ok=True)
        # Cache creation data
        self._creation_data = None
        print(f"[Engine] Init. Data: {len(self.kb.files)} files.")

    def _reset_campaign(self):
        self.state = GameState()
        self._install_streets()
        # Procedural systems
        self.quest_generator = ProceduralQuestGenerator()
        self.world_ticker = WorldTicker()
        self.consequences = ConsequenceTracker()
        # Deep gameplay subsystems
        self.hacking = HackingSystem()
        self.investigation = InvestigationSystem()
        self.companions = CompanionSystem()
        self.ship = ShipSystem()
        self.property = PropertySystem()
        # V5: World effects manager, companion/quest chain state
        self.world_effects = WorldEffectsManager()
        self.active_companions: list = []  # [{id, loyalty, recruited_turn}]
        self.property_income = PropertyIncomeManager()
        self.combat_engine = CombatEngine()  # V7: Tactical combat
        self.active_chain: dict = {}  # {chain_id, current_stage}
        self.completed_chains: list = []
        self.__dict__.pop("_last_chain_offer_h", None)
        self.__dict__.pop("_last_quest_gen_h", None)

    # ========== CHARACTER CREATION ==========

    def get_creation_data(self) -> Dict:
        """Return full character creation data for the UI."""
        if self._creation_data:
            return self._creation_data

        data = {
            "origins": get_all_origins_v4(),
            "formative_years": get_all_formative_years_v4(),
            "specializations": get_all_specializations_v4(),
            "attributes": [
                {"id": "strength", "name": "Сила", "abbr": "СИЛ", "desc": "Физическая мощь"},
                {"id": "dexterity", "name": "Ловкость", "abbr": "ЛОВ", "desc": "Координация и рефлексы тела"},
                {"id": "intelligence", "name": "Интеллект", "abbr": "ИНТ", "desc": "Ум и обучаемость"},
                {"id": "charisma", "name": "Харизма", "abbr": "ХАР", "desc": "Обаяние и лидерство"},
                {"id": "endurance", "name": "Выносливость", "abbr": "ВЫН", "desc": "Стойкость и здоровье"},
                {"id": "willpower", "name": "Воля", "abbr": "ВОЛ", "desc": "Психическая устойчивость"},
                {"id": "reflexes", "name": "Рефлексы", "abbr": "РЕФ", "desc": "Скорость реакции"},
                {"id": "tech_empathy", "name": "Тех-Эмпатия", "abbr": "ТЕХ", "desc": "Связь с технологиями"},
            ],
            "skills": [
                "hacking", "piloting", "negotiation", "combat", "stealth",
                "technology", "medicine", "engineering", "education", "criminal",
                "law", "biology", "survival", "diplomacy", "bureaucracy"
            ],
            "skill_names": {
                "hacking": "Хакинг", "piloting": "Пилотирование", "negotiation": "Переговоры",
                "combat": "Бой", "stealth": "Скрытность", "technology": "Технологии",
                "medicine": "Медицина", "engineering": "Инженерия", "education": "Образование",
                "criminal": "Криминал", "law": "Право", "biology": "Биология",
                "survival": "Выживание", "diplomacy": "Дипломатия", "bureaucracy": "Бюрократия"
            },
            "age_ranges": [
                {"id": "young", "label": "Молодой (16-25)", "min": 16, "max": 25,
                 "effects": {"dexterity": 1, "endurance": 1, "intelligence": -1}},
                {"id": "adult", "label": "Взрослый (26-45)", "min": 26, "max": 45,
                 "effects": {}},
                {"id": "mature", "label": "Зрелый (46-65)", "min": 46, "max": 65,
                 "effects": {"intelligence": 1, "willpower": 1, "dexterity": -1}},
                {"id": "elder", "label": "Пожилой (66-80)", "min": 66, "max": 80,
                 "effects": {"willpower": 2, "intelligence": 1, "endurance": -2}},
            ],
            "presets": self.get_presets(),
            "point_budget": {"attributes": 40, "attr_min": 2, "attr_max": 10, "attr_base": 5,
                            "skills": 10, "skill_min": 0, "skill_max": 5},
        }

        additions = self.kb.get_file(citylife.FILE) or {}
        for key in ("origins", "formative_years", "specializations"):
            data[key] = list(data[key]) + additions.get(key, [])
        data["origins"].append(ghetto.ORIGIN)
        self._creation_data = data
        return data

    def get_presets(self) -> List[Dict]:
        return self.kb.get_character_presets()

    def create_character_from_preset(self, preset_id: str) -> Dict:
        presets = self.get_presets()
        preset = next((p for p in presets if p.get("id") == preset_id), None)
        if not preset:
            return {"error": f"Пресет {preset_id} не найден"}

        stats = preset.get("final_stats", {})
        attrs = dict(stats.get("attributes", {}))
        skills = dict(stats.get("skills", {}))
        resources = stats.get("starting_resources", {})
        derived = self._compute_derived_stats(attrs, skills)

        self._reset_campaign()
        self.state.character = {
            "name": "", "preset_id": preset_id,
            "preset_name": preset["name"],
            "description": preset.get("description", ""),
            "origin": preset.get("lifepath", {}).get("origin", ""),
            "origin_name": preset.get("lifepath", {}).get("origin_name", ""),
            "specialization": preset.get("lifepath", {}).get("specialization", ""),
            "age": preset.get("lifepath", {}).get("age", 30),
            "level": 1, "xp": 0, "xp_next": 1000,
            "attributes": attrs, "skills": skills,
            "derived": derived,
            "current_hp": derived["health_points"],
            "current_sanity": derived["sanity_points"],
            "credits": resources.get("credits", 50000),
            "roleplay_notes": preset.get("roleplay_notes", []),
            "story_hooks": preset.get("story_hooks", []),
        }
        self.state.character["formative_years"] = preset.get("lifepath", {}).get("formative", "")
        self._profile_labels()
        self.state.faction_reputation = dict(resources.get("reputation", {}))
        self._set_starting_location(preset.get("lifepath", {}).get("origin", ""))
        return self.state.character

    def _profile_labels(self):
        char = self.state.character
        if char.get("preset_id") and char["preset_id"] != "custom":
            preset = next((p for p in self.get_presets() if p["id"] == char["preset_id"]), {})
            char.setdefault("formative_years", preset.get("lifepath", {}).get("formative", ""))
            for key, row in zip(("origin", "formative_years", "specialization"),
                                citylife.profile(char, self.get_creation_data())):
                if row and not char.get(key + "_name"):
                    char[key + "_name"] = row["name"]

    def create_custom_character(self, data: Dict) -> Dict:
        """Create character from full custom creation data."""
        name = data.get("name", "Безымянный")
        age = data.get("age", 30)
        origin_id = data.get("origin", "ORIGIN_EARTH_SLUMS")
        formative_id = data.get("formative_years", "")
        spec_id = data.get("specialization", "SPEC_HACKER")
        backstory = data.get("backstory", "")

        # Base attributes from data or defaults
        attrs = data.get("attributes", {
            "strength": 5, "dexterity": 5, "intelligence": 5, "charisma": 5,
            "endurance": 5, "willpower": 5, "reflexes": 5, "tech_empathy": 5,
        })
        skills = data.get("skills", {})
        credits = data.get("credits", 50000)

        # Apply origin modifiers
        creation = self.get_creation_data()
        origin_data = next((o for o in creation["origins"] if o["id"] == origin_id), None)
        if origin_data:
            for ak, av in origin_data.get("attr_mods", {}).items():
                if ak in attrs: attrs[ak] = max(1, attrs[ak] + av)
            for sk, sv in origin_data.get("skill_mods", {}).items():
                skills[sk] = skills.get(sk, 0) + sv
            credits = origin_data.get("credits", credits)

        # Apply formative years modifiers
        fy_data = next((f for f in creation["formative_years"] if f["id"] == formative_id), None)
        if fy_data:
            for ak, av in fy_data.get("attr_mods", {}).items():
                if ak in attrs: attrs[ak] = max(1, attrs[ak] + av)
            for sk, sv in fy_data.get("skill_mods", {}).items():
                skills[sk] = skills.get(sk, 0) + sv

        # Apply specialization modifiers
        spec_data = next((s for s in creation["specializations"] if s["id"] == spec_id), None)
        spec_name = spec_data["name"] if spec_data else spec_id
        if spec_data:
            for sk, sv in spec_data.get("skill_mods", {}).items():
                skills[sk] = skills.get(sk, 0) + sv

        # Apply age modifiers
        for ar in creation["age_ranges"]:
            if ar["min"] <= age <= ar["max"]:
                for ak, av in ar.get("effects", {}).items():
                    if ak in attrs: attrs[ak] = max(1, attrs[ak] + av)
                break

        # Clean negative skills
        skills = {k: max(0, v) for k, v in skills.items() if v > 0}

        derived = self._compute_derived_stats(attrs, skills)

        origin_name = origin_data["name"] if origin_data else origin_id
        fy_name = fy_data["name"] if fy_data else formative_id

        self._reset_campaign()
        self.state.character = {
            "name": name, "preset_id": "custom",
            "preset_name": spec_name,
            "description": backstory,
            "origin": origin_id, "origin_name": origin_name,
            "formative_years": formative_id, "formative_years_name": fy_name,
            "specialization": spec_id, "specialization_name": spec_name,
            "age": age, "level": 1, "xp": 0, "xp_next": 1000,
            "attributes": attrs, "skills": skills,
            "derived": derived,
            "current_hp": derived["health_points"],
            "current_sanity": derived["sanity_points"],
            "credits": credits,
            "roleplay_notes": [], "story_hooks": [],
            "starting_equipment": spec_data.get("equipment", []) if spec_data else [],
        }

        # Set starting inventory from equipment
        if spec_data and spec_data.get("equipment"):
            for eq in spec_data["equipment"]:
                self.state.inventory.append({"name": eq, "qty": 1, "type": "equipment"})

        self._set_starting_location(origin_id)
        self._enforce_skill_caps()
        return self.state.character

    def _compute_derived_stats(self, attrs: Dict, skills: Dict) -> Dict:
        end = attrs.get("endurance", 5)
        str_ = attrs.get("strength", 5)
        wil = attrs.get("willpower", 5)
        ref = attrs.get("reflexes", 5)
        dex = attrs.get("dexterity", 5)
        return {
            "health_points": (end + str_) * 5,
            "sanity_points": wil * 10,
            "initiative": ref + dex,
            "defense": dex + skills.get("stealth", 0) // 2,
            "carry_capacity": str_ * 10,
        }

    def _set_starting_location(self, origin: str):
        o = origin.upper()
        if "EARTH" in o or "UNIQUE" in o:
            self.state.current_location = {"planet": "Земля", "city": "Нью-Токио", "district": "Индустриальный коридор", "place": ""}
        elif "LUNA" in o:
            self.state.current_location = {"planet": "Луна", "city": "Южнополярная колония", "district": "Старая дуга", "place": ""}
        elif "MARS" in o:
            self.state.current_location = {"planet": "Марс", "city": "Новый Бостон", "district": "Окружное кольцо", "place": ""}
        elif any(x in o for x in ["BELT","CERES","ASTEROID","VESTA","SALVAG","NOMAD","TRADER"]):
            self.state.current_location = {"planet": "Пояс астероидов", "city": "Станция Церера-Прайм", "district": "Шахтёрский квартал", "place": ""}
        elif any(x in o for x in ["GANYMEDE","EUROPA","TITAN","JUPITER","OUTER"]):
            self.state.current_location = {"planet": "Ганимед", "city": "Технохаб", "district": "Торговый квартал", "place": ""}
        else:
            self.state.current_location = {"planet": "Земля", "city": "Нью-Токио", "district": "Индустриальный коридор", "place": ""}
        self.state.current_location = normalize_location(self.state.current_location)

    def _set_local_start(self, geo, place):
        self.state.current_location = normalize_location({**dict(zip(citylife.GEO, geo)), "place": place})

    # ========== GAME ACTIONS ==========

    def capture_turn(self):
        fields = {key: value for key, value in vars(self).items() if key not in self._TURN_READ_ONLY_FIELDS}
        journal = getattr(fields.get("state"), "economic_ledger", {})
        return deepcopy(fields, economic_ledger.checkpoint_memo(journal))

    def restore_turn(self, checkpoint):
        for key in vars(self).keys() - self._TURN_READ_ONLY_FIELDS:
            delattr(self, key)
        vars(self).update(checkpoint)

    def resolve_ai_turn(self, action, response):
        if not isinstance(response, str) or not response.strip() or response.lstrip().startswith(("[ОШИБКА", "[AI вернул пустой ответ]")):
            raise AIResponseError("Ведущий не ответил. Ход отменён, его можно повторить.")
        try:
            parsed = self._parse_ai_response(response)
        except (TypeError, ValueError, AttributeError) as exc:
            raise AIResponseError("Ответ ведущего не удалось обработать. Ход можно повторить.") from exc
        if not parsed["narrative"].strip():
            raise AIResponseError("В ответе ведущего нет описания. Ход можно повторить.")
        return parsed, self._finalize_player_action(action, parsed)


    def _tick_world(self):
        # === WORLD SIMULATION TICK ===
        # A public feed is available regardless of the character's wallet.
        tier = 0 if self.state.orbit else self.get_player_influence_tier()["tier"]
        self.state.world_context = self.state.world_sim.tick(
            self.state.game_time, self.state.current_location, tier
        )

        # === WORLD TICKER — major events ===
        world_events = self.world_ticker.tick(self.state)
        if world_events:
            self.state.world_context["world_events"] = world_events
            # V5: Apply event effects to world (prices, lockdowns, etc.)
            current_h = _game_time_to_hours(self.state.game_time)
            for we in world_events:
                self.world_effects.apply_event_effects(we, current_h)

        # === CONSEQUENCES — check for delayed reactions ===
        turn = self.state.world_sim.turn_count
        triggered_consequences = self.consequences.check_consequences(turn)
        if triggered_consequences:
            self.state.world_context["consequences"] = triggered_consequences

        current_hours = _game_time_to_hours(self.state.game_time)
        income = self.property_income.tick(current_hours, self.property, self.state.character)
        if income:
            self.state.world_context["property_income"] = income
        return world_events, triggered_consequences

    def _finish_timed_action(self, action, narrative, minutes, dice=None):
        period = self.state.orbit.get("period")
        before = season.snapshot(self.state.corridor)
        self._finalize_player_action(action, {"narrative": narrative, "state_changes": {"_custom_time": minutes}})
        notice = season.receipt(self.state.corridor, before)
        if notice:
            if action.strip() in (corridor.PREFIX+"До следующего утра", corridor.PREFIX+season.WAIT):
                narrative = notice
            else:
                narrative += "\n\n"+notice
            self.state.conversation_history[-1]["content"] = narrative
        if supply.local(self.state) and period != self.state.orbit["period"]:
            reports = supply.feed(self.state)
            if reports:
                narrative += "\n\n" + reports[-1]["source"] + " · " + reports[-1]["text"]
                self.state.conversation_history[-1]["content"] = narrative
        self._tick_world()
        result = {"narrative": narrative, "game_state": self._get_client_state()}
        if dice:
            result["dice_results"] = dice
        return result

    def _prepare_player_action(self, action: str) -> Dict:
        """Single source of truth for pre-AI action rules (normal and streamed)."""
        if self.critical_shipment_active():
            return {"immediate": self._play_critical_shipment(action)}

        if ghetto.active(self.state):
            return {"immediate": ghetto.route(self, action.strip())}
        if action.strip().startswith(ghetto.PREFIX):
            return {"immediate": {"error":"Этот ход закрытой главы больше недоступен.", "game_state": self._get_client_state()}}

        opening = opening_flight.route(self, action.strip())
        if opening is not None:
            return {"immediate": opening}

        civil_review = lunar_service_review.route(self, action.strip())
        if civil_review is not None:
            return {"immediate": civil_review}

        cargo_duty = freight_watch.route(self, action.strip())
        if cargo_duty is not None:
            return {"immediate": cargo_duty}

        petition = restart_council.route(self, action.strip())
        if petition is not None:
            return {"immediate":petition}
        docket = garden_docket.route(self, action.strip())
        if docket is not None:
            return {"immediate": docket}
        cofund = ceres_treasury.route(self, action.strip())
        if cofund is not None:
            return {"immediate": cofund}
        shift = civic_shift.route(self, action.strip())
        if shift is not None:
            return {"immediate": shift}
        budget_read = public_accounts.route(self, action.strip())
        if budget_read is not None:
            return {"immediate": budget_read}
        company_read = ceres_company_accounts.route(self, action.strip())
        if company_read is not None:
            return {"immediate": company_read}
        board_mode = supply_scene.mode(action)
        if board_mode and self.state.phase == "playing" and not self.combat_engine.in_combat:
            # The GM may choose tone, but both normal/streamed UI paths print
            # the same untouched engine record and never advance the clock.
            return {"immediate": {"narrative": supply_scene.read(self, board_mode),
                                  "game_state": self._get_client_state()}}

        if district_incidents.requested(action.strip()) and not mvp.state_for(self.state):
            street = self._city_view() if not self.combat_engine.in_combat else None
            event = (street or {}).get("incident") or {}
            if district_incidents.RECOGNIZE.get(district_incidents.clean(action)) == "help":
                available = [a for a in event.get("actions", ()) if a["kind"] != "read"]
                if available:
                    return {"immediate": {
                        "narrative": "Как именно вмешаться? Время пока не прошло.",
                        "proposals": [a["label"] for a in available],
                        "game_state": self._get_client_state(),
                    }}
            option = district_incidents.matching(event, action.strip())
            if not option:
                titles = [a["title"] for a in event.get("actions", ())]
                hint = event.get("hint") or "Здесь нет доступного обращения по текущей очереди."
                return {"immediate": {"error": hint + (" Доступно: " + "; ".join(titles) if titles else ""),
                                      "game_state": self._get_client_state()}}
            zone = self.streets[tuple(self.state.current_location.get(f) for f in citylife.GEO)]
            area = households.district(self.state, zone)
            action = option["title"]
            result = district_incidents.apply(
                self.state, zone, area, option, continuity.record,
                citylife.day_at(self._campaign_minute()), minute=self._campaign_minute(),
            )
            if result is None:
                return {"immediate": {"error": "Смета изменилась; проверь текущие условия.",
                                      "game_state": self._get_client_state()}}
            self.state.conversation_history.append({"role":"user", "content":action})
            return {"immediate": self._finish_timed_action(action, *result)}

        routed = mvp.route(self, action.strip())
        if routed is not None:
            return {"immediate": routed}

        routed = orbit.route(self, action.strip())
        if routed is not None:
            return {"immediate": routed}

        if action.strip().startswith(heir_freight.PREFIX):
            result = heir_freight.act(self, self._campaign_minute(), action.strip())
            if not result:
                return {"immediate": {"error": "Нет действующего мандата, открытого окна или доступного способа оплаты.",
                                      "game_state": self._get_client_state()}}
            self.state.conversation_history.append({"role": "user", "content": action.strip().rsplit(" [", 1)[0]})
            return {"immediate": self._finish_timed_action(action.strip(), *result)}

        if (action.strip().casefold() == academic.SCENE_ACTION.casefold()
                and self.state.phase == "playing" and not self.combat_engine.in_combat):
            current = academic.view(self.state, self._campaign_minute())
            if current:
                return {"immediate": {"narrative": academic.scene(self.ai, current),
                                      "game_state": self._get_client_state()}}

        if action.strip().startswith(academic.PREFIX):
            result = None
            if self.state.phase == "playing" and not self.combat_engine.in_combat:
                result = academic.act(self.state, self._campaign_minute(), action.strip())
            if not result:
                return {"immediate": {"error": "Действие уже недоступно: проверь время, адрес и документы.", "game_state": self._get_client_state()}}
            self.state.conversation_history.append({"role": "user", "content": action.strip().rsplit(" [", 1)[0]})
            return {"immediate": self._finish_timed_action(action.strip(), *result)}

        if action.strip().startswith(engineer_job.PREFIX):
            result = None
            if self.state.phase == "playing" and not self.combat_engine.in_combat:
                result = engineer_job.act(self, action.strip())
            if not result:
                return {"immediate": {"error": "Проверь адрес, этап, цену и срок заявки.", "game_state": self._get_client_state()}}
            self.state.conversation_history.append({"role":"user", "content":action.strip()})
            return {"immediate": self._finish_timed_action(action.strip(), *result)}

        if action.strip().startswith(citylife.PREFIX):
            result = None
            if self.state.phase == "playing" and not self.combat_engine.in_combat:
                result = citylife.act(self.state, self.streets, self.get_creation_data(),
                                      self._campaign_minute(), action.strip(), self.add_xp)
            if not result:
                return {"immediate": {"error": "Адрес, смена или договорённость изменились.", "game_state": self._get_client_state()}}
            if self.state.corridor:
                self.state.corridor["revision"] += 1
            self.state.conversation_history.append({"role": "user", "content": action.strip()})
            settled = self._finish_timed_action(action.strip(), *result)
            minute = self._campaign_minute()
            paid_shift = local_payroll.settle(self.state, minute)
            paid_assignment = local_payroll.settle_assignment(self.state, minute)
            if paid_shift or paid_assignment:
                settled["game_state"] = self._get_client_state()
            return {"immediate": settled}

        if self.state.corridor:
            data = self.kb.get_file(corridor.FILE)
            text = action.strip()
            if text.startswith(corridor.PREFIX):
                outcome = None if self.combat_engine.in_combat else corridor.act(
                    self.state, data, self._campaign_minute(), text)
                if not outcome and not self.combat_engine.in_combat:
                    outcome = season.act(self.state, data, self._campaign_minute(), text[len(corridor.PREFIX):])
                if not outcome and not self.combat_engine.in_combat:
                    outcome = neighborhood.act(self.state, data, self._campaign_minute(), text)
                if not outcome:
                    return {"immediate": {"error": "Действие района сейчас недоступно.", "game_state": self._get_client_state()}}
                self.state.conversation_history.append({"role": "user", "content": text})
                return {"immediate": self._finish_timed_action(text, *outcome)}
            verbs = self.kb.get_file(critical_shipment.CONTENT_FILE)["actions"].values()
            view = self._critical_shipment_view()
            if text in verbs and (not view or text not in view["actions"] or self.combat_engine.in_combat):
                return {"immediate": {"error": "Нужны действующий наряд и доступ к стенду.", "game_state": self._get_client_state()}}

        self.state.conversation_history.append({"role": "user", "content": action})

        # === V7: COMBAT ROUTING — if in combat, handle combat turn ===
        if self.combat_engine.in_combat:
            return {"immediate": self._process_combat_turn(action)}

        shipment = self._critical_shipment_view()
        if shipment and shipment.get("background") and action.strip() in shipment["actions"]:
            content = self.kb.get_file(critical_shipment.CONTENT_FILE)
            progress = self.state.critical_shipment
            progress["contact"] = True
            result = critical_shipment.play_action(progress, content, action, self._check_shipment_measurement)
            return {"immediate": self._finish_timed_action(action, result["narrative"], result["minutes"], result.get("dice_results"))}
        if action.strip().casefold() == "подождать сутки":
            return {"immediate": self._finish_timed_action(action, "Прошли одни игровые сутки.", 24 * 60)}

        if mvp.state_for(self.state):
            # In the closed playtest, only explicit actions change the world.
            # Unmatched free text is narration, not a legacy heuristic or a new quest.
            ConversationManager.manage_history(self.state.conversation_history)
            return {
                "mechanical_result": None, "mech_action_result": None,
                "subsystem_result": None, "world_events": [],
                "triggered_consequences": [], "income_result": None,
            }

        # === V7: SUBSYSTEM TRIGGER — detect hacking/investigation/crafting/combat ===
        subsystem = detect_subsystem_trigger(action)
        subsystem_result = None
        if subsystem:
            subsystem_result = self._handle_subsystem_trigger(subsystem, action)
            # If combat was started, route to combat
            if subsystem_result and subsystem_result.get("combat_started"):
                return {"immediate": subsystem_result}

        mechanical_result = self._check_mechanical_action(action)

        # === V6: DETECT BUY/SELL/TRAVEL MECHANICAL ACTIONS ===
        mech_action = detect_mechanical_action(action)
        mech_action_result = None
        if mech_action:
            mech_action_result = self._handle_mechanical_action(mech_action)

        # === V6: CONVERSATION MANAGEMENT — compress old history ===
        ConversationManager.manage_history(self.state.conversation_history)

        world_events, triggered_consequences = self._tick_world()

        # === V5: WORLD EFFECTS CONTEXT — active price mods, lockdowns ===
        current_hours = _game_time_to_hours(self.state.game_time)
        active_fx = self.world_effects.get_active_effects_summary(current_hours)
        if active_fx:
            self.state.world_context["active_world_effects"] = active_fx

        # === V5: QUEST CHAIN — check if player should be offered one ===
        # Offer every 5-10 game-days (120-240 hours)
        if not hasattr(self, '_last_chain_offer_h'):
            self._last_chain_offer_h = current_hours - random.randint(100, 200)
        chain_cooldown = random.randint(120, 240)
        if not self.active_chain and (current_hours - self._last_chain_offer_h) >= chain_cooldown:
            available = get_available_chains(
                self.state.character.get("level", 1),
                self.state.character.get("credits", 0),
                self.state.faction_reputation)
            # Filter out completed chains
            available = [c for c in available if c["id"] not in self.completed_chains]
            if available:
                offer = random.choice(available)
                self.state.world_context["chain_offer"] = offer
                self._last_chain_offer_h = current_hours

        # === Maybe generate procedural quest (every 2-5 game-days) ===
        if not hasattr(self, '_last_quest_gen_h'):
            self._last_quest_gen_h = current_hours - random.randint(30, 80)
        quest_cooldown_h = random.randint(48, 120)  # 2-5 days
        if (current_hours - self._last_quest_gen_h) >= quest_cooldown_h and len(self.state.active_quests) < 5:
            pq = self.quest_generator.generate_quest(
                player_level=self.state.character.get("level", 1),
                location=self.state.current_location,
                faction_standings=self.state.faction_reputation,
            )
            self.state.active_quests.append(pq)
            self._last_quest_gen_h = current_hours
            self.state.world_context["new_quest"] = pq

        return {
            "mechanical_result": mechanical_result,
            "mech_action_result": mech_action_result,
            "subsystem_result": subsystem_result,
            "world_events": world_events,
            "triggered_consequences": triggered_consequences,
            "income_result": self.state.world_context.get("property_income"),
        }

    def _finalize_player_action(self, action: str, parsed: Dict) -> Dict:
        """Apply the shared post-AI effects once for normal and streamed turns."""
        self.state.conversation_history.append({"role": "assistant", "content": parsed["narrative"]})
        self.state.session_events.append({
            "time": dict(self.state.game_time),
            "action": action[:100], "result": parsed["narrative"][:100],
        })
        # Game actions supply their own duration. Plain narration takes ten minutes.
        time_mins = parsed.get("state_changes", {}).get("_custom_time", 10)
        self._advance_time(minutes=time_mins)

        # === V7: PROPER XP → LEVEL UP ===
        xp_to_add = parsed.get("state_changes", {}).get("_xp_to_add", 0)
        level_up_info = None
        if xp_to_add and xp_to_add > 0:
            level_up_info = process_xp_gain(self.state.character, xp_to_add)

        # === V7: HP=0 DEFEAT CHECK (fail-forward, no permadeath) ===
        defeat_result = None
        if self.state.character.get("current_hp", 1) <= 0:
            defeat_result = apply_defeat(
                self.state.character, self.state.inventory,
                self.state.game_time, self.state.current_location
            )

        return {"level_up": level_up_info, "defeat": defeat_result}

    def process_player_action(self, action: str) -> Dict:
        checkpoint = self.capture_turn()
        try:
            return self._process_player_action(action)
        except AIResponseError as exc:
            self.restore_turn(checkpoint)
            return {"error": str(exc), "game_state": self._get_client_state()}
        except Exception:
            self.restore_turn(checkpoint)
            raise

    def _process_player_action(self, action: str) -> Dict:
        prepared = self._prepare_player_action(action)
        if "immediate" in prepared:
            return prepared["immediate"]
        mechanical_result = prepared["mechanical_result"]
        mech_action_result = prepared["mech_action_result"]
        subsystem_result = prepared["subsystem_result"]
        world_events = prepared["world_events"]
        triggered_consequences = prepared["triggered_consequences"]
        income_result = prepared["income_result"]

        system_prompt = self._build_system_prompt(action, mechanical_result,
                                                   mech_action_result, subsystem_result)
        mvp_narration = mvp.state_for(self.state) is not None
        ai_response = self.ai.generate(
            system_prompt=system_prompt,
            messages=self.state.conversation_history[-(4 if mvp_narration else 12):],
            **({"max_tokens": 96} if mvp_narration else {}),
        )
        parsed, finalized = self.resolve_ai_turn(action, ai_response)
        level_up_info = finalized["level_up"]
        defeat_result = finalized["defeat"]

        return {
            "narrative": parsed["narrative"],
            "dice_results": mechanical_result,
            "state_changes": parsed.get("state_changes", {}),
            "game_state": self._get_client_state(),
            "world_events": [e["text"] for e in world_events] if world_events else [],
            "consequences": [c["text"] for c in triggered_consequences] if triggered_consequences else [],
            "new_quest": self.state.world_context.get("new_quest"),
            "rep_changes": self.state.world_context.get("rep_changes", ""),
            "chain_offer": self.state.world_context.get("chain_offer"),
            "mechanical_action": mech_action_result,
            "property_income": income_result,
            "defeat": defeat_result,
            "level_up": level_up_info,
            "subsystem": subsystem_result,
        }

    def _check_mechanical_action(self, action: str) -> Optional[Dict]:
        """Detect skill checks from player action text. Real 2d6 + skill + attr vs DC."""
        action_lower = action.lower()

        # === EXPANDED TRIGGER TABLE ===
        # Format: list of trigger words → (skill, attribute, base_dc)
        SKILL_TRIGGERS = [
            # Hacking / Tech
            (["взломать", "хакнуть", "hack", "взлом", "подключиться к сети",
              "обойти защиту", "обойти систему", "проникнуть в систему", "перехватить сигнал",
              "расшифровать", "дешифровать", "подобрать пароль", "вскрыть терминал"],
             "hacking", "intelligence", 9),
            # Persuasion / Negotiation
            (["убедить", "уговорить", "договориться", "торговаться", "переговор",
              "торгуюсь", "предложить сделку", "уломать", "разжалобить", "мотивировать",
              "дипломатия", "успокоить", "уладить", "помирить", "польстить"],
             "negotiation", "charisma", 8),
            # Deception / Manipulation
            (["обмануть", "соврать", "блефовать", "ввести в заблуждение", "притвориться",
              "выдать себя за", "прикинуться", "подделать", "обман", "блеф", "манипулировать"],
             "criminal", "charisma", 9),
            # Stealth
            (["красться", "прятаться", "скрыться", "незаметно", "тихо пройти",
              "спрятаться", "затаиться", "stealth", "замаскироваться", "стелс",
              "проскользнуть", "прокрасться", "пролезть незаметно", "пробраться"],
             "stealth", "dexterity", 8),
            # Combat (melee)
            (["ударить", "атаковать", "врезать", "пробить", "бить кулаком",
              "сбить с ног", "схватить", "борьба", "рукопашн"],
             "combat", "strength", 8),
            # Combat (ranged)
            (["стрелять", "выстрелить", "прицелиться", "открыть огонь", "пальнуть",
              "снять прицелом", "обстрелять"],
             "combat", "dexterity", 8),
            # Medicine
            (["лечить", "перевязать", "оказать помощь", "остановить кровь", "реанимир",
              "ввести лекарство", "медпомощь", "операци", "хирург", "диагноз", "вылечить"],
             "medicine", "intelligence", 8),
            # Engineering / Repair
            (["чинить", "починить", "ремонт", "отремонтировать", "собрать", "разобрать",
              "перепаять", "перенастроить", "модифицировать", "улучшить", "инженер"],
             "engineering", "intelligence", 8),
            # Piloting
            (["пилотировать", "за штурвал", "управлять кораблём", "манёвр", "уклон",
              "посадить корабль", "взлететь", "сесть за руль", "лететь", "вести корабль"],
             "piloting", "reflexes", 8),
            # Investigation / Perception
            (["осмотреть", "обыскать", "исследовать", "изучить", "найти улик",
              "заметить", "внимательно посмотреть", "прислушаться", "понюхать",
              "проверить", "обследовать", "разведать", "высматривать", "разглядеть"],
             "education", "intelligence", 7),
            # Stealing / Pickpocket
            (["украсть", "стащить", "обчистить", "вытащить из кармана", "карманн",
              "своровать", "подрезать кошелёк", "взять без спросу", "слямзить"],
             "criminal", "dexterity", 9),
            # Interrogation / Interview
            (["допросить", "расспросить", "выведать", "выбить информацию", "надавить",
              "запугать", "угрожать", "шантажировать", "припугнуть", "устрашить"],
             "diplomacy", "charisma", 8),
            # Intimidation
            (["запугать", "угрожать", "шантажировать", "припугнуть", "устрашить",
              "надавить силой", "навести страх"],
             "combat", "charisma", 9),
            # Survival
            (["выживать", "развести костёр", "найти воду", "ориентироваться",
              "выживание", "спрятать следы", "найти путь", "следопыт"],
             "survival", "endurance", 7),
            # Technology
            (["проанализировать", "сканировать", "запрограммировать", "настроить прибор",
              "идентифицировать", "подключить", "технологи"],
             "technology", "intelligence", 7),
            # Lockpicking / Physical bypass
            (["вскрыть замок", "отмычка", "открыть дверь", "выломать", "взломать замок",
              "подобрать ключ", "открыть без ключа"],
             "criminal", "dexterity", 8),
            # Acrobatics / Athletics
            (["перепрыгнуть", "перелезть", "забраться", "карабкаться", "уклониться",
              "увернуться", "кувырок", "сальто", "акробат", "бежать", "спрыгнуть"],
             "survival", "dexterity", 7),
        ]

        # === CONTEXT-AWARE DIFFICULTY ===
        loc = self.state.current_location
        dist_data = self.galaxy_map.get_district(
            loc.get("planet",""), loc.get("city",""), loc.get("district",""))
        security = "medium"
        if dist_data:
            security = dist_data.get("security", "medium")

        # Security → DC modifier (softer: max +3)
        security_dc_mod = {
            "none": -2, "low": -1, "medium": 0, "high": +1, "very_high": +2, "maximum": +3
        }.get(security, 0)

        # Player level → DC scaling (slower: +1 every 4 levels, max +2)
        level = self.state.character.get("level", 1)
        level_dc_mod = min(level // 4, 2)

        for triggers, skill, attr, base_dc in SKILL_TRIGGERS:
            for trigger in triggers:
                if trigger in action_lower:
                    sv = self.state.character.get("skills", {}).get(skill, 0)
                    av = self.state.character.get("attributes", {}).get(attr, 5)

                    # Context-aware DC
                    dc = base_dc + level_dc_mod
                    # Security affects stealth, hacking, criminal checks
                    if skill in ("stealth", "hacking", "criminal"):
                        dc += security_dc_mod

                    # Apply psychology modifiers
                    psych_mod = PsychologySystem.get_skill_modifier(self.state.character)
                    if skill in ("negotiation", "diplomacy"):
                        psych_mod = PsychologySystem.get_social_modifier(self.state.character)
                    sv = max(0, sv + psych_mod)

                    # Apply companion bonuses
                    comp_bonuses = self.get_companion_bonuses()
                    comp_bonus = comp_bonuses.get(skill, 0)
                    sv = sv + comp_bonus

                    # Apply implant bonuses
                    implant_bonus = self._get_implant_bonus(skill)
                    sv = sv + implant_bonus

                    result = self.dice.skill_check(sv, av, dc)
                    result["skill"] = skill
                    result["attribute"] = attr
                    result["trigger"] = trigger
                    if psych_mod != 0: result["psych_modifier"] = psych_mod
                    if comp_bonus != 0: result["companion_bonus"] = comp_bonus
                    if implant_bonus != 0: result["implant_bonus"] = implant_bonus
                    if security_dc_mod != 0: result["security_mod"] = security_dc_mod
                    return result
        return None

    def _get_implant_bonus(self, skill: str) -> int:
        """Get bonus from installed implants for a skill."""
        bonus = 0
        for item in self.state.inventory:
            if item.get("installed") and item.get("category") == "implants":
                for mod_skill, mod_val in item.get("skill_bonuses", {}).items():
                    if mod_skill == skill:
                        bonus += mod_val
        return bonus

    def _build_system_prompt(self, action: str, dice_result: Optional[Dict] = None,
                             mech_result: Optional[Dict] = None,
                             subsystem_result: Optional[Dict] = None) -> str:
        char = self.state.character
        loc = self.state.current_location
        brief = mvp.prompt(self) if not (dice_result or mech_result or subsystem_result) else None
        if brief:
            return brief
        kb_context = self.kb.get_relevant_context(action, max_tokens=1200)
        wc = self.state.world_context  # world sim tick results
        academic_case = academic.view(self.state, self._campaign_minute())

        # ─── CORE IDENTITY (always included, ~400 chars) ───
        parts = [
            "# ТЫ — ИИ ГМ текстовой RPG «NEXUS». Научная фантастика, 2387 год.",
            "Токио, Земля, Луна и Марс в 2387 году. FTL редок и применяется в стратегических операциях. "
            "Для местных рейсов используется обычный транспорт. Магия редка и ограничена правилами мира.",
            "",
            "## ПРАВИЛА ПИСЬМА:",
            "МИНИМУМ 3-4 АБЗАЦА текста в КАЖДОМ ответе. Пиши ПОДРОБНО и КИНЕМАТОГРАФИЧНО.",
            "Каждый абзац: 3+ предложения. Описывай окружение, атмосферу, звуки, запахи.",
            "ОБЯЗАТЕЛЬНО: 3+ сенсорных деталей (свет/звук/запах/тактильность/температура/вкус воздуха), "
            "2+ конкретных названий из мира (бренды/вывески/модели техники), "
            "1 фоновое действие (что делают другие вокруг), 1 неожиданная деталь.",
            "Для новых NPC придумай имя, внешность и манеру речи. У известных персонажей сохраняй их роль и знания.",
            "Диалоги NPC: 2-3 фразы минимум, с характерной речью и эмоциями. Не одна строчка!",
            "Выбирай тон по цели героя и конкретной обстановке. Мирный быт, исследование, драма и нуар возможны. Обычное дело может закончиться спокойно.",
            "ЗАПРЕЩЕНО: короткие ответы менее 3 абзацев, сухие описания, безымянные NPC, мысли/чувства игрока, повтор вариантов.",
            "",
        ]

        if academic_case and academic_case["role"] in ("trainee", "clerk"):
            parts.append("## Слушание: «Кому принадлежит работа?»")
            parts.append("Не выдумывай новые документы, решения комиссии, права на практику или результаты действий по делу. "
                         "Для дела действуют только кнопки и приведённые факты.")
            parts.append(academic.facts(academic_case))
            if academic_case.get("evidence"):
                parts.append("Известный герою документ: " + academic_case["evidence"])

        freight = heir_freight.view(self, self._campaign_minute())
        if freight:
            parts.append("Подтверждённые факты о совете: " + heir_freight.facts(freight))
            parts.append("Не выдумывай оплату, мандаты и приёмку. Кошелёк и бюджет компании не взаимозаменяемы.")

        # ─── WORLD CONTEXT (conditional, ~200 chars) ───
        if wc:
            wc_parts = []
            if wc.get("atmosphere"): wc_parts.append(f"Атмосфера: {wc['atmosphere']}")
            if wc.get("background_npcs"): wc_parts.append(f"Фон: {wc['background_npcs']}")
            if wc.get("news"): wc_parts.append(f"Радиофон (не подтверждает местные события): {wc['news'][0]}")
            if wc.get("rumors"): wc_parts.append(f"Слух: {wc['rumors'][0]}")
            if wc_parts:
                parts.append("## МИР СЕЙЧАС (впиши в сцену!):")
                parts.extend(wc_parts)
                parts.append("")

        # ─── CHARACTER + LOCATION (always, ~500 chars) ───
        attrs_compact = ", ".join(f"{k[:3]}:{v}" for k, v in char.get("attributes", {}).items())
        skills_compact = ", ".join(f"{k}:{v}" for k, v in char.get("skills", {}).items() if v > 0)
        parts += [
            f"## ПЕРСОНАЖ: {char.get('name','?')} | Lv{char.get('level',1)} | HP:{char.get('current_hp',50)}/{char.get('derived',{}).get('health_points',50)} | ₡{char.get('credits',0):,}",
            f"Рассудок:{char.get('current_sanity',50)} Стресс:{char.get('stress',0)} Человечность:{char.get('humanity',50)}",
            f"Атр: {attrs_compact}",
            f"Навыки: {skills_compact}",
            f"Происхождение: {char.get('origin_name', char.get('origin', '?'))} | Спец: {char.get('specialization_name', char.get('specialization', '?'))}",
            f"## ГДЕ: {' > '.join(str(value) for value in (loc.get('planet'), loc.get('country'), loc.get('city'), loc.get('district')) if value)} | {self._format_game_time()}",
        ]
        if self.state.ghetto and self.state.ghetto["outcome"]:
            chapter = self.state.ghetto
            parts.append("## УЖЕ СЛУЧИЛОСЬ В ИСТОРИИ ГЕРОЯ")
            parts.append("Герой начал историю в 12 лет. Личный талон не даёт права наниматься, подписывать за район или сбывать документы.")
            parts.extend(chapter["journal"][-4:])
            parts.append("Не отменяй эти факты задним числом. Продолжай обычную симуляцию района.")

        # Character-sheet facts stay in context after the opening scene leaves chat history.
        biography = char.get("description") or ""
        formative = char.get("formative_years_name")
        if formative:
            parts.append(f"Годы становления: {formative}")
        if isinstance(biography, str) and biography.strip():
            parts.append(f"Биография героя: {biography.strip()[:1200]}")
        parts.extend(origin_context.prompt(char))
        opening = opening_flight.view(self)
        if opening:
            parts.append("Открытая возможность: " + opening["text"])
            parts.extend(a["title"] for a in opening["actions"])
            parts.append("Вылет не был подтверждён. Только явное действие игрока может подтвердить вахту; она добровольная.")
        for key, label in (("roleplay_notes", "Черты героя"), ("story_hooks", "Возможные личные истории")):
            notes = char.get(key)
            if isinstance(notes, list):
                summary = " / ".join(note[:160] for note in notes[:3] if isinstance(note, str))
                if summary:
                    parts.append(f"{label}: {summary}")
        parts.append("Личные сведения доступны NPC только при знакомстве или другом источнике. "
                     "Игрок сам выбирает, касаться ли личной истории.")
        board = calendar_sim.public_notice(self.state.regional_calendar, loc)
        if board:
            parts.append("Видимая местная сводка · " + board["text"])
        shipment = self._critical_shipment_view()
        if shipment and shipment.get("background"):
            parts.append(f"Местная сводка о поставке: {shipment['status']}. Герой может заняться другим делом.")
        if self.state.corridor:
            visible = self._corridor_view()
            parts.extend([visible["role"], visible["tone"], visible["scope"], visible["look"], visible["dispatch"]])
            parts.extend(s["source"] + " · " + s["setup"] for s in visible["scenes"])
            parts.extend(visible["journal"][-2:])
            local = visible["neighborhood"]
            parts.extend(filter(None, [local["market"], local["notice"], local["task"], *local["people"]]))
            current = visible.get("season")
            if current:
                parts.extend([current["summary"], current["prices"], current["finish"]])
                if current["card"]:
                    parts.append(current["card"]["source"] + " · " + current["card"]["setup"])
                parts.extend(current["history"][-2:])
            parts.append("Сведения ограничены этими источниками. Слухи передавай как слухи. "
                         "Только движок меняет состояние района, время, доступ и маршрут. "
                         "Не описывай успех действия без результата движка. Не выдавай [STATE].")
        parts.extend(orbit.prompt(self, action))
        parts.extend(r["source"] + " · " + r["text"] for r in ghetto.public_feed(self.state, self._campaign_minute()))
        parts.extend(lunar_filters.prompt(self.state))
        if lunar_service_review.options(self):
            parts.append("В мастерской Лунной перемычки герой вправе подать подтверждение реальной задержки. "
                         "Решает гражданская смена на ближайшем расчёте; заявка не является приказом, "
                         "выдачей модуля или правом распоряжаться грузом.")
        parts.extend(solar_exchange.prompt(self.state))
        if restart_council.options(self):
            parts.append("Совет Белого Сада принимает петицию увеличить запас при следующем расчёте. "
                         "Герой может только подать петицию; решение и проводки выполняет движок.")
        options = freight_watch.options(self)
        if options:
            parts.append("Порт: доступна оплачиваемая сверка уже принятого груза. Это не право распоряжаться рейсом или грузом.")
            if any(row["action"].startswith(freight_watch.PRACTICUM_PREFIX) for row in options):
                parts.append("Практикант сверяет телеметрию под надзором. Только штатный наставник подписывает ведомость.")
            parts.extend(row["title"] for row in options)
        cargo_news = market_network.feed(self.state)
        if cargo_news:
            parts.append("Подтверждённый грузовой бюллетень: " + cargo_news[-1]["text"])
        parts.extend(civic_shift.note(civic_shift.view(self)))
        regional = households.regional_feed(self.state)
        if regional:
            parts.append(regional[-1]["source"] + " · подтверждено: " + regional[-1]["text"])
        if loc.get("place"):
            parts.append("Текущее место · " + loc["place"])
        order = engineer_job.view(self.state, self.streets, self._campaign_minute())
        if order:
            timer = order["minutes_left"]
            parts.append(f"Заявка · {order['step']} · {order['address']}. " +
                         ("Отсчёт начнётся после принятия." if timer is None else f"Осталось {timer} мин."))
        elif self.state.citylife.get("dispatch"):
            parts.append(self.state.citylife["dispatch"])
        street = self._city_view()
        if street:
            life = street["life"]
            if life["job"] or life["diary"]:
                parts.append("Личная память героя. Другие люди не знают её автоматически. Учитывай срок договора.")
                parts.extend(filter(None, [life["job"], *life["diary"][-3:]]))
            if life.get("case"):
                parts.append(life["case"])
            if life.get("report") and not regional:
                parts.append(life["report"])
        if street and street["rooms"]:
            parts.extend(filter(None, [street["look"], street["task"]]))
            district = street.get("community", {})
            parts.extend(district.get("bulletin", [])[-1:])
            pressure = street.get("incident", {})
            if pressure.get("current"):
                parts.append("Публичная доска предприятий · " + pressure["current"]["public"])
                if pressure.get("witness"):
                    parts.append(pressure["witness"])
                parts.append("Доступные подтверждённые варианты · " +
                             "; ".join(x["title"] for x in pressure["actions"]))
                parts.append("Не называй слова дежурного фактом закрытия заявки. Утверждай итоги только из расчёта.")
            if pressure.get("receipts"):
                parts.append("Подтверждённая сводка района · " + pressure["receipts"][-1]["text"])

            if district.get("visit"):
                parts.extend(street["people"])
                parts.extend(district["visit"])
                parts.append("Сведения о доме известны участникам разговора. Состояние семьи меняет только движок.")
            if any(room["current"] for room in street["rooms"]):
                parts.append("Помещение — " + loc["place"] + ". Присутствуют только люди текущей смены.")
                parts.extend(street["people"])
                parts.append("Договорённости, выплаты и доверие изменяет движок через кнопки города.")
        # Galaxy map context (short)
        gm_ctx = self.galaxy_map.get_prompt_context(loc)
        if gm_ctx:
            parts.append(gm_ctx[:300])
        parts.append("")

        # ─── DICE RESULT (conditional, ~200 chars) ───
        if dice_result:
            result_word = "УСПЕХ" if dice_result['success'] else "ПРОВАЛ"
            parts.append(f"## 🎲 БРОСОК: {dice_result['skill']}+{dice_result['attribute']} = {dice_result['result']} vs DC{dice_result['difficulty']} → **{result_word}** ({dice_result['quality']})")
            parts.append("")

        # ─── MECHANICAL RESULT (conditional, ~200 chars) ───
        if mech_result:
            parts.append("## ⚙️ МЕХАНИКА (уже применено):")
            mt = mech_result.get("type", "")
            if mt == "buy" and mech_result.get("success"):
                parts.append(f"✅ Купил: {mech_result['bought']} за ₡{mech_result['price']}. Осталось: ₡{mech_result['credits_left']}")
            elif mt == "buy":
                parts.append(f"❌ Не купил: {mech_result.get('error','?')}")
            elif mt == "sell" and mech_result.get("success"):
                parts.append(f"✅ Продал: {mech_result['sold']} за ₡{mech_result['earned']}")
            elif mt in ("travel", "travel_planet") and mech_result.get("success"):
                parts.append(f"✅ Перемещение: → {mech_result.get('to', mech_result.get('to_planet','?'))}")
                enc = mech_result.get("encounter")
                if enc: parts.append(f"⚠️ Встреча: {enc.get('text','')[:80]}")
            elif mech_result.get("error"):
                parts.append(f"❌ {mech_result['error']}")
            parts.append("Описывай только подтверждённый результат механики.")
            parts.append("")

        # ─── SUBSYSTEM (conditional, ~100 chars) ───
        if subsystem_result:
            parts.append(f"## 🔧 {subsystem_result.get('system','').upper()}: {subsystem_result.get('narrative','')[:120]}")
            parts.append("")

        # ─── COMBAT (conditional, ~200 chars) ───
        combat_ctx = self.combat_engine.get_prompt_context()
        if combat_ctx:
            parts.append(combat_ctx)
            parts.append("")

        # ─── QUESTS (conditional, ~200 chars) ───
        all_quests = self.state.active_quests
        if all_quests:
            parts.append("## КВЕСТЫ: " + " | ".join(f"{q.get('title','?')}" for q in all_quests[:4]))

        # ─── QUEST CHAIN (conditional, ~200 chars) ───
        if self.active_chain:
            chain_id = self.active_chain.get("chain_id")
            stage_idx = self.active_chain.get("current_stage", 0)
            stage = get_chain_stage(chain_id, stage_idx)
            if stage:
                parts.append(f"## СЮЖЕТ: «{stage['chain_name']}» ({stage['stage_num']}/{stage['total_stages']}): {stage['title']}")
                parts.append(f"Цели: {', '.join(stage.get('objectives', []))}")
                if stage.get("branching"): parts.append("⚠️ КЛЮЧЕВОЙ ВЫБОР!")
                parts.append("")

        # ─── NPC CONTEXT (conditional, ~400 chars) ───
        npc_context = self.state.npc_registry.get_prompt_context(limit=5)
        if npc_context:
            parts.append(npc_context)
            parts.append("")

        # ─── UNIQUE NEARBY NPCs (conditional, ~300 chars) ───
        current_planet = loc.get("planet", "")
        current_city = loc.get("city", "")
        nearby_npcs = [n for n in UNIQUE_NPCS
                       if current_planet in n.get("location", "") or current_city in n.get("location", "")
                       or "Любой" in n.get("location", "") or "Меняет" in n.get("location", "")]
        if nearby_npcs and not self.state.corridor and not (street and street["people"]):
            hour = self.state.game_time.get("hour", 12)
            time_period = "day" if 6 <= hour < 22 else "night"
            parts.append(f"## NPC РЯДОМ ({hour:02d}:00):")
            for npc in nearby_npcs[:3]:
                activity = npc.get("schedule", {}).get(time_period, "?")
                parts.append(f"• {npc['name']} ({npc['role']}): {activity}")
            parts.append("")

        # ─── COMPANIONS (conditional, ~200 chars) ───
        if self.active_companions:
            parts.append("## ГРУППА:")
            for cs in self.active_companions[:3]:
                comp = get_companion_by_id(cs["id"])
                if comp:
                    parts.append(f"• {comp['name']} «{comp['nickname']}» — {comp['type']}, лояльность {cs.get('loyalty',50)}%")
            parts.append("Компаньоны КОММЕНТИРУЮТ и РЕАГИРУЮТ!")
            parts.append("")

        # ─── INVENTORY (always, ~200 chars) ───
        if self.state.inventory:
            inv_compact = ", ".join(f"{i.get('name','?')}x{i.get('qty',1)}" for i in self.state.inventory[:8])
            parts.append(f"## ИНВЕНТАРЬ: {inv_compact}")
            parts.append("")

        # ─── REPUTATION / PSYCHOLOGY (conditional, ~150 chars) ───
        if self.state.faction_reputation:
            rep_compact = ", ".join(f"{k}:{v:+d}" for k, v in self.state.faction_reputation.items() if v != 0)
            if rep_compact:
                parts.append(f"## РЕПУТАЦИЯ: {rep_compact}")

        rep_summary = self.state.world_context.get("rep_changes", "")
        if rep_summary:
            parts.append(f"Изменение: {rep_summary}")

        psych_ctx = PsychologySystem.get_prompt_context(self.state.character)
        if psych_ctx:
            parts.append(psych_ctx[:200])
        parts.append("")

        # ─── WORLD EFFECTS (conditional, ~150 chars) ───
        active_fx = self.state.world_context.get("active_world_effects", [])
        if active_fx:
            parts.append("## МИРОВЫЕ ЭФФЕКТЫ: " + "; ".join(f"{fx['effect']}:{fx['value']}" for fx in active_fx[:3]))
            if self.world_effects.is_martial_law(): parts.append("⚠️ ВОЕННОЕ ПОЛОЖЕНИЕ!")
            parts.append("")

        # ─── KB REFERENCE (conditional, reduced to 1500 chars) ───
        if kb_context:
            parts += ["## СПРАВКА. Только терминология. События и права подтверждает движок.", kb_context[:1500], ""]

        # ─── INFLUENCE TIER (always, ~60 chars) ───
        tier_info = self.get_player_influence_tier()
        parts.append(f"Финансовая категория {tier_info['tier']}/3. Деньги сами по себе не дают полномочий. "
                     "Учитывай роль, доверие нужных людей, местные права и доступные ресурсы.")

        # ─── RECENT EVENTS (conditional, ~200 chars) ───
        if self.state.session_events:
            recent = " | ".join(e.get("action", "?")[:30] for e in self.state.session_events[-4:])
            parts.append(f"Недавно: {recent} — НЕ ПОВТОРЯЙ, двигай вперёд!")

        # ─── SUBSYSTEM STATUS (conditional, ~200 chars) ───
        for sys in [self.hacking, self.investigation, self.companions, self.ship, self.property]:
            ctx = sys.get_prompt_context()
            if ctx:
                parts.append(ctx)

        # ─── CHAIN OFFER / NEW QUEST (conditional) ───
        chain_offer = self.state.world_context.get("chain_offer")
        if chain_offer:
            parts.append(f"🆕 Доступна линия: «{chain_offer['name']}» — намекни через NPC")

        new_q = self.state.world_context.get("new_quest")
        if new_q:
            parts.append(f"🆕 Квест: «{new_q['title']}» — намекни")

        # ─── NEWS (conditional, ~100 chars) ───
        if self.state.world_sim.news_history:
            parts.append(f"Фон-новости: {self.state.world_sim.news_history[-1][:80]}")

        parts.append("")
        parts.append("Пиши на русском. ПОДРОБНАЯ кинематографичная сцена МИНИМУМ 3-4 абзаца + варианты.")
        parts.append("Каждый абзац — 3+ предложений. Описывай обстановку, людей, звуки, свет, атмосферу.")

        # ─── ВАРИАНТЫ ДЕЙСТВИЙ (always, ~250 chars) ───
        parts += [
            "",
            "## В КОНЦЕ — 6 вариантов + свободный:",
            "**Что будешь делать?**",
            "1–6. Разные уместные занятия с учётом цели героя, включая бытовые и возможность уйти. 7. Свой вариант.",
            "",
        ]

        parts.append("Ведущий только описывает сцену и предлагает действия. "
                     "Все изменения подтверждает движок. Не выдавай [STATE], награды, перемещения и пропуски времени.")
        return "\n".join(parts)

    def _handle_mechanical_action(self, mech: Dict) -> Dict:
        """Handle detected buy/sell/travel action with real state changes."""
        action_type = mech.get("type", "")
        target = mech.get("target", "")
        result = {"type": action_type}

        if action_type in ("buy", "sell") and mvp.state_for(self.state):
            return {"type": action_type, "error": "Торгуй у прилавка через окно разговора."}

        if action_type == "buy":
            from src.systems.district_factions import shop_offer
            shop_items = shop_offer(self)["items"]
            item = ShopMechanics.find_shop_item(shop_items, target)
            if item:
                buy_result = ShopMechanics.buy_item(
                    self.state.character, self.state.inventory, item,
                    debit=lambda: solar_exchange.sale(self.state, item, self._campaign_minute())
                    or supply.sale(self.state, item, self._campaign_minute()),
                )
                result.update(buy_result)
            else:
                result["error"] = f"Товар «{target}» не найден в магазине"
                # Suggest closest matches
                suggestions = [i["name"] for i in shop_items
                               if any(w in i["name"].lower() for w in target.lower().split())]
                if suggestions:
                    result["suggestions"] = suggestions[:3]

        elif action_type == "sell":
            sell_result = ShopMechanics.sell_item(
                self.state.character, self.state.inventory, target,
                blocked_ids=("C_RATION_3D",) if self.state.economic_scale else (),
            )
            result.update(sell_result)

        elif action_type == "travel":
            # Check if target is a planet name (with Russian case endings)
            target_lower = target.lower().strip()
            PLANET_NAMES = {
                "земл": "Земля", "марс": "Марс", "пояс": "Пояс астероидов",
                "церер": "Пояс астероидов", "ганимед": "Ганимед", "лун": "Луна",
                "юпитер": "Ганимед",
            }
            detected_planet = None
            for stem, planet_name in PLANET_NAMES.items():
                if target_lower.startswith(stem):
                    detected_planet = planet_name
                    break

            if detected_planet and detected_planet != self.state.current_location.get("planet"):
                # Interplanetary travel
                travel_result = TravelSystem.travel_interplanetary(
                    self.state.current_location, detected_planet,
                    self.ship, self.state.character
                )
                if travel_result.get("success"):
                    self.state.current_location = travel_result["new_location"]
                    self._advance_time(minutes=travel_result.get("travel_minutes", 60))
                result.update(travel_result)
            else:
                # Local travel
                travel_result = TravelSystem.travel_local(
                    self.state.current_location, target, self.galaxy_map
                )
                if travel_result.get("success"):
                    self.state.current_location = travel_result["new_location"]
                elif travel_result.get("error") and detected_planet:
                    # Already on this planet, try district-level
                    pass  # return the error as-is
                result.update(travel_result)

        elif action_type == "travel_planet":
            travel_result = TravelSystem.travel_interplanetary(
                self.state.current_location, target,
                self.ship, self.state.character
            )
            if travel_result.get("success"):
                self.state.current_location = travel_result["new_location"]
                # Advance time for long travel
                self._advance_time(minutes=travel_result.get("travel_minutes", 60))
            result.update(travel_result)

        return result

    # ========== V7: COMBAT TURN HANDLER ==========

    def _process_combat_turn(self, action: str) -> Dict:
        """Handle a combat round when in_combat is True."""
        # Determine weapon damage from inventory
        weapon_dmg = "1d6"  # default: fists/basic
        for item in self.state.inventory:
            stats = item.get("stats", "")
            if "урон" in stats.lower() or "d" in stats:
                # Extract damage formula
                import re
                m = re.search(r'(\d+d\d+(?:\+\d+)?)', stats)
                if m:
                    weapon_dmg = m.group(1)
                    break

        # Run combat turn
        combat_state = self.combat_engine.player_turn(
            action, self.state.character, weapon_dmg
        )

        # Check combat end
        defeat_result = None
        victory_rewards = None
        narrative_suffix = ""

        if combat_state["status"] == "victory":
            rewards = self.combat_engine.get_combat_rewards()
            victory_rewards = rewards
            # Apply rewards
            self.state.character["credits"] = self.state.character.get("credits", 0) + rewards.get("credits", 0)
            level_up = process_xp_gain(self.state.character, rewards.get("xp", 0))
            if level_up:
                victory_rewards["level_up"] = level_up
            narrative_suffix = (f"\n\n🏆 **ПОБЕДА!** +{rewards['xp']} XP, +₡{rewards['credits']}"
                              f"{' 🌟 БЕЗУПРЕЧНО!' if rewards.get('flawless') else ''}")
            if level_up:
                narrative_suffix += f"\n⬆️ **УРОВЕНЬ {level_up['new_level']}!** +{level_up['skill_points']} очков навыков"
            self.state.in_combat = False
            self.combat_engine.end_combat()

        elif combat_state["status"] == "defeat":
            defeat_result = apply_defeat(
                self.state.character, self.state.inventory,
                self.state.game_time, self.state.current_location
            )
            narrative_suffix = f"\n\n⚠️ **{defeat_result['name'].upper()}**\n{defeat_result['description']}"
            for change in defeat_result["changes"]:
                narrative_suffix += f"\n  • {change}"
            self.state.in_combat = False
            self.combat_engine.end_combat()

        elif combat_state["status"] == "fled":
            self.state.in_combat = False
            self.combat_engine.end_combat()
            narrative_suffix = "\n\n🏃 Вы сбежали из боя."

        # Build narrative from combat log
        log_text = "\n".join(combat_state["log"][-6:])
        narrative = f"**Раунд {combat_state['round']}**\n{log_text}{narrative_suffix}"

        # Add to conversation
        self.state.conversation_history.append({"role": "assistant", "content": narrative})
        self._advance_time(minutes=5)  # each combat round ~ 5 min
        self._tick_world()

        return {
            "narrative": narrative,
            "combat_state": combat_state,
            "game_state": self._get_client_state(),
            "victory_rewards": victory_rewards,
            "defeat": defeat_result,
        }

    # ========== V7: SUBSYSTEM TRIGGER HANDLER ==========

    def _handle_subsystem_trigger(self, subsystem: Dict, action: str) -> Optional[Dict]:
        """Handle detected subsystem trigger (hacking/investigation/crafting/combat)."""
        sys_type = subsystem.get("system")

        if sys_type == "combat" and not self.combat_engine.in_combat:
            # Start tactical combat
            player_level = self.state.character.get("level", 1)
            # Determine difficulty from context
            difficulty = "normal"
            action_lower = action.lower()
            if any(w in action_lower for w in ["босс", "главар", "лидер"]):
                difficulty = "boss"
            elif any(w in action_lower for w in ["группа", "банда", "толпа"]):
                difficulty = "hard"
            elif any(w in action_lower for w in ["один", "часовой", "охранник"]):
                difficulty = "easy"

            enemies = pick_enemies_for_encounter(player_level, difficulty)

            # Get companion combat allies
            allies = []
            for comp_state in self.active_companions[:3]:
                comp_data = get_companion_by_id(comp_state["id"])
                if comp_data:
                    allies.append({
                        "name": comp_data.get("name", "Компаньон"),
                        "hp": 30, "max_hp": 30,
                        "combat_bonus": comp_data.get("combat_bonus", 2),
                        "skills": comp_data.get("skills", {}),
                    })

            combat_state = self.combat_engine.start_combat(
                self.state.character, enemies, allies
            )
            self.state.in_combat = True

            # Build initial combat narrative
            enemy_desc = ", ".join(f"{e['name']} (HP:{e['hp']})" for e in enemies)
            narrative = (f"⚔️ **БОЙ!**\n\nПротивники: {enemy_desc}\n\n"
                        + "\n".join(combat_state["log"]))
            self.state.conversation_history.append({"role": "assistant", "content": narrative})

            return {
                "combat_started": True,
                "narrative": narrative,
                "combat_state": combat_state,
                "game_state": self._get_client_state(),
            }

        elif sys_type == "hacking" and not self.hacking.active_hack:
            # Start hacking mini-game
            target_type = subsystem.get("target_type", "terminal")
            player_hacking = self.state.character.get("skills", {}).get("hacking", 0)
            player_stealth = self.state.character.get("skills", {}).get("stealth", 0)
            hack_state = self.hacking.start_hack(target_type, player_hacking, player_stealth)
            return {
                "system": "hacking",
                "hack_state": hack_state,
                "narrative": f"⚡ Подключение к {hack_state['target']['name']}... "
                           f"Узлов: {len(hack_state['nodes'])}, ICE обнаружен. "
                           f"Ходов: {hack_state['turns_left']}.",
            }

        elif sys_type == "investigation":
            case_type = subsystem.get("case_type")
            if not self.investigation.active_cases:
                case = self.investigation.open_case(case_type)
                return {
                    "system": "investigation",
                    "case": case,
                    "narrative": f"🔍 Дело открыто: «{case['name']}». "
                               f"Нужно улик: {case['clues_needed']}. "
                               f"Источники: {', '.join(case['leads'][:3])}.",
                }

        elif sys_type == "crafting":
            target = subsystem.get("target", "")
            from src.systems.game_systems import CraftingSystem
            recipes = CraftingSystem.get_recipes()
            # Find matching recipe
            matched = None
            for r in recipes:
                if target.lower() in r.get("name", "").lower():
                    matched = r
                    break
            if matched:
                check = CraftingSystem.can_craft(matched["id"], self.state.inventory, self.state.character)
                return {
                    "system": "crafting",
                    "recipe": matched,
                    "can_craft": check.get("can_craft", False),
                    "narrative": (f"🔨 Рецепт: «{matched['name']}». "
                                 f"{'✅ Материалы есть!' if check['can_craft'] else '❌ ' + check.get('reason', 'Не хватает материалов')}"),
                }

        return None

    def _parse_ai_response(self, response: str) -> Dict:
        """The narrator cannot apply arbitrary changes, even in free play."""
        narrative = response.partition("[STATE]")[0].strip()
        return {"narrative": narrative, "state_changes": {"_custom_time": 10}}

    def _advance_time(self, minutes: int = 10):
        if self.state.regional_calendar is None:
            self.state.regional_calendar = calendar_sim.new(self.state.id, self._campaign_minute())
        t = self.state.game_time
        total = t["hour"] * 60 + t["minute"] + minutes
        t["hour"] = (total // 60) % 24
        t["minute"] = total % 60
        if total >= 1440:
            months, day = divmod(t["day"] - 1 + total // 1440, 30)
            years, month = divmod(t["month"] - 1 + months, 12)
            t.update(day=day + 1, month=month + 1, year=t["year"] + years)

        if self.state.ghetto:
            ghetto.advance(self.state, self._campaign_minute())
        opening_flight.advance(self.state, self._campaign_minute())
        calendar_sim.advance(self.state.regional_calendar, self._campaign_minute())
        self._settle_background_shipment()
        now = self._campaign_minute()
        households.advance(self.state, self.streets, now, citylife.day_at(now), citylife.expire,
                           self.kb.get_file(critical_shipment.CONTENT_FILE))
        freight_watch.expire(self.state, self.state.solar_exchange, now)
        citylife.expire(self.state, now)
        supply.deadline(self.state, citylife.day_at(now))
        continuity.advance(self.state, citylife.day_at(now))
        engineer_job.expire(self.state, now)
        academic.advance(self.state, now)
        if self.state.corridor:
            data = self.kb.get_file(corridor.FILE)
            corridor.tick(self.state, data, self._campaign_minute(), season.close_day)
            neighborhood.advance(self.state, data)
            mvp.advance(self.state, now)

    def _format_game_time(self) -> str:
        t = self.state.game_time
        return f"{t['year']}.{t['month']:02d}.{t['day']:02d} {t['hour']:02d}:{t['minute']:02d}"

    def _get_client_state(self) -> Dict:
        char = self.state.character
        derived = char.get("derived", {})
        return {
            "character": {
                "name": char.get("name", ""),
                "class": char.get("preset_name", ""),
                "origin_name": char.get("origin_name", ""),
                "formative_years_name": char.get("formative_years_name", ""),
                "specialization_name": char.get("specialization_name", char.get("preset_name", "")),
                "age": char.get("age", 0),
                "level": char.get("level", 1),
                "xp": char.get("xp", 0),
                "xp_next": char.get("xp_next", 1000),
                "hp": char.get("current_hp", 0),
                "hp_max": derived.get("health_points", 50),
                "sanity": char.get("current_sanity", 0),
                "sanity_max": derived.get("sanity_points", 50),
                "credits": char.get("credits", 0),
                "attributes": char.get("attributes", {}),
                "skills": char.get("skills", {}),
            },
            "location": self.state.current_location,
            "time": self._format_game_time(),
            "active_quests": len(self.state.active_quests),
            "inventory_count": len(self.state.inventory),
            "phase": self.state.phase,
            "influence_tier": self.get_player_influence_tier(),
            "skill_cap": get_skill_cap(char.get("level", 1)),
            "companions": [{"name": c.get("name","?"), "type": c.get("type","?"),
                           "loyalty": c.get("loyalty",50),
                           "hp": c.get("hp", c.get("max_hp", 30))} for c in self.companions.companions],
            "ship": {"name": self.ship.ship.get("name","?"),
                     "class": self.ship.ship.get("class_name", self.ship.ship.get("ship_class","?")),
                     "hull": f"{self.ship.ship.get('hull',0)}/{self.ship.ship.get('max_hull',0)}",
                     "fuel": f"{self.ship.ship.get('fuel',0)}/{self.ship.ship.get('fuel_max',0)}",
                     "cargo": f"{len(self.ship.ship.get('cargo',[]))}/{self.ship.ship.get('cargo_capacity',0)}",
                     } if self.ship.ship else None,
            "properties": [{"name": p.get("name","?"), "type": p.get("type","?"),
                           "income": p.get("income_per_cycle",0)} for p in self.property.properties],
            "active_investigations": len(self.investigation.active_cases),
            "active_hack": bool(self.hacking.active_hack and self.hacking.active_hack.get("status") == "active"),
            "critical_shipment": self._critical_shipment_view(),
            "corridor": self._corridor_view(),
            "citylife": self._city_view(),
            "orbit": orbit.view(self),
            "mvp": mvp.view(self),
            "ghetto": ghetto.view(self),
            "ghetto_history": self.state.ghetto["journal"][:] if self.state.ghetto else [],
            "heir_freight": heir_freight.view(self, self._campaign_minute()),
            "academic_case": academic.view(self.state, self._campaign_minute()),
            "regional_notice": calendar_sim.public_notice(self.state.regional_calendar, self.state.current_location),
            "work_order": engineer_job.view(self.state, self.streets, self._campaign_minute()),
            "dispatch": self.state.citylife.get("dispatch", ""),
        }

    # ========== START GAME ==========

    def start_game(self, character_name: str, episode=None) -> Dict:
        if not self.state.character:
            return {"error": "Сначала создай персонажа."}
        if self.state.phase == "playing":
            return {"error": "Игра уже началась. Для новой игры создай персонажа."}
        if self.economy_profile:
            economic_scale.install(self.state, self.kb.get_file(economic_scale.FILE))
        if episode == ghetto.EPISODE or (episode is None and self.state.character.get("origin") == ghetto.ORIGIN_ID):
            self.state.game_time.update(hour=20, minute=45)
            intro = ghetto.start(self.state, character_name, self._campaign_minute())
            self._install_households()
            self.state.conversation_history.append({"role":"assistant","content":intro})
            return {"narrative":intro,"game_state":self._get_client_state()}
        if isinstance(episode, str) and episode.startswith(("corridor/", "season/", "season450/", "mvp/")):
            role = episode.split("/", 1)[1]
            data = self.kb.get_file(corridor.FILE)
            if not data or role not in data["roles"] or not self.kb.get_file(critical_shipment.CONTENT_FILE):
                return {"error": "Роль или данные района не найдены."}
            seasonal = episode.split("/",1)[0]
            if seasonal != "corridor" and "season" not in data:
                return {"error": "Данные сезона не установлены."}
            now = self._campaign_minute()
            self.state.character["name"] = character_name
            self.state.critical_shipment = (
                None if seasonal == "mvp"
                else {"stage": "briefing", "route": None, "opened_minute": now}
            )
            self.state.phase = "playing"
            intro = corridor.start(self.state, data, role, now)
            self._install_neighborhood(data)
            if seasonal != "corridor":
                intro += "\n\n" + season.start(self.state, "season450" if seasonal == "mvp" else seasonal)
            if seasonal == "mvp":
                intro += "\n\n" + mvp.start(self.state, now)
            self._install_households()
            self.state.conversation_history.append({"role": "assistant", "content": intro})
            return {"narrative": intro, "game_state": self._get_client_state()}
        if episode in (academic.EPISODE, academic.CLERK_EPISODE):
            now = self._campaign_minute()
            intro = academic.start(self.state, self.streets, self.kb.get_file(citylife.FILE) or {}, now,
                                   clerk=episode == academic.CLERK_EPISODE)
            if not intro:
                return {"error": "Данные учебной программы не установлены."}
            self.state.character["name"] = character_name
            self.state.phase = "playing"
            self._install_households()
            if self.kb.get_file(critical_shipment.CONTENT_FILE):
                self.state.critical_shipment = {"stage": "briefing", "route": None, "opened_minute": now}
                self._install_polar_procurement()
            self.state.conversation_history.append({"role": "assistant", "content": intro})
            return {"narrative": intro, "game_state": self._get_client_state()}
        if episode == heir_freight.EPISODE or (
            episode is None and heir_freight.eligible(self.state.character)
        ):
            intro = heir_freight.install(self, self._campaign_minute())
            if intro:
                self.state.character["name"] = character_name
                self.state.phase = "playing"
                self._install_households()
                self._install_polar_procurement()
                self.state.conversation_history.append({"role": "assistant", "content": intro})
                return {"narrative": intro, "game_state": self._get_client_state()}
            if episode == heir_freight.EPISODE:
                return {"error": "Для этого старта нужен совершеннолетний корпоративный наследник."}
        if episode is not None:
            if episode != critical_shipment.EPISODE_ID:
                return {"error": "Эпизод не найден."}
            return self._start_critical_shipment(character_name)

        self.state.character["name"] = character_name
        self.state.phase = "playing"
        self._install_households()

        origin_name = self.state.character.get("origin_name", "")
        origin_id = self.state.character.get("origin", "")
        spec_name = self.state.character.get("specialization_name", self.state.character.get("preset_name", ""))
        spec_id = self.state.character.get("specialization", "")
        backstory = self.state.character.get("description", "")

        if self.kb.get_file(critical_shipment.CONTENT_FILE):
            self.state.critical_shipment = {
                "stage": "briefing", "route": None, "opened_minute": self._campaign_minute(),
            }
            self._install_polar_procurement()
        opening = opening_flight.install(self)
        if opening:
            self.state.conversation_history.append({"role":"assistant","content":opening})
            return {"narrative": opening, "game_state": self._get_client_state()}

        # ── Assign starting quests based on origin + specialization ──
        self._assign_starting_quests(origin_id, spec_id)

        quest_hints = ""
        if self.state.active_quests:
            titles = [q["title"] for q in self.state.active_quests[:3]]
            quest_hints = f"Активные квесты персонажа: {', '.join(titles)}. Намекни на первый из них в сцене. "

        intro_prompt = (
            f"Начни игру! ПЕРВАЯ сцена. Персонаж {character_name}, "
            f"происхождение: {origin_name}, специализация: {spec_name}. "
            f"{'Предыстория: ' + backstory + '. ' if backstory else ''}"
            f"Прибыл в {self.state.current_location['city']} на планете {self.state.current_location['planet']}. "
            f"{quest_hints}"
            f"Опиши атмосферное начало. Представь окружение, намекни на возможные приключения и контакты. "
            f"В конце ОБЯЗАТЕЛЬНО дай ровно 6 пронумерованных вариантов действий + 7й свободный."
        )
        result = self.process_player_action(intro_prompt)
        if "error" in result:
            narrative = f"{self.state.current_location['city']}. Ты прибываешь в начале смены."
            self.state.conversation_history.append({"role": "assistant", "content": narrative})
            return {"narrative": narrative, "warning": result["error"], "game_state": self._get_client_state()}
        return result

    def _install_polar_procurement(self):
        if self.state.citylife.get(lunar_filters.KEY):
            polar_procurement.install(self.state, economic_scale.shape(self.state, "lunar", self.kb.get_file(polar_procurement.FILE)),
                                      self.kb.get_file(critical_shipment.CONTENT_FILE), self._campaign_minute())

    def _install_households(self):
        day = citylife.day_at(self._campaign_minute())
        households.install(self.state, self.streets, day)
        supply.install(self, day)
        lunar_filters.install(self, day)
        if self.state.orbit and self.state.citylife.get(lunar_filters.KEY):
            spec = economic_scale.shape(self.state, "lunar", self.kb.get_file(market_network.FILE))
            atlas = self.kb.get_file(corridor.FILE) or {}
            site = atlas.get("rooms", {}).get(spec["terminal_site"]) if spec else None
            market_network.install(self.state, spec, site, day)
            if self.state.citylife.get(market_network.KEY):
                household_charges.install(self.state)
                solar_exchange.install(self.state, economic_scale.shape(self.state, "solar", self.kb.get_file(solar_exchange.FILE)),
                                       supply.data(self.kb, "TRADE_ROUTES_MASTER"), self.streets, day)
                mineral_market.install(self.state.solar_exchange, self.state,
                                       economic_scale.shape(self.state, "mineral", self.kb.get_file(mineral_market.FILE)), day)
                ceres_treasury.install(self.state.solar_exchange, self.state,
                                       economic_scale.shape(self.state, "treasury", self.kb.get_file(ceres_treasury.FILE)), day)

    def _city_view(self):
        if self.state.phase != "playing" or ghetto.active(self.state) or self.critical_shipment_active():
            return None
        view = citylife.view(self.state, self.streets, self.get_creation_data(), self._campaign_minute())
        view["filters"] = lunar_filters.view(self.state)
        view["opening"] = opening_flight.view(self)
        if mvp.state_for(self.state):
            view.pop("incident", None)  # The older authored playtest has its own UI/actions.
        return view

    def _install_streets(self, outposts=None):
        self.galaxy_map = GalaxyMap(outposts)
        self.streets = citylife.build(self.galaxy_map, self.kb.get_file(citylife.FILE),
                                     self.kb.get_file("NPC_ARCHETYPES.json"))

    def _install_neighborhood(self, data):
        neighborhood.install(self.state.corridor)
        self._install_streets(data["outposts"])

    def _corridor_view(self):
        if not self.state.corridor:
            return None
        data = self.kb.get_file(corridor.FILE)
        now = self._campaign_minute()
        result = corridor.view(self.state, data, now)
        local = result["neighborhood"] = neighborhood.view(self.state, data, now)
        if local["place"] and not corridor.local(self.state):
            result["look"] = local["look"] or "Выбери адрес в районе через карту или расписание."

        if self.state.corridor.get("season"):
            pos = corridor.position(self.state, data)
            paths = corridor.paths(self.state.corridor, data, pos) if pos else {}
            result["season"] = season.view(self.state, data, now, paths)
            if self.state.corridor["day"] > 7:
                history = result["season"]["history"]
                result["dispatch"] = history[-1] if history else "В районе обычный день."
        return result

    def critical_shipment_active(self):
        progress = self.state.critical_shipment
        return progress is not None and "opened_minute" not in progress and progress["stage"] != "arrived"

    def _critical_shipment_view(self):
        progress = self.state.critical_shipment
        if not progress:
            return None
        content = self.kb.get_file(critical_shipment.CONTENT_FILE)
        if not content:
            return None
        view = critical_shipment.player_view(progress, content)
        if "opened_minute" not in progress:
            return view
        if self.state.corridor:
            data = self.kb.get_file(corridor.FILE)
            if self.state.corridor["role"] != "tech" or corridor.position(self.state, data) != "bench":
                return None
            # A contractor sees their own manifest, not the colony's live reserve.
            left = progress["opened_minute"] + corridor.DAY - self._campaign_minute()
            costs = {"inspect": 45, "report": 15, "rework": 15, "decline": 15, "measure": 60}
            view["actions"] = [content["actions"][k] for k in critical_shipment.available_actions(progress)
                               if k in costs and costs[k] <= left]
        loc = self.state.current_location
        local = all(loc.get(key) == content["location"][key] for key in ("planet", "city", "district"))
        if not (local or progress.get("contact") or
                (loc.get("planet") == "Луна" and progress["stage"] == "arrived")):
            return None
        elapsed = (self._campaign_minute() - progress["opened_minute"]) // critical_shipment.MINUTES_PER_DAY
        arrival = progress["stage"] == "arrived"
        day = view["day"] if arrival else max(0, elapsed)
        view.update(background=True, participation=progress.get("participation"), day=day, reserve=max(0, content["initial_reserve"] - day) + view["delivered"])
        if self.state.citylife.get(lunar_filters.KEY) or self.state.corridor:
            # The story's illustrative counter is not a second live reserve.
            # Only the public lunar board may show the location's actual stock.
            board = lunar_filters.view(self.state)
            view["reserve"] = board["stock"] if board else None
        if (progress.get("broker") == heir_freight.KEY or not local
                or progress["stage"] not in ("briefing", "reviewed")):
            view["actions"] = []
        return view

    def _campaign_minute(self):
        return _game_time_to_hours(self.state.game_time) * 60 + self.state.game_time["minute"]

    def _settle_background_shipment(self):
        progress = self.state.critical_shipment
        if not progress or "opened_minute" not in progress or progress["stage"] == "arrived":
            return
        content = self.kb.get_file(critical_shipment.CONTENT_FILE)
        if not content:
            return
        arrived = critical_shipment.update_timetable(progress, content, self._campaign_minute())
        polar_procurement.settle_shipment(self.state, progress, content)
        if progress.get("broker") == heir_freight.KEY:
            heir_freight.notice(self.state)
            return  # A sponsor is not the technician; never pay technician rewards.
        if not arrived or progress["route"] == "decline":
            return
        route = content["routes"][progress["route"]]
        quest = QuestTracker.create_quest(
            title=content["title"], description=content["description"], giver=content["giver"],
            stages=["Груз в пути", "Поставка принята"], reward_credits=route["credits"], reward_xp=route["xp"],
        )
        quest.update(episode=critical_shipment.EPISODE_ID, reward_reputation=route["reputation"])
        quest["notes"].append(route.get("early_arrival", route["arrival"]) if progress.get("measurement") else route["arrival"])
        self.state.active_quests.append(quest)
        self.advance_quest(quest)

    def _start_critical_shipment(self, character_name):
        content = self.kb.get_file(critical_shipment.CONTENT_FILE)
        if not content:
            return {"error": "Данные эпизода не найдены."}
        self.state.character["name"] = character_name
        self.state.current_location = normalize_location(content["location"])
        self.state.critical_shipment = {"stage": "briefing", "route": None}
        self.state.phase = "playing"
        quest = QuestTracker.create_quest(
            title=content["title"], description=content["description"], giver=content["giver"],
            stages=["Разобраться с партией", "Проследить за рейсом", "Получить отчёт о приёмке"],
        )
        quest["episode"] = critical_shipment.EPISODE_ID
        self.state.active_quests.append(quest)
        self.state.conversation_history.append({"role": "assistant", "content": content["briefing"]})
        return {"narrative": content["briefing"], "game_state": self._get_client_state()}

    def _play_critical_shipment(self, action):
        content = self.kb.get_file(critical_shipment.CONTENT_FILE)
        if not content:
            return {"error": "Данные эпизода не найдены."}
        progress = self.state.critical_shipment
        result = critical_shipment.play_action(progress, content, action, self._check_shipment_measurement)
        if result is None:
            return {"error": "Выбери доступное действие или введи его номер."}
        narrative = result["narrative"]
        self.state.conversation_history.append({"role": "user", "content": action})
        if progress["stage"] == "scheduled" and progress["route"] != "decline":
            self.state.current_location["place"] = content["dispatch_place"]
        quest = next(q for q in self.state.active_quests if q.get("episode") == critical_shipment.EPISODE_ID)
        if progress["stage"] == "scheduled":
            QuestTracker.advance_quest(quest)
        if progress["stage"] == "arrived":
            route = content["routes"][progress["route"]]
            quest.update(reward_credits=route["credits"], reward_xp=route["xp"], reward_reputation=route["reputation"])
            quest["notes"].append(narrative)
            self.advance_quest(quest)
        self._finalize_player_action(action, {"narrative": narrative, "state_changes": {"_custom_time": result["minutes"]}})
        if progress["stage"] == "arrived":
            self._install_households()
        self._tick_world()
        response = {"narrative": narrative, "game_state": self._get_client_state()}
        if "dice_results" in result:
            response["dice_results"] = result["dice_results"]
        return response

    def _check_shipment_measurement(self):
        character = self.state.character
        skill = character.get("skills", {}).get("engineering", 0)
        attribute = character.get("attributes", {}).get("intelligence", 5)
        check = self.dice.skill_check(skill, attribute, 10)
        return dict(check, skill="engineering", attribute="intelligence")

    def _assign_starting_quests(self, origin_id: str, spec_id: str):
        """Assign 2-3 starting quests from STARTING_QUESTS_COMPLETE.json."""
        try:
            quest_data = self.kb.get_file("STARTING_QUESTS_COMPLETE.json")
            if not quest_data:
                quest_data = self.kb.get_file("STARTING_QUESTS.json")
            if not quest_data:
                return

            data = quest_data.get("data", quest_data)

            # 1) Origin quest
            for q in data.get("origin_quests", []):
                req = q.get("origin", q.get("required_lifepath", [""])[0] if isinstance(q.get("required_lifepath"), list) else "")
                if req == origin_id:
                    self.state.active_quests.append(
                        QuestTracker.create_quest(
                            title=q["title"], description=q["description"],
                            giver=q.get("giver", ""), reward_credits=q.get("reward_credits", 0),
                            reward_xp=q.get("reward_xp", 200), stages=q.get("stages"),
                        )
                    )
                    break

            # 2) Specialization quest
            for q in data.get("specialization_quests", []):
                req = q.get("specialization", q.get("required_specialization", ""))
                if req == spec_id:
                    self.state.active_quests.append(
                        QuestTracker.create_quest(
                            title=q["title"], description=q["description"],
                            giver=q.get("giver", ""), reward_credits=q.get("reward_credits", 0),
                            reward_xp=q.get("reward_xp", 200), stages=q.get("stages"),
                        )
                    )
                    if q.get("quest_id")==engineer_job.SOURCE and len(q.get("stages", []))==4:
                        self.state.active_quests[-1]["source_id"] = engineer_job.SOURCE
                    break

            # 3) Universal quest (random one)
            import random
            universals = data.get("universal_quests", [])
            if universals:
                uq = random.choice(universals)
                self.state.active_quests.append(
                    QuestTracker.create_quest(
                        title=uq["title"], description=uq["description"],
                        giver=uq.get("giver", ""), reward_credits=uq.get("reward_credits", 0),
                        reward_xp=uq.get("reward_xp", 200), stages=uq.get("stages"),
                    )
                )
        except Exception as e:
            print(f"[WARN] Failed to assign starting quests: {e}")

    # ========== SAVE / LOAD ==========

    def _save_path(self, slot_name):
        """Reject path traversal and OS-reserved names for save slots."""
        if not isinstance(slot_name, str) or not re.fullmatch(r"[\w .-]{1,80}", slot_name):
            return None
        if slot_name != slot_name.strip(" .") or ".." in slot_name:
            return None
        stem = slot_name.split(".")[0].upper()
        if stem in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(COM|LPT)[1-9]", stem):
            return None
        return os.path.join(self.saves_dir, f"{slot_name}.json")


    def save_game(self, slot_name: str = None) -> Dict:
        if not slot_name:
            slot_name = f"save_{self.state.id}_{int(time.time())}"
        filepath = self._save_path(slot_name)
        if filepath is None:
            return {"error": "Недопустимое имя сохранения"}
        # End active combat/hack on save (can't serialize mid-action)
        if self.combat_engine.in_combat:
            self.combat_engine.end_combat()
            self.state.in_combat = False
        if self.hacking.active_hack and self.hacking.active_hack.get("status") == "active":
            self.hacking.active_hack["status"] = "aborted"
        # V5: serialize world effects
        we_list = []
        for eff in self.world_effects.active_effects:
            we_list.append({
                "effect_key": eff.effect_key, "value": eff.value,
                "source_event_id": eff.source_event_id,
                "start_hours": eff.start_hours, "duration_hours": eff.duration_hours,
            })
        save_data = {
            "slot_name": slot_name,
            "save_time": datetime.now().isoformat(),
            "character_name": self.state.character.get("name", "Безымянный"),
            "character_class": self.state.character.get("preset_name", ""),
            "level": self.state.character.get("level", 1),
            "location": self.state.current_location,
            "game_time": self.state.game_time,
            "state": self.state.to_dict(),
            # V5 engine-level state
            "calendar_hours_version": 2,
            "consequences": self.consequences.to_dict(),
            "world_ticker": self.world_ticker.to_dict(),
            "quest_generator": self.quest_generator.to_dict(),
            "last_chain_offer_hours": getattr(self, "_last_chain_offer_h", None),
            "last_quest_generation_hours": getattr(self, "_last_quest_gen_h", None),
            "v5_active_companions": self.active_companions,
            "v5_active_chain": self.active_chain,
            "v5_completed_chains": self.completed_chains,
            "v5_world_effects": we_list,
            "v6_property_income": self.property_income.to_dict(),
            # V7: subsystem states
            "v7_hacking": self.hacking.to_dict(),
            "v7_investigation": self.investigation.to_dict(),
            "v7_companions_sys": self.companions.to_dict(),
            "v7_ship": self.ship.to_dict(),
            "v7_property": self.property.to_dict(),
        }
        save_data["state"]["economic_ledger"] = ledger_storage.pack(self.state.economic_ledger)
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.saves_dir, delete=False) as f:
                temporary = f.name
                json.dump(save_data, f, ensure_ascii=False, indent=2)
            os.replace(temporary, filepath)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
        return {"success": True, "slot_name": slot_name}

    def load_game(self, slot_name: str) -> Dict:
        filepath = self._save_path(slot_name)
        if filepath is None:
            return {"error": "Недопустимое имя сохранения"}
        if not os.path.exists(filepath):
            return {"error": f"Сохранение '{slot_name}' не найдено"}
        if not os.path.isfile(filepath):
            return {"error": "Сохранение не загружено: файл недоступен. Текущая кампания не изменена."}
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                save_data = json.load(f)
            restored_state = GameState.from_dict(save_data["state"])
            # Build all mutable campaign state separately. The current campaign,
            # map, journal and subsystems remain installed until the new state
            # can produce a client view. Larger journals are not copied again.
            candidate = copy(self)
            result = candidate._restore_save_payload(save_data, restored_state)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, zlib.error):
            return {"error": "Сохранение не загружено: повреждён журнал или данные кампании. Текущая кампания не изменена."}
        except OSError:
            return {"error": "Сохранение не загружено: файл недоступен. Текущая кампания не изменена."}
        self.__dict__ = candidate.__dict__
        return result

    def _restore_save_payload(self, save_data, restored_state):
        self._reset_campaign()
        self.state = restored_state
        heir_freight.restore_books(self.state)
        ceres_treasury.preserve_saved_authority(self.state)
        self._profile_labels()
        if self.state.corridor:
            self._install_neighborhood(self.kb.get_file(corridor.FILE))
        if self.state.phase in ("playing","combat") and not self.critical_shipment_active():
            self._install_households()
        self.consequences = ConsequenceTracker.from_dict(save_data.get("consequences", {}))
        self.world_ticker = WorldTicker.from_dict(save_data.get("world_ticker", {}))
        self.quest_generator = ProceduralQuestGenerator.from_dict(save_data.get("quest_generator", {}))
        if save_data.get("last_chain_offer_hours") is not None:
            self._last_chain_offer_h = save_data["last_chain_offer_hours"]
        if save_data.get("last_quest_generation_hours") is not None:
            self._last_quest_gen_h = save_data["last_quest_generation_hours"]
        # V5: Restore engine-level state
        self.active_companions = save_data.get("v5_active_companions", [])
        self.active_chain = save_data.get("v5_active_chain", {})
        self.completed_chains = save_data.get("v5_completed_chains", [])
        # Restore world effects
        from src.content.v5_legacy import WorldEffectsManager, ActiveWorldEffect
        self.world_effects = WorldEffectsManager()
        for we_data in save_data.get("v5_world_effects", []):
            self.world_effects.active_effects.append(ActiveWorldEffect(
                we_data["effect_key"], we_data["value"], we_data["source_event_id"],
                we_data["start_hours"], we_data["duration_hours"],
            ))
        # V6: Restore property income manager
        if "v6_property_income" in save_data:
            self.property_income = PropertyIncomeManager.from_dict(save_data["v6_property_income"])
        if save_data.get("calendar_hours_version", 1) < 2:
            for effect in self.world_effects.active_effects:
                effect.start_hours -= (effect.start_hours // 8760) * 120
            last = self.property_income.last_collection_hours
            self.property_income.last_collection_hours = last - (last // 8760) * 120
        # V7: Restore subsystem states
        if "v7_hacking" in save_data:
            self.hacking = HackingSystem.from_dict(save_data["v7_hacking"])
        if "v7_investigation" in save_data:
            self.investigation = InvestigationSystem.from_dict(save_data["v7_investigation"])
        if "v7_companions_sys" in save_data:
            self.companions = CompanionSystem.from_dict(save_data["v7_companions_sys"])
        if "v7_ship" in save_data:
            self.ship = ShipSystem.from_dict(save_data["v7_ship"])
        if "v7_property" in save_data:
            self.property = PropertySystem.from_dict(save_data["v7_property"])
        # Return chat history for UI restoration
        return {
            "success": True,
            "character_name": save_data.get("character_name", ""),
            "game_state": self._get_client_state(),
            "conversation_history": self.state.conversation_history,
        }

    def list_saves(self) -> List[Dict]:
        saves = []
        for fname in sorted(os.listdir(self.saves_dir), reverse=True):
            if fname.endswith(".json"):
                try:
                    with open(os.path.join(self.saves_dir, fname), "r", encoding="utf-8") as f:
                        d = json.load(f)
                    saves.append({
                        "slot_name": d.get("slot_name", fname[:-5]),
                        "character_name": d.get("character_name", "?"),
                        "character_class": d.get("character_class", ""),
                        "level": d.get("level", 1),
                        "save_time": d.get("save_time", ""),
                        "location": d.get("location", {}),
                        "game_time": d.get("game_time", {}),
                    })
                except (json.JSONDecodeError, KeyError, IOError): pass

        def saved_at(row):
            try:
                return datetime.fromisoformat(row["save_time"]).timestamp()
            except (ValueError, TypeError, OverflowError, OSError):
                return -float("inf")

        # File names contain a random campaign ID before their timestamp.
        return sorted(saves, key=saved_at, reverse=True)

    def delete_save(self, slot_name: str) -> Dict:
        fp = self._save_path(slot_name)
        if fp is None:
            return {"error": "Недопустимое имя сохранения"}
        if os.path.exists(fp):
            os.remove(fp)
            return {"success": True}
        return {"error": "Не найдено"}

    # ========== COMBAT ==========

    def start_combat(self, enemies=None):
        self.state.in_combat = True
        self.state.phase = "combat"
        if not enemies:
            enemies = [{"name": "Наёмник", "hp": 30, "hp_max": 30, "attack": 3, "defense": 2, "initiative": 8}]
        pi = self.dice.skill_check(
            self.state.character.get("attributes", {}).get("reflexes", 5),
            self.state.character.get("attributes", {}).get("dexterity", 5), 0)
        self.state.combat_state = {
            "round": 1, "enemies": enemies,
            "player_initiative": pi["result"],
            "player_turn": pi["result"] >= enemies[0].get("initiative", 5),
            "log": [],
        }
        return self.state.combat_state

    def combat_action(self, action: str) -> Dict:
        return self.process_player_action(f"[БОЕВОЕ ДЕЙСТВИЕ] {action}")

    # ========== UTILITY ==========

    def get_full_state(self) -> Dict:
        return self._get_client_state()

    def apply_damage(self, amount):
        self.state.character["current_hp"] = max(0, self.state.character.get("current_hp", 50) - amount)

    def heal(self, amount):
        mx = self.state.character.get("derived", {}).get("health_points", 50)
        self.state.character["current_hp"] = min(mx, self.state.character.get("current_hp", 0) + amount)

    def add_xp(self, amount):
        self.state.character["xp"] = self.state.character.get("xp", 0) + amount
        level_ups = []
        while self.state.character["xp"] >= self.state.character.get("xp_next", 1000):
            self.state.character["xp"] -= self.state.character["xp_next"]
            self.state.character["level"] = self.state.character.get("level", 1) + 1
            self.state.character["xp_next"] = int(self.state.character["xp_next"] * 1.5)
            self._enforce_skill_caps()
            # Process level up rewards
            lu_info = LevelUpSystem.process_level_up(self.state.character)
            level_ups.append(lu_info)
        return level_ups

    def _enforce_skill_caps(self):
        """Enforce skill and attribute caps based on character level."""
        level = self.state.character.get("level", 1)
        max_skill, max_attr = get_skill_cap(level)

        # Cap skills
        skills = self.state.character.get("skills", {})
        for skill_name, val in skills.items():
            if val > max_skill:
                skills[skill_name] = max_skill

        # Cap attributes
        attrs = self.state.character.get("attributes", {})
        for attr_name, val in attrs.items():
            if val > max_attr:
                attrs[attr_name] = max_attr

    def get_player_influence_tier(self) -> dict:
        """Get current player influence tier and event role."""
        credits = self.state.character.get("credits", 0)
        tier = get_player_tier(credits)
        info = PLAYER_TIERS[tier]
        return {
            "tier": tier,
            "name": info["name"],
            "event_role": info["event_role"],
        }

    def add_credits(self, amount):
        self.state.character["credits"] = self.state.character.get("credits", 0) + amount

    def add_item(self, item):
        self.state.inventory.append(item)

    def get_inventory(self):
        return self.state.inventory

    def get_quests(self):
        return {"active": self.state.active_quests, "completed": self.state.completed_quests}

    def advance_quest(self, quest):
        QuestTracker.advance_quest(quest)
        if quest["status"] == "completed":
            self.state.active_quests.remove(quest)
            self.state.completed_quests.append(quest)
            self.add_credits(quest.get("reward_credits", 0))
            self.add_xp(quest.get("reward_xp", 0))
            if quest.get("procedural"):
                self.quest_generator.on_quest_complete(quest.get("type", ""))
                self.consequences.log_action("completed_major_quest", {
                    "quest_title": quest["title"], "turn": self.state.world_sim.turn_count,
                })
            for faction, amount in quest.get("reward_reputation", {}).items():
                current = self.state.faction_reputation.get(faction, 0)
                self.state.faction_reputation[faction] = current + amount

    # ═══ V5: COMPANION MANAGEMENT ═══

    def get_available_companions_list(self) -> list:
        """Return companions available for recruitment at current state."""
        already = [c["id"] for c in self.active_companions]
        avail = get_available_companions(
            self.state.character.get("level", 1),
            self.state.character.get("credits", 0),
            self.state.character.get("skills", {}),
            self.state.faction_reputation)
        return [c for c in avail if c["id"] not in already]

    def recruit_companion(self, companion_id: str) -> dict:
        """Recruit a companion. Max 3 active."""
        if len(self.active_companions) >= 3:
            return {"success": False, "error": "Максимум 3 компаньона в группе"}
        comp = get_companion_by_id(companion_id)
        if not comp:
            return {"success": False, "error": "Компаньон не найден"}
        if any(c["id"] == companion_id for c in self.active_companions):
            return {"success": False, "error": "Уже в группе"}
        self.active_companions.append({
            "id": companion_id, "loyalty": 30,
            "recruited_turn": self.state.world_sim.turn_count})
        return {"success": True, "companion": comp["name"],
                "greeting": comp.get("dialogue_samples", {}).get("greeting", "")}

    def dismiss_companion(self, companion_id: str) -> dict:
        self.active_companions = [c for c in self.active_companions if c["id"] != companion_id]
        return {"success": True}

    def change_companion_loyalty(self, companion_id: str, delta: int):
        for c in self.active_companions:
            if c["id"] == companion_id:
                c["loyalty"] = max(-100, min(100, c.get("loyalty", 0) + delta))
                ll = get_loyalty_level(c["loyalty"])
                if ll.get("will_leave"):
                    self.dismiss_companion(companion_id)
                    return {"left": True, "name": companion_id}
                return {"loyalty": c["loyalty"], "label": ll["label"]}
        return {}

    def get_companion_bonuses(self) -> dict:
        """Get total skill bonuses from all active companions."""
        totals = {}
        for comp_state in self.active_companions:
            comp = get_companion_by_id(comp_state["id"])
            if comp:
                loy = comp_state.get("loyalty", 50)
                ll = get_loyalty_level(loy)
                mult = ll.get("bonus_mult", 0.5)
                for skill, val in comp.get("skill_bonus", {}).items():
                    totals[skill] = totals.get(skill, 0) + int(val * mult)
        return totals

    # ═══ V5: QUEST CHAIN MANAGEMENT ═══

    def get_available_quest_chains(self) -> list:
        """Return quest chains available to start."""
        return get_available_chains(
            self.state.character.get("level", 1),
            self.state.character.get("credits", 0),
            self.state.faction_reputation)

    def start_quest_chain(self, chain_id: str) -> dict:
        """Start a quest chain."""
        if self.active_chain:
            return {"success": False, "error": "Уже есть активная сюжетная линия"}
        if chain_id in self.completed_chains:
            return {"success": False, "error": "Эта линия уже завершена"}
        stage = get_chain_stage(chain_id, 0)
        if not stage:
            return {"success": False, "error": "Цепочка не найдена"}
        self.active_chain = {"chain_id": chain_id, "current_stage": 0}
        return {"success": True, "stage": stage}

    def advance_quest_chain(self) -> dict:
        """Advance to next stage in active chain."""
        if not self.active_chain:
            return {"success": False, "error": "Нет активной линии"}
        chain_id = self.active_chain["chain_id"]
        next_idx = self.active_chain["current_stage"] + 1
        stage = get_chain_stage(chain_id, next_idx)
        if not stage:
            # Chain complete
            self.completed_chains.append(chain_id)
            self.active_chain = {}
            return {"success": True, "complete": True, "chain_id": chain_id}
        self.active_chain["current_stage"] = next_idx
        # Apply stage rewards
        reward = stage.get("reward_credits", 0)
        if reward:
            self.add_credits(reward)
        rep_rewards = stage.get("reward_rep", {})
        if rep_rewards:
            apply_reputation_changes(self.state.faction_reputation, rep_rewards)
        return {"success": True, "stage": stage, "reward_credits": reward}

    # ═══ V5: WORLD EFFECTS QUERIES ═══

    def get_shop_price_modifier(self, category: str = "all") -> float:
        """Get current price modifier from active world effects."""
        from src.content.v4_legacy import _game_time_to_hours
        return self.world_effects.get_price_modifier(
            category, _game_time_to_hours(self.state.game_time))

    def get_world_effects_summary(self) -> list:
        from src.content.v4_legacy import _game_time_to_hours
        return self.world_effects.get_active_effects_summary(
            _game_time_to_hours(self.state.game_time))
