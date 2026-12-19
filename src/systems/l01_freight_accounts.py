"""Proof of public freight expenditure, excluding a contractor's private cash."""
from . import economic_ledger as ledger, market_network as market, polar_procurement as polar

PREFIX = "corridor:filters:"


def _match(row, key, reference, source, target, amount, minute):
    if not amount:
        return row is None
    return (row is not None and row["id"] == key and row["minute"] == minute
            and not row.get("imported") and market._leg(row, reference, source, target, amount))


def _base(entries, program):
    c = program["contract"]
    phase = c["state"]
    root = polar.KEY
    paid_key = root + ":settle:carrier"
    paid = entries.get(paid_key)
    if phase == "authorised":
        return {"status":"ordered", "gross":0} if not any((paid, entries.get(root + ":cost:crew"),
                                                          entries.get(root + ":cost:terminal"))) else None
    q, dispatch = c.get("quote"), c.get("dispatched_minute")
    if phase not in ("dispatched","paid") or not q or dispatch is None:
        return None
    route = program["route"]
    day_cost = route["crew_per_voyage_day"]
    days, remainder = divmod(q["crew"], day_cost)
    if remainder or not days or not 0 < q["units"] <= route["capacity"] or q != polar.tariff(route,q["units"],days):
        return None
    for group, destination in (("crew",polar.CREW),("terminal",polar.PORT)):
        key = root + ":cost:" + group
        if not _match(entries.get(key), key, polar.CONTRACT, polar.CARRIER, destination, q[group], dispatch):
            return None
    result = {"status":"in_transit", "gross":0, "handling":q["terminal"], "voyage":q["crew"]}
    if phase == "dispatched":
        return result if not paid and not c["invoice"] else None
    i = c.get("invoice")
    if (not i or c["id"] != polar.CONTRACT or i["payment_id"] != paid_key
            or i["credits"] != q["price"] or q["price"] > c["ceiling"]
            or i["issued_minute"] != i["paid_minute"] or i["paid_minute"] != dispatch + days * market.DAY
            or not _match(paid, paid_key, polar.CONTRACT, polar.FREIGHT, polar.CARRIER,
                          q["price"], i["paid_minute"])):
        return None
    return {**result, "status":"received", "gross":i["credits"], "delivered":q["units"]}


def _additional(s, m, book):
    if not market.credit_reconciles(s, m, entries=book):
        return None
    j = s.economic_ledger
    spec = m["policy"]["lunar"]
    active = m["order"] or {}
    groups = {}
    for key,r in book.items():
        ref, suffix = key.rsplit(":",1)
        if r["id"] != key or r["reference"] != ref or r.get("imported"):
            return None
        groups.setdefault(ref,{})[suffix] = r
    if active and active["id"] not in groups:
        return None
    result = dict(gross=0, delivered=0, carrier_wire=0, cash_after_credit=0,
                  draw=0, principal=0, interest=0, modules=0, handling=0, voyage=0,
                  expired=0, committed=0, outstanding=0, pending_fee=0)
    for ref,g in groups.items():
        held = g.get("reserved")
        if not held or not _match(held, ref+":reserved", ref, market.BUYER, market.ESCROW,
                                  spec["invoice_total"], held["minute"]):
            return None
        total, start = held["amount"], held["minute"]
        if ref != f"{PREFIX}{start // market.DAY}" or start % market.DAY != market.MORNING:
            return None
        if "expired" in g:
            end = start + spec["arrears_limit_days"] * market.DAY
            if set(g) != {"reserved","expired"} or ref == active.get("id") or not _match(
                    g["expired"], ref+":expired", ref, market.ESCROW, market.BUYER, total, end):
                return None
            result["expired"] += total
            continue
        is_pending = ref == active.get("id")
        if is_pending:
            if not market.collateral(j, active):
                return None
            result["committed"] += total
            if "dispatched_day" not in active:
                if set(g) != {"reserved"}:
                    return None
                continue
        costs = {
            "modules":(market.WAREHOUSE, spec["quantity"] * spec["unit_cost"]),
            "handling":(market.TERMINAL, spec["quantity"] * spec["handling_per_module"]),
            "voyage":(market.CREW, spec["voyage_cost"]),
        }
        if "voyage" not in g:
            return None
        sent = g["voyage"]["minute"]
        eta = sent + spec["voyage_days"] * market.DAY
        if (not start <= sent < start + spec["arrears_limit_days"] * market.DAY
                or sent % market.DAY != market.MORNING):
            return None
        for name,(to,value) in costs.items():
            if not _match(g.get(name), ref+":"+name, ref, market.CARRIER, to, value, sent):
                return None
            result[name] += value
        allowed = {"reserved", *costs}
        if draw := g.get("draw"):
            if draw["minute"] != sent:
                return None
            allowed.add("draw")
            result["draw"] += draw["amount"]
        if is_pending:
            if set(g) != allowed or eta != market.minute(active["arrival_day"]):
                return None
            if draw:
                result["outstanding"] += draw["amount"]
                result["pending_fee"] += active["credit"]["fee"]
            continue
        # The old loan settled through operating cash, the new one straight
        # from custody. Both cases pay exactly one gross public invoice.
        principal = g.get("principal", {}).get("amount", 0)
        fee = g.get("fee", {}).get("amount", 0)
        direct = g.get("principal", {}).get("payer") == market.ESCROW
        wire = total - principal - fee if direct else total
        if not _match(g.get("received"), ref+":received", ref, market.ESCROW, market.CARRIER, wire, eta):
            return None
        allowed.update(k for k,value in (("principal",principal),("fee",fee),("received",wire)) if value)
        if set(g) != allowed:
            return None
        result["gross"] += total
        result["carrier_wire"] += wire
        result["cash_after_credit"] += total - principal - fee
        result["principal"] += principal
        result["interest"] += fee
        result["delivered"] += spec["quantity"]
    if (result["delivered"] != m["received"] or result["committed"] != ledger.balance(j,market.ESCROW)
            or result["draw"] != result["principal"] + result["outstanding"]):
        return None
    return result


def report(s, booked, public_paid):
    p = s.citylife[polar.KEY]
    m = s.citylife.get(market.KEY)
    base = _base(s.economic_ledger["entries"], p)
    extra = _additional(s, m, booked) if m else None
    if (base is None or m and (extra is None or extra["gross"] != public_paid)):
        return {"verified":False}
    return {"verified":True, "base":base, "additional":extra,
            "gross":base["gross"] + (extra["gross"] if extra else 0)}
