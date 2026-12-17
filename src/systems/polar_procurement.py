"""Public lunar charter cash flow, linked to the real filter shipment and reserve."""
from . import charter_budget, critical_shipment as ship, economic_ledger as ledger

FILE = "POLAR_PROCUREMENT_2387.json"
KEY = "polar_procurement"
TREASURY = "JP:appropriated_polar_program"
FREIGHT = "L01:earmarked_freight"
MAINTENANCE = "L01:earmarked_filter_maintenance"
CARRIER = "SC9:polar_contract_operating_cash"
CREW = "polar:crew_and_operations_receipts"
PORT = "polar:terminal_and_handling_receipts"
WORKSHOP = "L01:filter_workshop_receipts"
CONTRACT = "L01:earth_moon_filter_base_freight"


def tariff(route, units, voyage_days):
    """Contracted capacity, voyage labour, terminal costs, and service margin."""
    if type(units) is not int or not 0 < units <= route["capacity"]:
        raise ValueError("Cargo does not fit the contracted window")
    crew = voyage_days * route["crew_per_voyage_day"]
    terminal = route["port_fixed"] + units * route["handling_per_unit"]
    cost = crew + terminal
    margin = (cost * route["margin_bp"] + 9999) // 10000
    return {"units": units, "crew": crew, "terminal": terminal, "cost": cost,
            "margin": margin, "price": cost + margin}


def install(state, cfg, shipment, now):
    """New campaigns only; do not invent past positions for legacy saves."""
    if not cfg or not shipment or KEY in state.citylife:
        return
    allocations = cfg["appropriation"]
    route = cfg["route"]
    ceiling = tariff(route, route["capacity"], shipment["voyage_days"])
    if (sum(allocations.values()) > cfg["treasury_opening"]
            or allocations["freight"] < ceiling["price"]
            or route["carrier_working_cash"] < ceiling["cost"]
            or min(allocations.values()) <= 0 or cfg["maintenance_per_module"] <= 0
            or any(r["delivered"] > route["capacity"] for r in shipment["routes"].values())):
        raise ValueError("Unfunded or overbooked initial polar procurement plan")
    cycle = cfg.get("charter_cycle") or {}
    if (term := cycle.get("base_term")) is not None and (
            type(term) is not int or not 0 < term <= 120
            or term * cycle["amount"] > cfg["treasury_opening"] - sum(allocations.values())):
        raise ValueError("Base maintenance schedule exceeds its own appropriation")
    j = ledger.book(state)
    for name, opening, basis in (
        (TREASURY, cfg["treasury_opening"], cfg["signatory"] + ". Сумма для плейтеста, не вся казна."),
        (FREIGHT, 0, "Целевой счёт базового фрахта по хартии; не резерв наследника."),
        (MAINTENANCE, 0, "Целевая смета пятидневного восстановления местного резерва."),
        (CARRIER, route["carrier_working_cash"], "Оборотный остаток TerraLogistics для этого маршрута; не капитал компании."),
        (CREW, 0, "Поступления операционным подрядчикам по рейсу."),
        (PORT, 0, "Поступления терминалу за обработку партии."),
        (WORKSHOP, 0, "Поступления лунной мастерской за выполненное восстановление."),
    ):
        ledger.open_account(j, name, opening, basis)
    for key, target, purpose in (
        ("freight", FREIGHT, "Взнос подписанта на базовый фрахт"),
        ("maintenance", MAINTENANCE, "Взнос подписанта на восстановление фильтров"),
    ):
        ledger.transfer(j, f"{KEY}:contribution:{key}", TREASURY, target,
                        allocations[key], now, purpose, "WB-088:polar-appropriation")
    charter_budget.install(state, cfg.get("charter_cycle"), (now - 480) // 1440)
    state.citylife[KEY] = {
        "version": 1, "route": dict(route), "repair_unit_cost": cfg["maintenance_per_module"],
        "opened_minute": now, "repair_orders": {},
        **({"opening_appropriation": dict(allocations)} if cycle.get("base_term") else {}),
        "contract": {"id": CONTRACT, "authorised_minute": now, "ceiling": ceiling["price"],
                     "state": "authorised", "invoice": None},
    }


def settle_shipment(state, progress, shipment):
    """Pay costs on actual dispatch, settle the invoice on actual arrival."""
    p = state.citylife.get(KEY)
    if not p or progress["stage"] not in ("in_transit", "arrived"):
        return
    contract = p["contract"]
    if contract["state"] == "paid":
        return
    route = shipment["routes"][progress["route"]]
    days = shipment["voyage_days"]
    dispatch = progress["opened_minute"] + ship.dispatch_days(progress, route) * ship.MINUTES_PER_DAY
    quote = tariff(p["route"], route["delivered"], days)
    j = state.economic_ledger
    if contract["state"] == "authorised":
        if quote["price"] > contract["ceiling"] or ledger.balance(j, CARRIER) < quote["cost"]:
            raise ValueError("Shipment exceeds funded contract")
        for suffix, account, amount, reason in (
            ("crew", CREW, quote["crew"], "Операционная смена и работа в рейсе"),
            ("terminal", PORT, quote["terminal"], "Терминал и обработка партии"),
        ):
            ledger.transfer(j, f"{KEY}:cost:{suffix}", CARRIER, account, amount, dispatch,
                            reason, CONTRACT)
        contract.update(state="dispatched", dispatched_minute=dispatch, quote=quote)
    if progress["stage"] == "arrived":
        arrival = dispatch + days * ship.MINUTES_PER_DAY
        payment = ledger.transfer(j, f"{KEY}:settle:carrier", FREIGHT, CARRIER,
                                  quote["price"], arrival, "Фрахт по факту приёмки", CONTRACT)
        contract.update(state="paid", invoice={"issued_minute": arrival, "paid_minute": arrival,
                                             "credits": quote["price"], "payment_id": payment["id"]})


def voluntary_quote(state):
    """Playtest: the current gap for one planned repair, not an allocation of power."""
    p = state.citylife.get(KEY)
    if not p or charter_budget.public_sponsors(state) is None:
        return 0
    return max(0, p["repair_unit_cost"] - ledger.balance(state.economic_ledger, MAINTENANCE))


def accept_voluntary_funds(state, incident_id, quote, minute):
    event = f"{KEY}:voluntary:{incident_id}"
    j = state.economic_ledger
    if (event in j["entries"] or type(quote) is not int or quote <= 0
            or quote != voluntary_quote(state) or state.character["credits"] < quote):
        return False
    ledger.transfer(j, event, "player", MAINTENANCE, quote, minute,
                    "Добровольный целевой взнос на плановый ремонт L-01",
                    "L01:voluntary-no-authority", wallet=state.character)
    return True


def repair(state, requested, minute, block):
    """Settle actual recoveries, bounded by the cash of their own programme."""
    p = state.citylife.get(KEY)
    if not p:
        return requested
    day = (minute - 480) // 1440
    event = f"{KEY}:repair:{block}"
    if event in p["repair_orders"]:
        return p["repair_orders"][event]["funded"]
    j = state.economic_ledger
    unit = p["repair_unit_cost"]
    c = state.citylife.get(charter_budget.KEY)
    already_closed = bool(c and "base_closed_on" in c)
    assessments, cured = charter_budget.contributions(
        state, day, TREASURY, MAINTENANCE, track_cures=True)
    needed = max(0, requested * unit - ledger.balance(j, MAINTENANCE))
    free = ledger.balance(j, FREIGHT) if p["contract"]["state"] == "paid" else 0
    cap = c["policy"]["emergency"]["cap"] if c else 0
    if needed and min(free, cap) >= max(1, unit - ledger.balance(j, MAINTENANCE)):
        charter_budget.issue(state, day=day, contract_paid=p["contract"]["state"] == "paid",
                             available=free, needed=needed)
        moved = charter_budget.reallocate(state, day=day, freight=FREIGHT, maintenance=MAINTENANCE,
                                           requested=needed, free=free)
    else:
        moved = 0
    funded = min(requested, ledger.balance(j, MAINTENANCE) // unit)
    if funded:
        ledger.transfer(j, event, MAINTENANCE, WORKSHOP, funded * unit, minute,
                        f"Принято восстановленных модулей: {funded}", "L01:filter_maintenance")
    p["repair_orders"][event] = {"minute": minute, "requested": requested, "funded": funded,
                                 "cost": funded * unit, "received_assessments": sum(assessments),
                                 "missed_assessments": assessments.count(False), "reallocated": moved}
    if cured:
        p["repair_orders"][event]["charter_arrears_paid"] = cured
    if c and not already_closed and "base_closed_on" in c:
        p["repair_orders"][event]["base_appropriation_closed"] = True
    return funded
