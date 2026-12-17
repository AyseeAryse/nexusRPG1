"""Part of realized transport income may replenish receiving ports' work funds."""

from . import economic_ledger as ledger, freight_tender, mineral_market, regional_work

KEY = "freight_dividend"
ROUTE = freight_tender.ROUTE


def install(s, m):
    terms = m["cfg"].get(KEY)
    if not terms:
        return
    if not any(regional_work.enabled(s, m["ports"][dst]["planet"]) for dst in ("mars", "belt")):
        return
    if (type(terms["rate"]) is not int or not 1 <= terms["rate"] <= 25
            or type(terms["port_cap"]) is not int or terms["port_cap"] <= 0
            or not terms["basis"] or m["cfg"]["maintenance"][ROUTE]["operator"] != "belt"):
        raise ValueError("Unsupported freight dividend terms")
    m[KEY] = {"pending": [], "paid": {"mars": 0, "belt": 0}}


def register(s, m, shipment):
    book = m.get(KEY)
    if book is None or shipment["route"] != ROUTE:
        return
    dst = shipment["destination"]
    if not regional_work.enabled(s, m["ports"][dst]["planet"]):
        return
    ref = shipment["id"]
    j = s.economic_ledger["entries"]
    base = j[ref + ":freight"]
    # The manifest watch is already reserved. Do not tax the accepted goods
    # value, the freight premium, or anticipated wage-reserve releases.
    net = base["amount"] - j.get(ref + ":watch-hold", {}).get("amount", 0)
    due = net * m["cfg"][KEY]["rate"] // 100
    if due:
        book["pending"].append({"id": ref, "port": dst, "quote": due})


def protected_cash(m):
    """Ring-fence next operating period at configured maximum planned rates."""
    cfg = m["cfg"]
    production = cfg["production"]
    maintenance = sum(r["service_cost"] for r in cfg["maintenance"].values() if r["operator"] == "belt")
    work = production["belt_batch_max"] * max(production["belt_ore_work_cost"], production["belt_reclaim_work_cost"])
    minerals = m.get(mineral_market.KEY, {}).get("cfg", {})
    ore = minerals.get("stock_target", 0) * minerals.get("max_unit_bid", 0)
    liquidity_floor = minerals.get("workshop_cash_reserve", 0)
    premium = cfg.get("freight_tender", {}).get("premium_per_lot", {})
    imports = sum(l["freight"] + l["limit"] * (l["unit_price"] + premium.get(l["id"], 0))
                  for l in cfg["lanes"] if l["to"] == "belt" and (l["id"] != "moon_to_belt_food" or m.get("agroluna", {}).get("opened") is not None))
    return maintenance + max(liquidity_floor, work + imports + ore)


def distribute(s, m, minute):
    """After existing production, maintenance and orders. No unpaid tax debt."""
    book = m.get(KEY)
    if not book or not book["pending"]:
        return {}
    cfg = m["cfg"]
    j = s.economic_ledger
    operator = cfg["operating_accounts"]["belt"]
    floor = protected_cash(m)
    repair_due = any(m["wear"][route] >= rule["wear_limit"]
                     for route, rule in cfg["maintenance"].items() if rule["operator"] == "belt")
    payout = {}
    for bid in book["pending"]:
        key = bid["port"]
        out = payout.setdefault(key, {"paid": 0, "withheld": 0})
        share = min(bid["quote"], cfg[KEY]["port_cap"] - out["paid"] - out["withheld"])
        free_cash = 0 if repair_due else max(0, ledger.balance(j, operator) - floor)
        paid = min(share, free_cash)
        if paid:
            dest = regional_work.account(m["ports"][key]["planet"], "fund")
            ledger.transfer(j, bid["id"] + ":public-dividend", operator, dest, paid, minute,
                            "Доля фактически заработанного фрахта на доп. работы в порту приёмки", bid["id"])
            book["paid"][key] += paid
            out["paid"] += paid
        out["withheld"] += share - paid
    book["pending"].clear()
    return payout


def check(s, m):
    book = m.get(KEY)
    if book is None:
        return {}
    j = s.economic_ledger
    net = {"mars": 0, "belt": 0}
    funds = {regional_work.account(m["ports"][port]["planet"], "fund"): port for port in net}
    operator = m["cfg"]["operating_accounts"]["belt"]
    valid = True
    rate = m["cfg"][KEY]["rate"]
    for event, row in j["entries"].items():
        if not event.endswith(":public-dividend"):
            continue
        port = funds.get(row["payee"])
        ref = row["reference"]
        freight = j["entries"].get(ref + ":freight")
        held = j["entries"].get(ref + ":watch-hold", {}).get("amount", 0)
        valid &= (port is not None and freight is not None and row["payer"] == operator
                  and freight["payee"] == operator and row["minute"] >= freight["minute"]
                  and 0 < row["amount"] <= (freight["amount"] - held) * rate // 100)
        if port is not None:
            net[port] += row["amount"]
    return {"solar_freight_dividend": valid and net == book["paid"]}
