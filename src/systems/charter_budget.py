"""Recurring, bounded appropriations for the existing polar charter."""
from copy import deepcopy
from hashlib import sha256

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
                       for k in ("opening", "installment", "term"))
                or not terms["term"] <= 120 or terms["installment"] * terms["term"] > terms["opening"]):
            raise ValueError("Invalid L-01 sponsor appropriation")
    review = cfg.get("sponsor_review")
    review_until = None
    if review is not None:
        days, bp = review["days"], review["chance_bp"]
        if type(days) is not int or days <= 0 or type(bp) is not int or not 0 <= bp <= 10_000:
            raise ValueError("Invalid L-01 sponsor review terms")
        draw = int.from_bytes(sha256(f"l01-review-v1:{state.id}".encode()).digest()[:8], "big")
        if sponsors and draw % 10_000 < bp:
            review_until = first_day + days
    if sponsors:
        j = ledger.book(state)
        for actor, terms in sorted(sponsors.items()):
            ledger.open_account(j, sponsor_account(actor), terms["opening"], terms["basis"])
    state.citylife[KEY] = {
        "policy": deepcopy(cfg), "next_day": first_day + period, "serial": 0,
        "calls": {}, "mandate": None, "proceedings": {}, "amount": amount,
    }
    if review_until is not None:
        state.citylife[KEY]["sponsor_review_until"] = review_until


def sponsor_account(actor):
    return f"{actor}:l01_additional_maintenance_program"


def _apply_sponsors(c, journal, serial, due, maintenance):
    sponsors = c["policy"].get("sponsors", {})
    if not sponsors:
        return []
    public = c.setdefault("sponsor_totals", {"assessed": 0, "paid": 0, "arrears": 0})
    outcomes = []
    pending = _pending(c)
    for actor, terms in sorted(sponsors.items()):
        if serial > terms["term"]:
            continue
        amount = terms["installment"]
        origin = sponsor_account(actor)
        event = f"{KEY}:sponsor:{actor}:{serial}"
        on_hold = _review_blocks_payment(c, due)
        paid = amount if not on_hold and ledger.balance(journal, origin) >= amount else 0
        if paid:
            ledger.transfer(journal, event, origin, maintenance, paid, due * DAY + 480,
                            f"Взнос {actor} на обслуживание L-01", SPONSOR_REF)
        c["calls"][event] = {"due": due, "amount": amount, "paid": paid,
                             "reason": "paid" if paid else "review" if on_hold else "insufficient"}
        public["assessed"] += amount
        public["paid"] += paid
        public["arrears"] += amount - paid
        if not paid:
            pending.append(event)
        outcomes.append(bool(paid))
    return outcomes


def public_sponsors(state):
    c = state.citylife.get(KEY, {})
    if not c.get("policy", {}).get("sponsors"):
        return None
    return dict(c.get("sponsor_totals", {"assessed": 0, "paid": 0, "arrears": 0}))


def _review_blocks_payment(c, day):
    return day < c.get("sponsor_review_until", day)


def _pending(c):
    # A save created before late settlement did not maintain a queue.
    if "sponsor_due" not in c:
        prefix = f"{KEY}:sponsor:"
        c["sponsor_due"] = sorted(
            (key for key, row in c["calls"].items() if key.startswith(prefix) and not row["paid"]),
            key=lambda key: (c["calls"][key]["due"], key),
        )
    return c["sponsor_due"]


def _settle_due(c, journal, maintenance, day):
    """Use existing earmarked liquidity only, paying each actor's oldest dues first."""
    if not c["policy"].get("sponsors") or _review_blocks_payment(c, day):
        return 0
    pending = _pending(c)
    kept = []
    repaid = 0
    for event in pending:
        row = c["calls"][event]
        actor = event.split(":")[2]
        origin = sponsor_account(actor)
        amount = row["amount"]
        if row["due"] >= day or ledger.balance(journal, origin) < amount:
            kept.append(event)
            continue
        ledger.transfer(journal, event, origin, maintenance, amount, day * DAY + 480,
                        f"Погашение просроченного взноса {actor} на L-01", SPONSOR_REF)
        row.update(paid=amount, reason="paid_late", settled_day=day)
        repaid += amount
    pending[:] = kept
    if repaid:
        public = c["sponsor_totals"]
        public["paid"] += repaid
        public["arrears"] -= repaid
    return repaid


def contributions(state, day, treasury, maintenance, *, track_cures=False):
    c = state.citylife.get(KEY)
    if not c:
        return ([], 0) if track_cures else []
    out = []
    repaid = 0
    j = state.economic_ledger
    policy = c["policy"]
    term = policy.get("base_term")
    final_serial = max([term, *(x["term"] for x in policy.get("sponsors", {}).values())]) if term else None
    while c["next_day"] is not None and c["next_day"] <= day:
        due = c["next_day"]
        repaid += _settle_due(c, j, maintenance, due)
        c["serial"] += 1
        serial = c["serial"]
        c["next_day"] = None if serial == final_serial else due + policy["interval_days"]
        if term is None or serial <= term:
            amount = c["amount"]
            key = f"{KEY}:assessment:{serial}"
            paid = (serial not in policy["withhold_installments"]
                    and ledger.balance(j, treasury) >= amount)
            c["calls"][key] = {"due": due, "amount": amount, "paid": amount if paid else 0,
                               "reason": "paid" if paid else
                               "withheld" if serial in policy["withhold_installments"] else "insufficient"}
            if paid:
                ledger.transfer(j, key, treasury, maintenance, amount, due * DAY + 480,
                                "Периодический взнос подписанта на обслуживание", "WB-088:polar-appropriation")
            out.append(paid)
            if serial == term:
                c["base_closed_on"] = due
        out.extend(_apply_sponsors(c, j, serial, due, maintenance))
    repaid += _settle_due(c, j, maintenance, day)
    return (out, repaid) if track_cures else out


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
