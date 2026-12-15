"""First bounded remote-region slice, calculated by the campaign calendar.

One station and two facilities intentionally share no per-person simulation.
This follows maintenance shifts, not the established Orbit cargo inventory.
"""
from hashlib import blake2b

DAY = 1440
SHIFT_MINUTE = 6 * 60
HISTORY_LIMIT = 7
REGIONS = (
    ("luna:south-pole:old-arc", "Луна", "Южнополярная колония", "Старая дуга"),
)


def shift_index(minute):
    return (minute - SHIFT_MINUTE) // DAY


def roll(seed, region, shift):
    raw = repr((seed, region, shift)).encode("utf-8")
    return int.from_bytes(blake2b(raw, digest_size=4).digest(), "big")


def new(seed, minute):
    return {
        "seed": str(seed),
        "last_shift": shift_index(minute),
        "stations": {
            key: {"reserve": 6, "pending": 2, "deferred": 0, "published": []}
            for key, *_ in REGIONS
        },
    }


def advance(calendar, minute):
    """Close each due shift once. Arrival of the player is not a condition."""
    target = shift_index(minute)
    for index in range(calendar["last_shift"] + 1, target + 1):
        for key, loc in calendar["stations"].items():
            draw = roll(calendar["seed"], key, index)
            # Subscription-funded workshop shifts replenish the scheduled pool.
            refill = 3 if index % 3 == 0 else 0
            incoming = 1 + draw % 3
            capacity = 1 if draw // 3 % 5 == 0 else 3
            ready = min(12, loc["reserve"] + refill)
            claims = loc["pending"] + incoming
            served = min(ready, capacity, claims)
            remaining = claims - served
            loc["reserve"] = ready - served
            # Older jobs spill to a separately counted waiting list.
            loc["pending"] = min(24, remaining)
            loc["deferred"] += max(0, remaining - loc["pending"])
            loc["published"].append({
                "id": f"{key}:{index}", "shift": index, "closed": served,
                "pending": loc["pending"], "reserve": loc["reserve"],
            })
            del loc["published"][:-HISTORY_LIMIT]
        calendar["last_shift"] = index


def public_notice(calendar, location):
    """Only visitors of the published district can read its local board."""
    if not calendar:
        return None
    site = tuple(location.get(p) for p in ("planet", "city", "district"))
    for key, *geo in REGIONS:
        if site != tuple(geo):
            continue
        station = calendar["stations"][key]
        if not station["published"]:
            return None
        latest = station["published"][-1]
        return {
            **latest, "deferred": station["deferred"],
            "text": (f"Доска дежурств Старой дуги: закрыто заявок {latest['closed']}, "
                     f"в очереди {latest['pending']}, отложено {station['deferred']}; "
                     f"в сменном резерве {latest['reserve']} комплектов расходников."),
        }
    return None
