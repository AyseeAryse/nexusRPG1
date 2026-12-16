"""A share of settled mining royalties replenishes the civic works fund."""

from . import economic_ledger as ledger, regional_work

KEY = "royalty_works"
PREFIX = "ceres:royalty-works:"
DAY = 1440


def install(s, m, treasury):
    spec = treasury["cfg"].get(KEY)
    planet = m["ports"]["belt"]["planet"]
    if not spec or not regional_work.enabled(s, planet):
        return
    if (type(spec["pct"]) is not int or not 1 <= spec["pct"] <= 20
            or type(spec["vote_cycles"]) is not int or not 1 <= spec["vote_cycles"] <= 2
            or not spec["basis"]):
        raise ValueError("Invalid civic royalty allocation")
    regional = s.economic_scale[regional_work.KEY]
    treasury[KEY] = {"cleared": 0, "first_day": None, "last": None, "paid": 0,
                     "cap": spec["vote_cycles"] * regional["slot_cost"] * regional["period_limit"]}


def close(s, m, t, fund, day, minute):
    w = t.get(KEY)
    if w is None or (w["last"] is not None and w["last"]["day"] >= day):
        return None
    cfg, j = t["cfg"], s.economic_ledger
    if w["first_day"] is None:
        w["first_day"] = day
    royalty = t["royalties"] - w["cleared"]
    maximum = min(royalty * cfg[KEY]["pct"] // 100, w["cap"])
    pending = next((p["survey_cost"] for p in cfg["prospects"] if p["id"] not in t["program"]), 0)
    protected = cfg["reserve"] + cfg["common_service"] + pending
    free = 0 if t["arrears"] else max(0, ledger.balance(j, fund) - protected)
    paid = min(maximum, free)
    if paid:
        ref = PREFIX + str(day)
        ledger.transfer(j, ref, fund, regional_work.account(m["ports"]["belt"]["planet"], "fund"),
                        paid, minute, "Доля фактически полученного роялти на дополнительные районные смены", ref)
    w["cleared"] += royalty
    w["paid"] += paid
    w["last"] = {"day": day, "royalties": royalty, "paid": paid, "withheld": maximum-paid}
    return w["last"]


def check(s, m, t, fund):
    w = t.get(KEY)
    if w is None:
        return {}
    j, cfg = s.economic_ledger, t["cfg"]
    first = w["first_day"]
    if first is not None and not w["last"]:
        return {"ceres_royalty_to_civic_works": False}
    period = cfg["period_days"]
    target = regional_work.account(m["ports"]["belt"]["planet"], "fund")
    incomes, transfers = {}, []
    for key, row in j["entries"].items():
        if key.endswith(":royalty") and row["payee"] == fund:
            ref = row["reference"]
            paid_ore = j["entries"].get(ref + ":accepted")
            if (key != ref + ":royalty" or paid_ore is None or paid_ore["payee"] != row["payer"]
                    or paid_ore["minute"] != row["minute"]
                    or row["amount"] != paid_ore["amount"] * cfg["royalty_pct"] // 100):
                return {"ceres_royalty_to_civic_works": False}
            if first is None:
                continue
            # Receipts stamped at the closing minute are included before the close.
            serial = max(0, (row["minute"] - (first * DAY + 480) + period * DAY - 1) // (period * DAY))
            incomes[serial] = incomes.get(serial, 0) + row["amount"]
        if key.startswith(PREFIX):
            transfers.append((key, row))
    verified = 0
    for key, row in transfers:
        if first is None:
            return {"ceres_royalty_to_civic_works": False}
        raw_day = key.removeprefix(PREFIX)
        if not raw_day.isascii() or not raw_day.isdecimal() or len(raw_day) > 12:
            return {"ceres_royalty_to_civic_works": False}
        day = int(raw_day)
        serial, remainder = divmod(day - first, period)
        maximum = min(w["cap"], incomes.get(serial, 0) * cfg[KEY]["pct"] // 100)
        if (serial < 0 or remainder or day > w["last"]["day"] or row["reference"] != key
                or row["minute"] != day * DAY + 480 or row["payer"] != fund
                or row["payee"] != target or not 0 < row["amount"] <= maximum):
            return {"ceres_royalty_to_civic_works": False}
        verified += row["amount"]
    cleared = 0 if first is None else sum(v for k,v in incomes.items() if first + k*period <= w["last"]["day"])
    return {"ceres_royalty_to_civic_works": verified == w["paid"]
            and cleared == w["cleared"] <= t["royalties"]}
