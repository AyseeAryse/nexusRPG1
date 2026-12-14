"""Persistent education and moves for the two members of each district household."""

LEVELS = ("без аттестата", "вечерние курсы", "диплом специалиста")


def settle(area, block):
    if block % 3:
        return
    for n, h in enumerate(area["homes"]):
        member = (block // 3 + n) % 2
        # A course lasts until this member's next rotation. Fees affect the home plan.
        skills = h.setdefault("study", [0, 0])
        if h.pop("course" + str(member), False):
            skills[member] += 1
            h["ranks"][member] = max(h["ranks"][member], 1)
        elif skills[member] < 2 and h["cash"] >= 135 and h["ties"] >= 2:
            h["cash"] -= 60
            h["expenses"] += 60
            h["course" + str(member)] = True
        if h["ties"] == 5 and h["bond"] == 3:
            h["bond"] = 4
        elif h["ties"] <= 1 and h["bond"] == 4:
            h["bond"] = 3
        # Move the whole household. A stable household id preserves invites and jobs.
        if block % 6 == 0 and not h.get("moved") and (h["cash"] < 50 or h["done"] >= 3):
            h["moved"] = block
            h["rent"] = max(120, h["rent"] - 45)
            h["outlook"] = "Переехали в соседний двор. Теперь аренда на 45 ₡ дешевле."


def profile(state, npc, day):
    key, site, slot = npc["resident"].rsplit("-", 2)
    site, slot = int(site), int(slot)
    district = state.citylife["districts"][key]
    home = district["homes"][site % 2 * 4 + slot]
    age = (
        19
        + (district["seed"] + site * 7 + slot * 11) % 41
        + (day - state.citylife["epoch"]) // 360
    )
    member = site // 2
    stage = home.get("study", [0, 0])[member]
    education = "учится" if home.get("course" + str(member)) else LEVELS[stage]
    return f"{age} г. · {education}"


def drift(state, day):
    for npc in state.npc_registry.npcs.values():
        if not npc.get("resident") or not npc.get("friend") or npc.get("grudge"):
            continue
        last = max(npc.get("spoke", -1), npc.get("bonded", state.citylife["epoch"]))
        if day - last >= 90:
            npc.update(friend=False, trust=max(0, npc["trust"] - 1))
            npc["notes"] = (
                npc.get("notes", [])
                + ["Три месяца без встреч. Общаться стало труднее."]
            )[-10:]
