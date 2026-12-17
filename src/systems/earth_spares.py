"""Fixed reserve of compatible greenhouse modules from an Earth industrial warehouse."""

from . import economic_ledger as ledger

KEY = "earth_spares"
SELLER = "Earth:certified_greenhouse_reserve"
LANE = "earth_to_mars_spares"


def shape(cfg, spec):
    if not spec:
        return
    cfg[KEY] = spec
    cfg["production"]["earth_parts_opening"] = spec["opening_parts"]
    # Last by design: regular Ceres orders, recovery freight and food go first.
    cfg["lanes"].append({"id": LANE, "route": "ROUTE-EM", "from": "earth", "to": "mars",
                         "cargo": "parts", "limit": spec["limit"], "safety": 1, "cycle_demand": 1,
                         "unit_price": spec["unit_price"], "freight": spec["freight"]})


def install(s, m):
    cfg = m["cfg"].get(KEY)
    if not cfg:
        return
    if (any(type(cfg[k]) is not int or cfg[k] < 1 for k in ("opening_parts", "limit", "unit_price", "freight", "reserve_cycles"))
            or cfg["limit"] > cfg["opening_parts"] or cfg["reserve_cycles"] < 2 or not cfg["basis"]):
        raise ValueError("Invalid Earth certified reserve")
    ledger.open_account(ledger.book(s), SELLER, 0, cfg["basis"])


def terms(m):
    cfg, st = m["cfg"], m["stock"]
    policy = cfg[KEY]
    if st["mars_parts"] or any(row["destination"] == "mars" and row["cargo"] == "parts" for row in m["orders"]):
        return None
    # The independent vessel must not consume the money for the paid harvest
    # or opening that same route once it is due for service.
    if m["wear"]["ROUTE-EM"] >= cfg["maintenance"]["ROUTE-EM"]["wear_limit"]:
        return None
    crop = cfg["production"]["mars_crop_operating_cost"]
    reserve = crop * policy["reserve_cycles"] + cfg["maintenance"]["ROUTE-EM"]["service_cost"]
    return ("earth_parts", st["earth_parts"], cfg["operating_accounts"]["mars"], SELLER, reserve)


def check(s, m):
    if KEY not in m["cfg"]:
        return {}
    sold = m["totals"].get("sent_earth_parts", 0)
    received = m["totals"].get("received_earth_spares", 0)
    inbound = sum(order["qty"] for order in m["orders"] if order.get("earth_spares"))
    return {"earth_spares_stock": m["stock"]["earth_parts"] == m["opening"]["earth_parts"] - sold >= 0
            and 0 <= received <= sold and inbound == sold - received,
            "earth_spares_receipts": ledger.balance(s.economic_ledger, SELLER)
            == received * m["cfg"][KEY]["unit_price"]}
