"""Published line items for sovereign appropriations to L-01, not state wealth."""

from . import charter_budget as charter, market_network as market, polar_procurement as polar

ACTORS = (("JP", "Японский подписант"), ("US", "Американский подписант"),
          ("CN", "Китайский подписант"), ("RU", "Российский подписант"),
          ("IN", "Индийский подписант"))


def _amount(j, key, payer, payee, reference):
    row = j["entries"].get(key)
    if (row and row["id"] == key and row["payer"] == payer and row["payee"] == payee
            and row["reference"] == reference and not row.get("imported")
            and not row.get("payer_external") and not row.get("payee_external")
            and type(row["amount"]) is int and row["amount"] > 0):
        return row["amount"]
    return None


def _programme(j, source, label, seed_entries, calls, recipient, reference,
               count, installment, last_day, cycle_serial):
    account = j["accounts"].get(source)
    if account is None:
        return None
    paid_at_open = 0
    reconciles = True
    for key, destination, ref, target in seed_entries:
        value = _amount(j, key, source, destination, ref)
        reconciles &= value is not None and value == target
        paid_at_open += value or 0
    assessed = settled = arrears = 0
    for serial, key, call in calls:
        if call:
            value = _amount(j, key, source, recipient, reference)
            amount, paid = call["amount"], call["paid"]
            when = call.get("settled_day", call["due"])
            reconciles &= ((amount == installment and paid == 0 and key not in j["entries"])
                           or (paid == amount == installment and value == paid
                               and j["entries"][key]["minute"] == when * charter.DAY + 480))
            assessed += amount
            settled += value or 0
            arrears += amount - paid
        elif serial <= cycle_serial or key in j["entries"]:
            reconciles = False
    reconciles &= account["opening"] - paid_at_open - settled == account["balance"]
    return {
        "label": label, "opening": account["opening"], "basis": account["basis"],
        "verified": bool(reconciles),
        "paid": paid_at_open + settled if reconciles else None,
        "remaining": account["balance"] if reconciles else None,
        "overdue": arrears if reconciles else None,
        "unassessed": count * installment - assessed if reconciles and count is not None else None,
        "last_assessment_day": last_day,
    }


def statement(s):
    """Read bounded, named programmes only; do not backfill unrecorded authority."""
    c = s.citylife.get(charter.KEY)
    extra = s.citylife.get(market.KEY)
    term = c["policy"].get("base_term") if c else None
    if not (term and extra):
        return None
    j, policy = s.economic_ledger, c["policy"]
    grants = {r["actor"]: r["credits"] for r in extra["policy"]["lunar"]["opening_funds"]["appropriation"]}
    opened = (s.citylife[polar.KEY]["opened_minute"] - 480) // charter.DAY
    serial = c["serial"]
    rows = []

    def repeating(source, label, initial, count, amount, prefix, reference):
        entries = [(n, key, c["calls"].get(key)) for n in range(1, count + 1)
                   for key in (f"{prefix}:{n}",)]
        return _programme(j, source, label, initial, entries, polar.MAINTENANCE, reference,
                          count, amount, opened + count * policy["interval_days"], serial)

    for actor, title in ACTORS:
        source = f"{actor}:appropriated_supplemental_supply"
        programmes = [_programme(j, source, "Совместная товарная поставка",
                                 [(f"corridor:grant:{actor}", market.BUYER,
                                   "WB-083:separate-appropriations", grants[actor])],
                                 [], None, None, 0, 0, None, serial)]
        if actor == "JP":
            # Existing opening legs are authoritative; the dates and amount
            # still have to match the actual programme and the cash replay.
            prefix = f"{polar.KEY}:contribution:"
            p = s.citylife[polar.KEY]
            opening = p.get("opening_appropriation")
            initial = [(prefix + item, dest, "WB-088:polar-appropriation",
                        opening[item] if opening else None)
                       for item, dest in (("freight", polar.FREIGHT), ("maintenance", polar.MAINTENANCE))]
            programmes.append(repeating(polar.TREASURY, "Базовый фрахт и обслуживание",
                                        initial, term, c["amount"], f"{charter.KEY}:assessment",
                                        "WB-088:polar-appropriation"))
        elif sponsor := policy.get("sponsors", {}).get(actor):
            programmes.append(repeating(charter.sponsor_account(actor), "Дополнительное обслуживание",
                                        [], sponsor["term"], sponsor["installment"],
                                        f"{charter.KEY}:sponsor:{actor}", charter.SPONSOR_REF))
        rows.append({"actor": title, "programmes": [r for r in programmes if r is not None]})
    return rows
