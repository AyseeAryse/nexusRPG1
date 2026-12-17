"""Cash-backed regional public work ordered by the existing district votes."""

from . import economic_ledger as ledger, civic_shift

KEY = "regional_work"
DAY = 1440


def account(planet, name):
    return f"regional:{planet}:{name}"


def install(s, catalog):
    cfg = s.economic_scale.get(KEY)
    if not cfg or KEY in s.citylife or not catalog:
        return
    planets = {geo[0] for geo in catalog}
    if any(type(cfg[k]) is not int or cfg[k] <= 0 for k in ("slot_cost", "site_limit", "period_limit")):
        raise ValueError("Invalid public shift quotation")
    pilot = cfg.get(civic_shift.KEY)
    if pilot and (any(type(pilot[k]) is not int or pilot[k] < 1 for k in ("minutes", "min_skill"))
                  or not any(z["key"] == pilot["zone"] and geo[1] == pilot["city"] for geo,z in catalog.items())):
        raise ValueError("Invalid municipal shift rules")
    j = ledger.book(s)
    funds = {"live": {}, "receipts": {}}
    for planet, rules in cfg["regions"].items():
        if planet not in planets:
            continue
        ledger.open_account(j, account(planet, "fund"), cfg["slot_cost"] * rules["appropriated_slots"], rules["basis"])
        ledger.open_account(j, account(planet, "escrow"), 0, "Заказы на дополнительные смены до фактического закрытия работ.")
        funds["receipts"][planet] = None
    s.citylife[KEY] = funds


def enabled(s, planet):
    return planet in s.citylife.get(KEY, {}).get("receipts", {})


def award(s, planet, zone, area, block, day):
    """Reserve only cash-backed slots against actual visible queues."""
    cfg = s.economic_scale[KEY]
    j = s.economic_ledger
    unit = cfg["slot_cost"]
    fund = account(planet, "fund")
    available = min(cfg["period_limit"], ledger.balance(j, fund) // unit)
    taken = {}
    order = sorted(range(len(area["firms"])), key=lambda i: (-area["firms"][i]["queue"], i))
    for i in order:
        count = min(area["firms"][i]["queue"], available, cfg["site_limit"])
        if count:
            taken[str(i)] = count  # JSON round-trips preserve keys and ordering.
            available -= count
    if not taken:
        return 0
    slots = sum(taken.values())
    ref = f"regional:{planet}:period:{block}"
    ledger.transfer(j, ref + ":reserve", fund, account(planet, "escrow"),
                    slots * unit, day * DAY + 480, "Резерв дополнительных смен", ref)
    s.citylife[KEY]["live"][planet] = {
        "ref": ref, "zone": zone, "due": block + 1, "slots": taken, "unit": unit,
    }
    return slots


def extra(s, zone, site, block):
    if not s:
        return 0
    award = s.citylife.get(KEY, {}).get("live", {}).get(zone["planet"])
    if not award or (award["zone"], award["due"]) != (zone["key"], block):
        return 0
    return award["slots"].get(str(site), 0)


def close(s, zone, area, block, day, work):
    """Pay only performed extra work, then release any unused capacity."""
    if not s or not enabled(s, zone["planet"]):
        return {}
    planet = zone["planet"]
    funds = s.citylife[KEY]
    award = funds["live"].get(planet)
    if not award or (award["zone"], award["due"]) != (zone["key"], block):
        return {}
    j = s.economic_ledger
    used, pay = 0, {}
    ref, unit = award["ref"], award["unit"]
    escrow = account(planet, "escrow")
    minute = day * DAY + 480
    if any(filled > award["slots"].get(str(i), 0) for i, filled in enumerate(work)):
        raise ValueError("Public works exceed reserved slots")
    player_site = civic_shift.settle(s, award, work, planet, minute, escrow, funds)
    for i, filled in enumerate(work):
        if not filled:
            continue
        used += filled
        if i == player_site:
            filled -= 1  # same physical slot; NPC does not receive a parallel payment
        if not filled:
            continue
        # Select one eligible household in the site's labour pool. Cash is a
        # real household receipt, not a firm credit added again during payroll.
        group = range((i % 2) * 4, (i % 2) * 4 + 4)
        n = min(group, key=lambda n: (area["homes"][n]["cash"], n))
        h = area["homes"][n]
        amount = filled * unit
        wallet = {"credits": h["cash"]}
        ledger.transfer(j, ref + f":site:{i}", escrow, f"household:{zone['key']}:{n}",
                        amount, minute, "Оплата фактически выполненной региональной смены", ref,
                        recipient_wallet=wallet)
        h["cash"] = wallet["credits"]
        pay[n] = pay.get(n, 0) + amount
    reserved = sum(award["slots"].values())
    idle = reserved - used
    if idle:
        ledger.transfer(j, ref + ":release", escrow, account(planet, "fund"),
                        idle * unit, minute, "Возврат резерва неиспользованных смен", ref)
    funds["receipts"][planet] = {"block": block, "used": used, "released": idle, "paid": used * unit,
                                 **({"contractor_shifts": 1} if player_site is not None else {})}
    funds["live"].pop(planet)
    return pay


def summary(s, planet, block):
    receipt = s.citylife[KEY]["receipts"][planet]
    if receipt and receipt["block"] == block:
        return {k:v for k,v in receipt.items() if k != "block"}
    return {"used": 0, "released": 0, "paid": 0}


def check(s):
    funds = s.citylife.get(KEY)
    if funds is None:
        return {}
    j = s.economic_ledger
    expected = {planet: sum(order["slots"].values()) * order["unit"]
                for planet, order in funds["live"].items()}
    checks = {"regional_work_escrow": all(
        ledger.balance(j, account(planet, "escrow")) == expected.get(planet, 0)
        for planet in funds["receipts"])}
    if civic_shift.KEY in s.economic_scale.get(KEY, {}):
        players, totals = [], {}
        for key, row in j["entries"].items():
            if not key.startswith("regional:") or ":period:" not in key or key.endswith(":reserve"):
                continue
            ref = row["reference"]
            totals[ref] = totals.get(ref, 0) + row["amount"]
            if key.endswith(":player"):
                players.append((key,row))
        rate = s.economic_scale[KEY]["slot_cost"]
        def verified(key,row):
            ref = row["reference"]
            reserved = j["entries"].get(ref + ":reserve")
            return (reserved is not None and key == ref + ":player"
                    and row["payer"] == reserved["payee"]
                    and row["payee"] == civic_shift.WALLET and row.get("payee_external")
                    and row["minute"] > reserved["minute"] and row["amount"] == rate
                    and totals[ref] == reserved["amount"])
        checks["regional_player_shift"] = all(verified(key,row) for key,row in players)
    return checks
