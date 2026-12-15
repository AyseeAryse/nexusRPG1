"""Resolve local trade names using exact identifiers and unambiguous names only."""

from collections import Counter

from . import supply
from .game_systems import FactionSystem


def key(name):
    return " ".join(name.casefold().replace("_", " ").split())


def local_context(engine):
    loc = engine.state.current_location
    district = (
        engine.galaxy_map.get_district(
            *(loc.get(k, "") for k in ("planet", "city", "district"))
        )
        or {}
    )
    local = district.get("factions", [])
    reps = engine.state.faction_reputation
    raw = engine.kb.get_file("FACTIONS_MASTER.json") or {}
    rows = raw.get("data", raw).get("factions", [])
    counts = Counter(key(row["name"]) for row in rows)
    by_name = {key(r["name"]): r for r in rows if counts[key(r["name"])] == 1}
    matches = []
    values = {}
    for name in local:
        row = by_name.get(key(name), {})
        candidates = [name, row.get("id"), name.upper().replace(" ", "_")]
        source = next((s for s in candidates if s in reps), name)
        value = reps.get(source, 0)
        values[name] = value
        matches.append(
            {
                "name": name,
                "source": source,
                "code": row.get("id", ""),
                "kind": row.get("type", ""),
                "score": value,
                "standing": FactionSystem.get_standing(value),
            }
        )
    return {
        "local": matches,
        "modifier": FactionSystem.get_price_modifier(values, local),
    }


def shop_offer(engine):
    """Build a single location-aware price list for both display and checkout."""
    tier = engine.get_player_influence_tier()["tier"]
    from src.world.simulation import BASE_SHOP_ITEMS

    factors = {
        category: engine.get_shop_price_modifier(category)
        for category in BASE_SHOP_ITEMS
    }
    items = engine.state.world_sim.get_shop_items(
        engine.state.current_location, tier, factors
    )
    credits = engine.state.character.get("credits", 0)
    loc = engine.state.current_location
    dist_data = engine.galaxy_map.get_district(
        loc.get("planet", ""), loc.get("city", ""), loc.get("district", "")
    )
    security = dist_data.get("security", "medium") if dist_data else "medium"
    dist_type = (dist_data.get("type", "") if dist_data else "").lower()
    place = loc.get("place", "")

    # Location-based shop filtering
    filtered = []
    for item in items:
        cat = item.get("category", "")
        rarity = item.get("rarity", "common")
        # Military/rare weapons only in military or low-security districts
        if (
            cat == "weapons"
            and rarity == "rare"
            and security not in ("none", "low")
            and "военн" not in dist_type
        ):
            continue
        # Implants only near medical/lab facilities
        if (
            cat == "implants"
            and rarity == "rare"
            and not any(
                s in dist_type for s in ["лаборатор", "медиц", "науч", "технолог"]
            )
        ):
            continue
        # Black market items only in low security
        if (
            item.get("price", 0) > 20000
            and rarity == "rare"
            and security in ("high", "very_high", "maximum")
        ):
            continue
        filtered.append(item)

    ration = engine.state.orbit.get("item")
    if supply.local(engine.state):
        # Use the original item catalog for the managed ration, not the
        # quote modified by the legacy random inflation loop.
        base = {r["id"]: r["base_price"] for rows in BASE_SHOP_ITEMS.values()
                for r in rows if r["id"] == ration}
        filtered = supply.offers(engine.state, filtered, base)
    # Apply faction price modifier
    faction_mod = local_context(engine)["modifier"]
    if faction_mod != 1.0:
        for item in filtered:
            item["price"] = int(item["price"] * faction_mod)

    from . import solar_exchange
    filtered = solar_exchange.offers(engine.state, filtered)

    # Generate location-aware shop name
    shop_name = "Магазин"
    if place:
        shop_name = place
    elif "торгов" in dist_type or "коммерч" in dist_type:
        shop_name = "Торговый центр"
    elif security in ("none", "low"):
        shop_name = "Чёрный рынок"
    elif "военн" in dist_type:
        shop_name = "Военторг"
    elif "производств" in dist_type or "промышл" in dist_type:
        shop_name = "Технолавка"

    return {
        "items": filtered,
        "credits": credits,
        "price_modifier": round(engine.state.world_sim.price_modifier * faction_mod, 2),
        "faction_modifier": faction_mod,
        "location": loc,
        "shop_name": shop_name,
        "security": security,
    }
