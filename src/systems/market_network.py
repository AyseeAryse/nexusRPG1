"""Scheduled trade in the industry corridor: distinct routes, one handling shift.

Prices, quantities and closure windows are scenario data, not galactic canon.
Only the active trade lanes use this service; distant settlements need not
instantiate actors, cargo or market objects. Public receipts are projections.
"""
from . import economic_ledger as ledger

FILE = "CORRIDOR_COMMERCE_2387.json"
KEY = "corridor_commerce"
DAY = 1440
MORNING = 480
BUYER = "L01:supplemental_supply_appropriation"
ESCROW = "L01:supplemental_supply_escrow"
CARRIER = "SC9:corridor_calloff_operating"
WAREHOUSE = "MC1:certified_module_sales"
TERMINAL = "Sector7:handling_receipts"
CREW = "SC9:corridor_line_operating_receipts"
LENDER = "CL12:experimental_carriage_credit_line"
SOURCE = "Грузовой бюллетень · Доки Сектора 7"


def minute(day):
    return day * DAY + MORNING


def opening_basis(sources, amount):
    if not sources or any(type(row["credits"]) is not int or row["credits"] <= 0 or not row["basis"]
                          for row in sources) or sum(row["credits"] for row in sources) != amount:
        raise ValueError("Untraceable opening balance")
    return " ".join(f'{row["credits"]} ₡: {row["basis"]}' for row in sources)


def install(state, config, site, day):
    if not config or KEY in state.citylife or not site:
        return
    # Supply receipts use the existing calendar and map, not an invented system.
    spec = config["lunar"]
    prod = config["production"]
    credit = config["credit"]
    if (site["building"] != config["terminal"]
            or type(config["capacity_points"]) is not int or config["capacity_points"] < 1
            or config["food_lots_per_point"] < 1
            or config["food_max_wait_days"] < 5 or config["activation_days"] < 0
            or any(a < 0 or b <= a for a, b in config["closures"])
            or min(v for k, v in spec.items() if k != "opening_funds") <= 0 or spec["voyage_days"] > 5
            or min(prod[k] for k in ("opening_cores", "batch_quantity", "days_between_batches",
                                     "start_below", "energy_and_labor_per_unit")) <= 0 or not prod["basis"]
            or spec["quantity"] * spec["points_per_module"] > config["capacity_points"]
            or spec["invoice_total"] < dispatch_cost(spec) or spec["carrier_opening"] < dispatch_cost(spec)
            or spec["arrears_limit_days"] < 5
            or not 0 < credit["draw_cap"] <= credit["lender_cash"]
            or not 0 <= credit["fee_bp"] <= 10000 or not credit["basis"]):
        raise ValueError("Invalid trade corridor calibration")
    grants = spec["opening_funds"]["appropriation"]
    opening_basis(grants, spec["buyer_opening"])
    if len(grants) != 5 or {r["actor"] for r in grants} != {"JP", "US", "CN", "RU", "IN"}:
        raise ValueError("National grants need five distinct signatories")
    carrier_basis = opening_basis(spec["opening_funds"]["operator"], spec["carrier_opening"])
    j = ledger.book(state)
    for key, amount, basis in (
        (BUYER, 0, "Совместная смета поставок; платят национальные счета WB-083, не казна альянса."),
        (ESCROW, 0, "Оплата зарезервированной очередной партии по факту приёмки."),
        (CARRIER, spec["carrier_opening"], carrier_basis),
        (WAREHOUSE, 0, "Поступления LunarTech по приёмке со склада. Реинвестируются в выпуск годных модулей."),
        (prod["materials_destination"], 0, "Оплата энергоснабжения, проверок и смен сертификации."),
        (TERMINAL, 0, "Сборы за фактически занятую разгрузочную смену."),
        (CREW, 0, "Оплата работы перевозчика и расходов по фактически отправленному рейсу."),
        (LENDER, credit["lender_cash"], credit["basis"]),
    ):
        ledger.open_account(j, key, amount, basis)
    for line in grants:
        actor = line["actor"]
        account = f"{actor}:appropriated_supplemental_supply"
        ledger.open_account(j, account, line["credits"], line["basis"] + " Сумма плейтеста, не вся казна.")
        ledger.transfer(j, f"corridor:grant:{actor}", account, BUYER, line["credits"], minute(day),
                        "Целевой взнос в совместную товарную смету", "WB-083:separate-appropriations")
    state.citylife[KEY] = {
        "policy": config, "epoch": day, "next_order": day + config["activation_days"],
        "initial_modules": spec["available_modules"], "available_modules": spec["available_modules"],
        "in_transit": 0, "received": 0, "order": None, "report": None, "reports": [],
        "initial_cores": prod["opening_cores"], "cores": prod["opening_cores"],
        "produced": 0, "next_production": day + config["activation_days"],
    }


def dispatch_cost(spec):
    return spec["quantity"] * (spec["unit_cost"] + spec["handling_per_module"]) + spec["voyage_cost"]


def active(state, day):
    m = state.citylife.get(KEY)
    return m if m and day - m["epoch"] >= m["policy"]["activation_days"] else None


def posting(state, order, suffix, source, target, amount, day, label):
    return ledger.transfer(state.economic_ledger, f"{order['id']}:{suffix}", source, target,
                           amount, minute(day), label, order["id"])


def capacity(m, day):
    cfg = m["policy"]
    elapsed = day - m["epoch"]
    return 0 if any(a <= elapsed < b for a, b in cfg["closures"]) else cfg["capacity_points"]


def can_book(state, m, spec):
    j = state.economic_ledger
    return (m["available_modules"] >= spec["quantity"]
            and ledger.balance(j, BUYER) >= spec["invoice_total"])


def collateral(j, order):
    reserved = j["entries"].get(order["id"] + ":reserved")
    return (_leg(reserved, order["id"], BUYER, ESCROW, order["total"])
            and ledger.balance(j, ESCROW) == order["total"])


def _leg(row, ref, payer, payee, amount):
    return bool(row and row["reference"] == ref and row["payer"] == payer
                and row["payee"] == payee and row["amount"] == amount
                and not row.get("payer_external") and not row.get("payee_external"))


def loan_due(m):
    order = m["order"] or {}
    loan = order.get("credit")
    if not loan:
        return None
    return {**{k: loan[k] for k in ("principal", "fee")}, "days": loan["due_day"] - m["epoch"]}


def settle_invoice(state, order, day):
    """Settle the full invoice once, after arrival, without routing collateral twice."""
    if not collateral(state.economic_ledger, order):
        raise ValueError("Accepted invoice does not match its reserved funds")
    credit = order.get("credit")
    direct = credit and credit.get("settlement") == "reserved_invoice"
    if direct:
        # New disbursements come with an assignment of proceeds. No exposure
        # to the carrier's other creditors on the day the invoice is paid.
        balance = order["total"] - credit["principal"] - credit["fee"]
        if balance < 0:
            raise ValueError("Assigned debt exceeds confirmed invoice")
        for key, label in (("principal", "Возврат тела ссуды из подтверждённой оплаты"),
                           ("fee", "Комиссия кредитной линии из подтверждённой оплаты")):
            if credit[key]:
                posting(state, order, key, ESCROW, LENDER, credit[key], day, label)
        if balance:
            posting(state, order, "received", ESCROW, CARRIER, balance, day,
                    "Перевозчику перечислен остаток принятой накладной")
    else:
        posting(state, order, "received", ESCROW, CARRIER, order["total"], day,
                "Лунная партия принята и оплачена")
        if credit:
            # Existing disbursements retain their original terms.
            for key, label in (("principal", "Погашение оборотной ссуды"),
                               ("fee", "Вознаграждение кредитору")):
                if credit[key]:
                    posting(state, order, key, CARRIER, LENDER, credit[key], day, label)


def credit_reconciles(state, m, *, entries=None):
    """Corroborate contract exposure and receipts, not only net cash."""
    active = m["order"] or {}
    active_loan = active.get("credit")
    cfg = m["policy"]["credit"]
    book = entries if entries is not None else {key: row for key, row in state.economic_ledger["entries"].items()
                                                if key.startswith("corridor:filters:")}
    debits = set()
    verified = set()
    for key, draw in book.items():
        if not key.endswith(":draw"):
            continue
        ref = key.rsplit(":", 1)[0]
        debits.add(ref)
        principal = draw["amount"]
        held = book.get(ref + ":reserved")
        if (not _leg(draw, ref, LENDER, CARRIER, principal)
                or not 0 < principal <= cfg["draw_cap"]
                or not held or not _leg(held, ref, BUYER, ESCROW, held["amount"])
                or held["minute"] > draw["minute"]
                or ref + ":expired" in book):
            return False
        fee = (principal * cfg["fee_bp"] + 9999) // 10000
        if principal + fee > held["amount"]:
            return False
        if ref == active.get("id"):
            if (not active_loan or active_loan["principal"] != principal or active_loan["fee"] != fee
                    or active_loan["due_day"] != active.get("arrival_day")
                    or draw["minute"] != minute(active["dispatched_day"])
                    or not collateral(state.economic_ledger, active)):
                return False
            continue
        paid = book.get(ref + ":principal")
        if not paid or paid["payer"] not in (CARRIER, ESCROW):
            return False
        payer = paid["payer"]
        due = draw["minute"] + m["policy"]["lunar"]["voyage_days"] * DAY
        if paid["minute"] != due or not _leg(paid, ref, payer, LENDER, principal):
            return False
        verified.add(ref + ":principal")
        gross = held["amount"]
        net = gross - principal - fee if payer == ESCROW else gross
        for suffix, source, target, amount in ((":fee", payer, LENDER, fee),
                                               (":received", ESCROW, CARRIER, net)):
            key = ref + suffix
            leg = book.get(key)
            if amount and (_leg(leg, ref, source, target, amount) and leg["minute"] == due):
                if suffix == ":fee":
                    verified.add(key)
            elif amount or leg:
                return False
    return ((not active_loan or active.get("id") in debits)
            and verified == {key for key in book if key.endswith((":principal", ":fee"))}
            and (not active_loan or active["id"] + ":received" not in book))


def dispatch_filters(state, m, row, day, spec):
    order = m["order"]
    points = spec["points_per_module"] * spec["quantity"]
    if points > row["capacity"]:
        row["filters_waiting"] = order["quantity"]
        return
    j = state.economic_ledger
    if not collateral(j, order):
        row["filters_waiting"] = order["quantity"]
        return
    shortfall = max(0, dispatch_cost(spec) - ledger.balance(j, CARRIER))
    if shortfall:
        credit = m["policy"]["credit"]
        fee = (shortfall * credit["fee_bp"] + 9999) // 10000
        if (shortfall > min(credit["draw_cap"], ledger.balance(j, LENDER))
                or shortfall + fee > order["total"]):
            row["filters_waiting"] = order["quantity"]
            return
        posting(state, order, "draw", LENDER, CARRIER, shortfall, day,
                "Оборотная ссуда под заключённый договор перевозки")
        order["credit"] = {"principal": shortfall, "fee": fee, "due_day": day + spec["voyage_days"],
                           "settlement": "reserved_invoice"}
    qty = order["quantity"]
    for suffix, dest, amount, label in (
        ("modules", WAREHOUSE, qty * spec["unit_cost"], "Списано со склада годных модулей"),
        ("handling", TERMINAL, qty * spec["handling_per_module"], "Занята грузовая смена"),
        ("voyage", CREW, spec["voyage_cost"], "Отправка Земля — Луна"),
    ):
        posting(state, order, suffix, CARRIER, dest, amount, day, label)
    m["available_modules"] -= qty
    m["in_transit"] += qty
    row["filter_points"] = points
    row["filters_dispatched"] = qty
    order.update(dispatched_day=day, arrival_day=day + spec["voyage_days"])


def manufacture(state, m, day):
    spec = m["policy"]["production"]
    if day < m["next_production"] or m["available_modules"] > spec["start_below"]:
        return 0
    j = state.economic_ledger
    unit = spec["energy_and_labor_per_unit"]
    qty = min(spec["batch_quantity"], m["cores"], ledger.balance(j, WAREHOUSE) // unit)
    if not qty:
        return 0
    event = f"corridor:certification:{day}"
    ledger.transfer(j, event, WAREHOUSE, spec["materials_destination"], qty * unit,
                    minute(day), f"Выход после сертификации: {qty}", event)
    m["next_production"] = day + spec["days_between_batches"]
    m["cores"] -= qty
    m["produced"] += qty
    m["available_modules"] += qty
    return qty


def begin(state, day, lunar_stock):
    m = active(state, day)
    if m is None:
        return
    old = m["report"]
    if old and old["day"] >= day:
        raise ValueError("Trade window already processed")
    row = {"id": f"corridor-commerce:{day}", "day": day, "capacity": capacity(m, day),
           "filter_points": 0, "food_points": 0}
    m["report"] = row
    spec = m["policy"]["lunar"]
    order = m["order"]
    if order and order.get("arrival_day", day + 1) <= day:
        arrival_day = order["arrival_day"]
        settle_invoice(state, order, arrival_day)
        if order.get("credit"):
            row["filter_credit_settled"] = True
        qty = order["quantity"]
        m["in_transit"] -= qty
        m["received"] += qty
        row["filters_received"] = qty
        m["order"] = order = None
    if order and "arrival_day" not in order and day >= order["expires_day"]:
        # No shipment or expenditure occurred. Release the reservation; expiry isn't a payment.
        posting(state, order, "expired", ESCROW, BUYER, order["total"], day, "Возврат резерва при истечении брони")
        row["filter_expired"] = order["quantity"]
        m["order"] = order = None
    output = manufacture(state, m, day)
    if output:
        row["filters_produced"] = output
    if lunar_stock is not None and not order and day >= m["next_order"]:
        m["next_order"] = day + spec["reorder_interval_days"]
        if lunar_stock <= spec["reorder_at_or_below"]:
            if can_book(state, m, spec):
                order = {"id": f"corridor:filters:{day}", "quantity": spec["quantity"],
                         "expires_day": day + spec["arrears_limit_days"], "total": spec["invoice_total"]}
                posting(state, order, "reserved", BUYER, ESCROW, order["total"], day,
                        "Средства на следующую партию зарезервированы")
                m["order"] = order
            else:
                row["filter_unfunded"] = True
    if order and "arrival_day" not in order:
        dispatch_filters(state, m, row, day, spec)


def accept_food(state, day, quantity):
    """A funded local contractor's lot is indivisible; do not post partial receipts."""
    m = active(state, day)
    if m is None:
        return True
    row = m["report"]
    if row is None or row["day"] != day:
        raise ValueError("Unopened terminal window")
    divisor = m["policy"]["food_lots_per_point"]
    points = (quantity + divisor - 1) // divisor
    if row["filter_points"] + row["food_points"] + points > row["capacity"]:
        row["food_waiting"] = quantity
        return False
    row["food_points"] += points
    row["food_accepted"] = quantity
    return True


def food_limit(state, day):
    m = active(state, day)
    if m:
        return m["policy"]["capacity_points"] * m["policy"]["food_lots_per_point"]
    return None


def food_timeout(state, day, order):
    m = active(state, day)
    if m and day >= order.get("first_due", order["due"]) + m["policy"]["food_max_wait_days"]:
        m["report"]["food_released"] = order["qty"]
        return True
    return False


def received_filters(state, day):
    m = active(state, day)
    if m and m["report"] and m["report"]["day"] == day:
        return m["report"].get("filters_received", 0)
    return 0


def close(state, day):
    m = active(state, day)
    if m:
        from . import ceres_nutrients
        ceres_nutrients.after_terminal(state,day,m["report"])
        m["reports"] = (m["reports"] + [m["report"]])[-6:]


def feed(state):
    m = state.citylife.get(KEY)
    if not m or state.current_location.get("planet") not in {"Земля", "Луна"}:
        return []
    rows = []
    for r in m["reports"]:
        bits = []
        if not r["capacity"]:
            bits.append("Перегрузочная смена закрыта. Грузы в пути идут по графику; новые партии не обрабатывают.")
        if r.get("filters_produced"):
            bits.append(f"Выпущено после сертификации модулей: {r['filters_produced']}.")
        if r.get("filters_dispatched"):
            bits.append(f"На Луну отправлено модулей: {r['filters_dispatched']}.")
        if r.get("filters_received"):
            bits.append(f"Лунная смена приняла модулей: {r['filters_received']}.")
        if r.get("filter_credit_settled"):
            bits.append("Оборотная ссуда перевозчика по этой партии погашена после приёмки.")
        if r.get("food_waiting"):
            bits.append(f"Нью-Токио ждёт районные рационы: {r['food_waiting']} партий не прошли перегрузку.")
        if r.get("nutrient_points"):
            bits.append("После обычных заказов одно свободное место заняла партия сухой смеси.")
        if r.get("food_accepted"):
            bits.append(f"В Нью-Токио принято партий рационов: {r['food_accepted']}.")
        if r.get("filters_waiting"):
            bits.append("Лунная партия ждёт доступной смены или подтверждения перевозчика.")
        if r.get("food_released") or r.get("filter_expired"):
            bits.append("Истекла одна из броней. Груз получателю не зачислен, резерв оплаты возвращён.")
        if r.get("filter_unfunded"):
            bits.append("Очередную партию модулей не заказали: поставка не обеспечена деньгами или складом.")
        if bits:
            rows.append({"id": r["id"], "day": r["day"], "source": SOURCE,
                         "kind": "delay" if not r["capacity"] or r.get("food_waiting") or r.get("filters_waiting") else "inventory",
                         "text": " ".join(bits)})
    return rows


def public_market(state, local_tariff=None):
    """Small location-appropriate snapshot, with no account IDs or private debtors."""
    m = state.citylife.get(KEY)
    last = m.get("report") if m else None
    if not last or state.current_location.get("planet") not in {"Земля", "Луна"}:
        return None
    view = {"window": last["day"] - m["epoch"], "limit": last["capacity"],
            "used": last["filter_points"] + last["food_points"] + last.get("nutrient_points",0)}
    if local_tariff is not None:
        o = state.orbit
        view["local"] = {"label": "Рационы", "stock": o["stock"], "shortage": o["short"],
                         "tariff_change": local_tariff - 100}
    elif state.current_location.get("planet") == "Луна":
        w = state.citylife.get("lunar_filters")
        if w and state.current_location.get("city") == w["city"]:
            view["local"] = {"label": "Фильтры", "stock": w["stock"]}
    return view
