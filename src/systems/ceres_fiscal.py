"""Accounting boundaries shared by the charter's decisions and disclosure."""


def liquidity(t, cash):
    """Programme cash only. Receivables and asset prices cannot fund a payment."""
    cfg = t["cfg"]
    payable = t["arrears"]
    service = cfg["common_service"]
    reserve = cfg["reserve"]
    planned = next((p["survey_cost"] for p in cfg["prospects"] if p["id"] not in t["program"]), 0)
    service_floor = payable + service + reserve
    return {
        "service_payable": payable, "next_service_plan": service, "reserve_floor": reserve,
        "next_survey_plan": planned, "cash_after_payable": cash - payable,
        "maintenance_shortfall": max(0, payable + service - cash),
        "survey_capacity": max(0, cash - service_floor),
        # Charter civic allocation requires past-due service to be actually
        # settled, not just theoretically coverable from the cash position.
        "civic_capacity": 0 if payable else max(0, cash - service_floor - planned),
    }


def civic_preview(t, w, capacity):
    """Current candidate, not an entitlement or a forecast of the next close."""
    royalty = t["royalties"] - w["cleared"]
    maximum = min(royalty * t["cfg"]["royalty_works"]["pct"] // 100, w["cap"])
    return {"royalties": royalty, "maximum": maximum, "indicative_payment": min(maximum, capacity)}
