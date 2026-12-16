"""White Garden households spend part of wages on actually delivered rations."""

from . import economic_ledger as ledger, mars_preventive_service as preventive

KEY = "mars_ration_coop"
WAGES = "WhiteGarden:grower_household_wages"


def install(s, m):
    terms = m["cfg"].get(KEY)
    if terms is None:
        return
    if (any(type(terms[k]) is not int or terms[k] <= 0 for k in ("net_wages", "cycle_food_budget", "co_pay"))
            or not 0 < terms["net_wages"] < m["cfg"]["production"]["mars_crop_operating_cost"]
            or terms["cycle_food_budget"] * 2 > terms["net_wages"]
            or not terms["basis"]):
        raise ValueError("Invalid White Garden ration compact")
    ledger.open_account(s.economic_ledger, WAGES, 0, terms["basis"])
    m[KEY] = {"wages": 0, "paid": 0, "lots": 0, "left_after_food": 0}


def wages(s, m, ref, operator, minute):
    """Keep the total grower invoice unchanged; only the counterparty changes."""
    plan = m["cfg"][KEY]
    cash = plan["net_wages"]
    ledger.transfer(s.economic_ledger, ref + ":wages", operator, WAGES, cash, minute,
                    "Заработок хозяйств за выполненные смены в теплицах", ref)
    m[KEY]["wages"] += cash
    return cash


def affordable(s, m):
    if KEY not in m:
        return 0
    return min(ledger.balance(s.economic_ledger, WAGES), m["cfg"][KEY]["cycle_food_budget"])


def consume(s, m, ate, prior_budget, operator, minute, day):
    """Rations are guaranteed while physically present; hardship is not hunger."""
    if KEY not in m:
        return None
    plan, life = m["cfg"][KEY], m[KEY]
    cost = plan["co_pay"]
    j = s.economic_ledger
    count = min(ate, prior_budget // cost)
    payment = count * cost
    if payment:
        ref = f"solar:local-rations:{day}"
        ledger.transfer(j, ref, WAGES, operator, payment, minute,
                        "Кооператив оплатил фактически выданные местные пайки", ref)
        life["paid"] += payment
        life["lots"] += count
    life["left_after_food"] = ledger.balance(j, WAGES)
    return {"paid": payment, "contributed": count, "waived": ate - count}


def check(s, m):
    if KEY not in m:
        return {}
    life, terms = m[KEY], m["cfg"][KEY]
    j = s.economic_ledger
    harvests = m["totals"].get("used_mars_parts", 0) + m.get(preventive.KEY, {}).get("reused", 0)
    return {"white_garden_wage_food": (
        0 <= life["lots"] <= m["totals"].get("eaten_mars_food", 0)
        and life["paid"] == life["lots"] * terms["co_pay"]
        and life["wages"] == harvests * terms["net_wages"]
        and life["wages"] - life["paid"] == life["left_after_food"] == ledger.balance(j, WAGES))}
