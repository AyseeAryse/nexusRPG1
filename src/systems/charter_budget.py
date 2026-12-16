"""Recurring, bounded appropriations for the existing polar charter."""
from copy import deepcopy

from . import economic_ledger as ledger

KEY = "charter_budget"
DAY = 1440
SPONSOR_REF = "WB-088:L01:maintenance-program"


def install(state, cfg, first_day):
    if not cfg or KEY in state.citylife:
        return
    period, amount = cfg["interval_days"], cfg["amount"]
    if any(type(x) is not int or x <= 0 for x in (period, amount)):
        raise ValueError("Invalid charter schedule")
    sponsors = cfg.get("sponsors", {})
    seats = cfg["emergency"]["seats"]
    for actor, terms in sponsors.items():
        if (actor not in seats or actor == "JP" or not terms["basis"]
                or any(type(terms[k]) is not int or terms[k] <= 0
                       for k in ("opening", "installment", "term"))):
            raise ValueError("Invalid L-01 sponsor appropriation")
    if sponsors:
        j = ledger.book(state)
        for actor, terms in sorted(sponsors.items()):
            ledger.open_account(j, sponsor_account(actor), terms["opening"], terms["basis"])
    state.citylife[KEY] = {
        "policy": deepcopy(cfg), "next_day": first_day + period, "serial": 0,
        "calls": {}, "mandate": None, "proceedings": {}, "amount": amount,
    }


def sponsor_account(actor):
    return f"{actor}:l01_additional_maintenance_program"


def _apply_sponsors(c, journal, serial, due, maintenance):
    sponsors = c["policy"].get("sponsors", {})
    if not sponsors:
        return []
    public = c.setdefault("sponsor_totals", {"assessed": 0, "paid": 0, "arrears": 0})
    outcomes = []
    for actor, terms in sorted(sponsors.items()):
        if serial > terms["term"]:
            continue
        amount = terms["installment"]
        origin = sponsor_account(actor)
        event = f"{KEY}:sponsor:{actor}:{serial}"
        paid = int(ledger.balance(journal, origin) >= amount) * amount
        if paid:
            ledger.transfer(journal, event, origin, maintenance, paid, due * DAY + 480,
                            f"Взнос {actor} на обслуживание L-01", SPONSOR_REF)
        c["calls"][event] = {"due": due, "amount": amount, "paid": paid,
                             "reason": "paid" if paid else "insufficient"}
        public["assessed"] += amount
        public["paid"] += paid
        public["arrears"] += amount - paid
        outcomes.append(bool(paid))
    return outcomes


def public_sponsors(state):
    c = state.citylife.get(KEY, {})
    if not c.get("policy", {}).get("sponsors"):
        return None
    return dict(c.get("sponsor_totals", {"assessed": 0, "paid": 0, "arrears": 0}))


def contributions(state, day, treasury, maintenance):
    c = state.citylife.get(KEY)
    if not c:
        return []
    out = []
    j = state.economic_ledger
    while c["next_day"] <= day:
        due = c["next_day"]
        c["next_day"] += c["policy"]["interval_days"]
        c["serial"] += 1
        serial = c["serial"]
        amount = c["amount"]
        key = f"{KEY}:assessment:{serial}"
        paid = (serial not in c["policy"]["withhold_installments"]
                and ledger.balance(j, treasury) >= amount)
        c["calls"][key] = {"due": due, "amount": amount, "paid": amount if paid else 0,
                           "reason": "paid" if paid else
                           "withheld" if serial in c["policy"]["withhold_installments"] else "insufficient"}
        if paid:
            ledger.transfer(j, key, treasury, maintenance, amount, due * DAY + 480,
                            "Периодический взнос подписанта на обслуживание", "WB-088:polar-appropriation")
        out.append(paid)
        out.extend(_apply_sponsors(c, j, serial, due, maintenance))
    return out


def issue(state, *, day, contract_paid, available, needed):
    """A configured test vote; only free freight funds can be delegated."""
    c = state.citylife.get(KEY)
    if not c or c["mandate"] or not contract_paid or not needed or not available:
        return None
    p = c["policy"]["emergency"]
    event = f"{KEY}:motion:{day}"
    if event not in c["proceedings"]:
        yes = len(set(p["approvals"]) & set(p["seats"]))
        c["proceedings"][event] = {"day": day, "yes": yes, "threshold": p["threshold"]}
    if c["proceedings"][event]["yes"] < p["threshold"]:
        return None
    c["mandate"] = {
        "id": event, "issued": day, "expires": day + p["valid_days"],
        "cap": min(available, p["cap"]), "scope": "freight_to_maintenance", "used": False,
    }
    return c["mandate"]


def reallocate(state, *, day, freight, maintenance, requested, free):
    c = state.citylife.get(KEY)
    mandate = c and c["mandate"]
    if (not mandate or mandate["used"] or mandate["scope"] != "freight_to_maintenance"
            or not mandate["issued"] <= day < mandate["expires"]):
        return 0
    amount = min(requested, free, mandate["cap"])
    if amount <= 0:
        return 0
    ledger.transfer(state.economic_ledger, f"{mandate['id']}:payment", freight, maintenance,
                    amount, day * DAY + 480, "Аварийный перенос сметы по ограниченному мандату",
                    mandate["id"])
    mandate.update(used=True, amount=amount)
    return amount
