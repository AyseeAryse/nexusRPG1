"""Deterministic congestion allocation for an existing, physical route."""

from hashlib import blake2b

ROUTE = "ROUTE-MC"


def validate(cfg):
    auction = cfg.get("freight_tender")
    if not auction:
        return
    limits = auction["premium_per_lot"]
    lanes = {lane["id"] for lane in cfg["lanes"] if lane["route"] == ROUTE}
    if set(limits) != lanes or any(type(v) is not int or not 0 < v for v in limits.values()):
        raise ValueError("Every competing lane needs a bounded premium")
    full = cfg["route_capacity"][ROUTE]
    last_end = 0
    for start, end, slots in auction["limited_windows"]:
        if (any(type(v) is not int for v in (start, end, slots))
                or not last_end <= start < end or not 0 < slots <= full):
            raise ValueError("Invalid freight inspection window")
        last_end = end


def capacity(cfg, route, since):
    nominal = cfg["route_capacity"][route]
    if route == ROUTE and cfg.get("freight_tender"):
        for start, end, limit in cfg["freight_tender"]["limited_windows"]:
            if start <= since < end:
                return limit
    return nominal


def clear(m, state, day, slots, quote, dispatch):
    """No deposit on a bid. Only re-validated wins reserve money and stock."""
    if not slots:
        return [], None
    bids = []
    for lane in m["cfg"]["lanes"]:
        if lane["route"] != ROUTE:
            continue
        pre = quote(m, state, lane, m["cfg"]["route_capacity"][ROUTE])
        if pre:
            bids.append((pre, lane))
    requested = sum(row["qty"] for row, _ in bids)
    congested = requested > slots
    limits = m["cfg"]["freight_tender"]["premium_per_lot"]
    if congested:
        ranked = []
        for row, lane in bids:
            # Weighted by actual scarcity, not a buyer's cash balance or role.
            bp = min(10000, row["shortage"] * 10000 // row["target"])
            premium = (bp * limits[lane["id"]] + 9999) // 10000
            tie = blake2b(f"{day}:{lane['id']}".encode(), digest_size=8).digest()
            ranked.append((premium, bp, tie, lane))
        candidates = [(lane, price) for price, _, _, lane in
                      sorted(ranked, key=lambda row: row[:3], reverse=True)]
    else:
        candidates = [(lane, 0) for _, lane in bids]
    sent = []
    for lane, premium in candidates:
        if not slots:
            break
        win = dispatch(m, state, lane, day, slots, premium)
        if win:
            sent.append(win)
            slots -= win["qty"]
    if not congested:
        return sent, None
    loaded = sum(row["qty"] for row in sent)
    return sent, {"route": ROUTE, "requested": requested, "loaded": loaded,
                  "deferred": requested - loaded, "premium": sum(row.get("premium", 0) for row in sent)}
