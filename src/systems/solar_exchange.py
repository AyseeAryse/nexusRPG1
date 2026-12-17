"""Offscreen trade on three mapped routes, with bounded operational state.

One simulation unit is a batch or a service lot, not a tonne or a population.
Only funded and physically available cargo can leave. Forecasts govern orders,
never increment stock. Events do not need a hero or individual jobs.
"""
from copy import deepcopy

from . import freight_tender as tender, economic_scale as econ, ceres_treasury as treasury, mineral_market as minerals
from . import freight_watch as watch, freight_dividend as dividend, mars_ration_coop as mars_rations, solar_restart as restart, agroluna, agroluna_local, mars_reclaim, earth_spares, garden_docket
from . import ceres_food, ceres_nutrients, ceres_water_loop, ceres_ration_cofinance
from . import mars_material_recovery as materials, mars_preventive_service as preventive, production_stoppage as stoppage, supply_situation
from . import economic_ledger as ledger, polar_procurement as polar, ration_finance as ration, mars_water_recovery as water, lunar_recovery

KEY = "solar_exchange"
FILE = "SOLAR_EXCHANGE_2387.json"
DAY = 1440
SOURCE = "Межпланетная торговая сводка"
ESCROW = "Solar:shipment_escrow"
AGRO_OPERATIONS = water.SOURCE
BELT_OPERATIONS = ceres_ration_cofinance.SPONSOR
ROUTE_SERVICE = "Solar:inspection_and_maintenance_receipts"
MC_SLOT_RESERVE = "Solar:mc_earmarked_slot_receipts"
POINTS = {"mars":"MARS", "belt":"CERES", "earth":"EARTH", "moon":"LUNA"}
BUYER = {"earth": ration.KITCHEN, "moon": polar.MAINTENANCE}
REPORT_LIMIT = 16


def moment(day):
    return day * DAY + 480


def install(state, spec, routes, zones, day):
    if state.solar_exchange or not spec or not state.citylife.get("corridor_commerce"):
        return
    cfg = deepcopy(spec)
    m = {"cfg": cfg, "epoch": day, "next_cycle": day + cfg["activation_days"], "last_day": day,
         "orders": [], "reports": [], "totals": {}}
    route_table = {row["id"]: row for row in routes.get("routes", ())}
    ports = {}
    for key, zone_id in cfg["districts"].items():
        geo = next((geo for geo,z in zones.items() if z["key"] == zone_id), None)
        if not geo:
            raise ValueError("Missing trade district")
        ports[key] = dict(zip(("planet", "city", "district"), geo))
    m["ports"] = ports
    m["retail_districts"] = {}
    for key, zone_id in {"mars": "farm", "belt": "deck"}.items():
        geo = next((geo for geo, z in zones.items() if z["key"] == zone_id), None)
        if not geo or geo[1] != ports[key]["city"]:
            raise ValueError("Missing retail district")
        m["retail_districts"][key] = geo[2]
    if (cfg["cycle_days"] <= 0 or cfg["cycle_days"] % 5 or cfg["activation_days"] < 5
            or cfg["activation_days"] % 5 or set(cfg["operating_accounts"]) != {"mars", "belt"}):
        raise ValueError("Invalid trade calendar")
    prod = cfg["production"]
    for key, value in prod.items():
        if type(value) is not int or value < 0 or (not key.endswith("_opening") and not value):
            raise ValueError(f"Invalid physical calibration: {key}")
    if prod["belt_food_to_run"] > prod["belt_local_food"]:
        raise ValueError("Production cannot use meals never issued")
    if (cfg["route_capacity"].keys() != cfg["maintenance"].keys()
            or any(x["operator"] not in cfg["operating_accounts"] or not 0 < x["service_cost"]
                   or not 0 < x["wear_limit"] for x in cfg["maintenance"].values())):
        raise ValueError("A route needs a funded maintenance plan")
    m["wear"] = {route: 0 for route in cfg["route_capacity"]}
    if set(cfg["operating_accounts"].values()) != cfg["accounts"].keys():
        raise ValueError("Every operator needs a capital source")
    for lane in cfg["lanes"]:
        route = route_table[lane["route"]]
        endpoints = {route["start_point"], route["end_point"]}
        if {POINTS[lane["from"]], POINTS[lane["to"]]} != endpoints:
            raise ValueError("Trade lane does not match route endpoints")
        lane["days"] = route["base_travel_time_days"]
        if (lane["days"] <= 0 or lane["days"] % 5
                or min(lane[key] for key in ("limit", "unit_price", "freight", "safety", "cycle_demand")) <= 0
                or lane["limit"] > cfg["route_capacity"][lane["route"]] * lane.get("lots_per_slot",1)):
            raise ValueError("Invalid lane capacity or handling time")
    if len({l["id"] for l in cfg["lanes"]}) != len(cfg["lanes"]):
        raise ValueError("Duplicate trade lane")
    for route, start, end in cfg["closures"]:
        if route not in cfg["route_capacity"] or not 0 <= start < end:
            raise ValueError("Invalid route closure")
    tender.validate(cfg)
    j = ledger.book(state)
    for key, acc in cfg["accounts"].items():
        ledger.open_account(j, key, acc["opening"], acc["basis"])
    ledger.open_account(j, ESCROW, 0, "Суммы по отправленным межпланетным партиям до приёмки.")
    ledger.open_account(j, AGRO_OPERATIONS, 0, "Поступления за рециркуляцию воды, питание установки и работу смены.")
    ledger.open_account(j, BELT_OPERATIONS, 0, "Поступления за добычу, переработку и рабочие смены.")
    ledger.open_account(j, ROUTE_SERVICE, 0, "Оплата проверок маршрутов и обслуживания грузовой оснастки.")
    if cfg.get("freight_tender"):
        ledger.open_account(j, MC_SLOT_RESERVE, 0, "Надбавки за дефицит окон Марс–Церера после приёмки, только на обслуживание маршрута.")
    watch.install(s=state, m=m)
    dividend.install(state, m)
    mars_rations.install(state, m)
    restart.install(state, m)
    ceres_food.install(state, m)
    ceres_nutrients.install(state, m)
    ceres_water_loop.install(state, m)
    ceres_ration_cofinance.install(m)
    agroluna.install(state, m)
    agroluna_local.install(state, m)
    mars_reclaim.install(state, m)
    earth_spares.install(state, m)
    water.install(m)
    water.install_settlement(state, m)
    materials.install(state, m)
    preventive.install(state, m)
    lunar_recovery.install(state, m)
    m["opening"] = {k.removesuffix("_opening"): v for k, v in prod.items() if k.endswith("_opening")}
    m["stock"] = dict(m["opening"])
    m.update(mars_unfed=0, belt_unfed=0, lunar_service_slots=0,
             earth_waiting=0, active=False)
    state.solar_exchange = m


def amount(m, name, qty):
    m["totals"][name] = m["totals"].get(name, 0) + qty


def shipment_quote(m, s, lane, capacity, premium=0, *, limits=None):
    src, dst, cargo = lane["from"], lane["to"], lane["cargo"]
    acct = m["cfg"]["operating_accounts"]
    j = s.economic_ledger
    if lane["id"] in ("moon_to_belt_food","belt_to_moon_farm_kits"):
        terms = agroluna.terms(s, m, lane)
        if terms is None:
            return None
        source_store, available, buyer, seller, reserve = terms
    elif lane["id"] == earth_spares.LANE:
        terms = earth_spares.terms(m)
        if terms is None:
            return None
        source_store, available, buyer, seller, reserve = terms
    else:
        source_store = f"{src}_{cargo}"
        available = m["stock"][source_store]
        buyer = BUYER[dst] if dst in BUYER else acct[dst]
        seller = BUYER[src] if src in BUYER else acct[src]
        reserve = m["cfg"]["protected_local_cash"].get(dst, 0)
    if src == "mars" and cargo == "food":
        # Protect next settlement's household ration before selling abroad.
        available = max(0, available - m["cfg"]["production"]["mars_local_food"])
    if src == "mars" and cargo == "scrap":
        available = mars_reclaim.exportable(m, available)
    if buyer == seller or buyer not in j["accounts"] or seller not in j["accounts"]:
        return None
    on_hand = (m["stock"].get(f"{dst}_{cargo}", 0) if dst != "earth" else s.orbit["stock"])
    if dst == "earth":
        on_hand += m["earth_waiting"]
    underway = sum(r["qty"] for r in m["orders"] if r["destination"] == dst and r["cargo"] == cargo)
    target = lane["safety"] + lane["cycle_demand"] * ((lane["days"] + m["cfg"]["cycle_days"] - 1) // m["cfg"]["cycle_days"])
    shortage = max(0, target - on_hand - underway)
    budget = ledger.balance(j, buyer) - reserve
    unit_price = lane["unit_price"] + (minerals.mark_up(m) if src != "earth" and cargo in ("parts","farm_kits") else 0)
    match = (agroluna.cofinance(s, m, lane, unit_price + premium + lane["freight"], budget)
             if cargo == "farm_kits" and shortage > 0 and available > 0 and capacity > 0 else 0)
    budget += match
    recovery = 0
    if lane["id"] == earth_spares.LANE and min(shortage, available, capacity) > 0:
        invoice = unit_price + premium + lane["freight"]
        recovery = water.split(s, m, buyer, budget, invoice)
        if recovery:
            budget = max(0, budget) + recovery  # exactly one physical lot
    slot_lots = capacity * lane.get("lots_per_slot", 1)
    purchasable = max(0, (budget - lane["freight"]) // (unit_price + premium))
    qty = min(shortage, available, slot_lots, lane["limit"], purchasable)
    if limits is not None:
        limits.update(available=available, slot_lots=slot_lots, purchasable=purchasable,
                      shortage=shortage, underway=underway, possible=max(0, qty))
    if qty <= 0:
        return None
    return {"qty": qty, "shortage": shortage, "target": target, "unit_price": unit_price,
            "source_store": source_store, "buyer": buyer, "seller": seller, "nf31_match": match,
            **({"water_recovery": recovery} if recovery else {})}


def dispatch(m, s, lane, day, capacity, premium=0):
    q = shipment_quote(m, s, lane, capacity, premium)
    if not q:
        return None
    src, dst, cargo = lane["from"], lane["to"], lane["cargo"]
    acct = m["cfg"]["operating_accounts"]
    j = s.economic_ledger
    buyer, seller = q["buyer"], q["seller"]
    qty, unit_price, source_store = q["qty"], q["unit_price"], q["source_store"]
    event = f"solar:{lane['id']}:{day}"
    freight = lane["freight"] + premium * qty
    cost = qty * unit_price + freight
    recovery = q.get("water_recovery", 0)
    own = cost - q["nf31_match"] - recovery
    if own:
        ledger.transfer(j, event + ":reserve", buyer, ESCROW, own, moment(day),
                        "Средства зарезервированы под отгруженный товар", event)
    m["stock"][source_store] -= qty
    shipment = {"id":event, "seller":seller, "buyer":buyer, "route":lane["route"],
                "origin":src, "destination":dst, "cargo":cargo, "qty":qty,
                "sent":day, "due":day + lane["days"], "value":qty * unit_price, "unit_price":unit_price,
                "freight":freight, **({"premium":premium * qty} if premium else {}),
                # Service costs are earned by local cooperative handlers, not a permanent money sink.
                "handler":acct["belt"] if lane["route"] in ("ROUTE-MC", "ROUTE-LB") else acct["mars"]}
    if lane["id"] == earth_spares.LANE:
        shipment["earth_spares"] = True
    if q["nf31_match"]:
        agroluna.commit(s, m, shipment, ESCROW, q["nf31_match"], moment(day))
    if recovery:
        water.reserve(s, m, shipment, ESCROW, recovery, moment(day))
    factor = lane.get("lots_per_slot",1)
    if factor != 1:
        shipment["slots"] = (qty + factor - 1) // factor
    amount(m, "sent_belt_farm_kits" if cargo == "farm_kits" else f"sent_{source_store}", qty)
    m["orders"].append(shipment)
    return shipment


def accept(s, m, day):
    arrived, transit = [], []
    j = s.economic_ledger
    for row in m["orders"]:
        if row["due"] > day:
            transit.append(row)
            continue
        premium = row.get("premium", 0)
        for key, target_account, cash, purpose in (
            ("value", row["seller"], row["value"], "Товар принят"),
            ("freight", row["handler"], row["freight"] - premium, "Перевозка принята"),
            ("congestion", MC_SLOT_RESERVE, premium, "Надбавка перечислена в целевой резерв обслуживания"),
        ):
            if cash:
                ledger.transfer(j, row["id"] + ":" + key, ESCROW, target_account, cash,
                                moment(row["due"]), purpose, row["id"])
        dest = f"{row['destination']}_{row['cargo']}"
        if dest == "earth_food":
            m["earth_waiting"] += row["qty"]
        else:
            m["stock"][dest] += row["qty"]
        amount(m, f"received_{dest}", row["qty"])
        if row.get("earth_spares"):
            amount(m, "received_earth_spares", row["qty"])
            water.receive(m, row)
        if row.get("restart"):
            restart.accept(s, m, row, moment(row["due"]))
        else:
            watch.open_offer(s, m, row)
            dividend.register(s, m, row)
            accumulated = restart.collect(s, m, row, moment(row["due"]))
            if accumulated:
                row["restart_payment"] = accumulated
        arrived.append(row)
    m["orders"] = transit
    return arrived


def retire_mars_part(m):
    if preventive.KEY in m:
        service = m[preventive.KEY]
        service["retired"] += 1
        index = service["retired"]
    else:
        index = m["totals"]["used_mars_parts"]
    if index % 2 == 0:
        m["stock"]["mars_scrap"] += 1
        amount(m, "recovered_mars_scrap", 1)
    else:
        materials.scrap(m, amount)


def production(s, m, day, *, transitions=None):
    p, stock = m["cfg"]["production"], m["stock"]
    j = s.economic_ledger
    accounts = m["cfg"]["operating_accounts"]
    prior_ration_budget = mars_rations.affordable(s, m)
    ration_receipt = None
    # Water and seed cycling belong to the aggregate managed hydroponic
    # capacity. Parts are real inputs; capacity doesn't spawn replacement parts.
    crop = min(p["mars_crop_lots"], max(0, p["mars_storage_limit"] + p["mars_local_food"] - stock["mars_food"]))
    mars_silo_full = not crop
    reuse = preventive.available(m, day)
    if crop and not reuse:
        mars_reclaim.refurbish(s, m, day, moment(day), amount)
    mars_causes = []
    if not stock["mars_parts"] and not reuse:
        mars_causes.append("no_fitted_part")
    if ledger.balance(j, accounts["mars"]) < p["mars_crop_operating_cost"]:
        mars_causes.append("cycle_unfunded")
    if mars_causes:
        crop = 0
    if crop:
        ref = f"solar:harvest:{day}"
        bill = p["mars_crop_operating_cost"]
        purpose = "Оплачены работы и вода для фактического урожая"
        if mars_rations.KEY in m:
            bill -= mars_rations.wages(s, m, ref, accounts["mars"], moment(day))
            purpose = "Оплачены вода и энергия для фактического урожая"
        receipt = ledger.transfer(j, ref, accounts["mars"], AGRO_OPERATIONS, bill, moment(day), purpose, ref)
        water.settle(s, m, receipt, moment(day))
    if preventive.close(m, day, bool(crop and reuse)):
        retire_mars_part(m)
    if crop and not reuse:
        stock["mars_parts"] -= 1
        amount(m, "used_mars_parts", 1)
        if not preventive.book(s, m, day, moment(day)):
            retire_mars_part(m)
    stock["mars_food"] += crop
    amount(m, "made_mars_food", crop)
    previous=m["totals"].get("made_belt_local_food",0)
    if accepted:=ceres_food.harvest(s,m,day,moment(day),amount):
        ceres_water_loop.collect(m,previous,previous+accepted)
    for key in ("mars", "belt"):
        rations = p[f"{key}_local_food"]
        ate = min(rations, stock[f"{key}_food"] if key == "mars" else restart.unreserved_food(m))
        if key == "belt":
            viable_ore = stock["belt_ore"] + m.get(minerals.KEY, {}).get("ore",0)
            restart.proposal(s, m, p["mars_crop_operating_cost"] * 2, viable_ore,
                             dividend.protected_cash(m), day)
            ate += restart.meals(m, ate)
            ate += restart.release(m, day, rations - ate)
        stock[f"{key}_food"] -= ate
        m[f"{key}_unfed"] = rations - ate
        amount(m, f"eaten_{key}_food", ate)
        amount(m, f"unfed_{key}", rations - ate)
        if key == "belt":
            restart.reserve(m, m["belt_unfed"])
            ceres_food.collect(m, ate)
        if key == "mars":
            ration_receipt = mars_rations.consume(s, m, ate, prior_ration_budget, accounts["mars"], moment(day), day)
    # Enough actual meals for the booked shop crew. Workshop reclaims returned
    # tooling first, then uses its finite local mineral concession.
    parts = 0
    market = m.get(minerals.KEY)
    belt_causes = []
    materials_available = stock["belt_scrap"] + stock["belt_ore"] + (market["ore"] if market else 0)
    if not materials_available:
        belt_causes.append("no_feedstock")
    if p["belt_local_food"] - m["belt_unfed"] < p["belt_food_to_run"]:
        belt_causes.append("crew_unfed")
    if "crew_unfed" not in belt_causes:
        parts = min(p["belt_batch_max"], stock["belt_scrap"] + stock["belt_ore"] + (market["ore"] if market else 0),
                    max(0, 12 - stock["belt_parts"]))
        budget = ledger.balance(j, accounts["belt"])
        recycled = min(parts, stock["belt_scrap"], budget // p["belt_reclaim_work_cost"])
        raw_budget = (budget - recycled * p["belt_reclaim_work_cost"]) // p["belt_ore_work_cost"]
        new = min(parts - recycled, stock["belt_ore"], raw_budget)
        purchased = min(parts - recycled - new, market["ore"] if market else 0, raw_budget - new)
        if parts and not (new + recycled + purchased):
            belt_causes.append("cycle_unfunded")
        parts = new + recycled + purchased
        if parts:
            cost = recycled * p["belt_reclaim_work_cost"] + (new + purchased) * p["belt_ore_work_cost"]
            ref = f"solar:workshop:{day}"
            ledger.transfer(j, ref, accounts["belt"], BELT_OPERATIONS, cost, moment(day),
                            "Оплачена добыча или переработка под принятые партии", ref)
            ceres_ration_cofinance.earned(m, cost)
        stock["belt_scrap"] -= recycled
        stock["belt_ore"] -= new
        if purchased:
            market["ore"] -= purchased
            market["used"] += purchased
        amount(m, "used_scrap", recycled)
        amount(m, "used_ore", new)
        stock["belt_parts"] += parts
        amount(m, "made_belt_parts", parts)
    for node, causes, output, idle in (
        ("mars", mars_causes, crop, mars_silo_full),
        ("belt", belt_causes, parts, stock["belt_parts"] >= 12 and parts == 0),
    ):
        event = stoppage.observe(m, node, day, causes, output, idle=idle)
        if event and transitions is not None:
            transitions[node] = stoppage.relative(m, event)
    return crop, parts, ration_receipt


def open_day(s, day):
    m = s.solar_exchange
    if not m or day < m["epoch"] + m["cfg"]["activation_days"]:
        return
    if day <= m["last_day"]:
        return
    m["last_day"] = day
    m["active"] = True
    cfg = m["cfg"]
    watch.expire(s, m, moment(day))
    recent = accept(s, m, day)
    ceres_nutrients.receive(s, m, day, moment(day))
    ceres_water_loop.receive(m,day)
    ore_arrivals = minerals.receive(s, m, day, moment(day))
    treasury.collect(s, m, ore_arrivals or (), day, moment(day))
    report = None
    if day >= m["next_cycle"]:
        m["next_cycle"] += cfg["cycle_days"]
        reserve_used = m.get(restart.KEY, {}).get("used", 0)
        lunar_refit_ready = agroluna_local.certify(m, day)
        lunar_crop = agroluna.cycle(s, m, day, moment(day), amount)
        prior_rebuilds = m["totals"].get("refurbished_mars_parts", 0)
        certified = materials.certify(m, day, amount)
        maintenance_before = (m[preventive.KEY].copy() if preventive.KEY in m else {})
        transitions = {}
        crop, parts, ration_receipt = production(s, m, day, transitions=transitions)
        release = m.get(restart.KEY, {}).get(restart.RELIEF, {}).get("last")
        civic_rations = release["qty"] if release and release["day"] == day else 0
        remanufacture = m["totals"].get("refurbished_mars_parts", 0) - prior_rebuilds
        reserve_used = m.get(restart.KEY, {}).get("used", 0) - reserve_used
        treasury.cycle(s, m, day, moment(day))
        minerals.purchase(s, m, day, moment(day))
        elapsed = day - m["epoch"]
        cap = {route: tender.capacity(cfg, route, elapsed) for route in cfg["route_capacity"]}
        blocked = set()
        for route, start, end in cfg["closures"]:
            if start <= elapsed < end:
                cap[route] = 0
                blocked.add(route)
        serviced = []
        j = s.economic_ledger
        for route, service in cfg["maintenance"].items():
            if not cap[route] or m["wear"][route] < service["wear_limit"]:
                continue
            cap[route] = 0
            blocked.add(route)
            operator = cfg["operating_accounts"][service["operator"]]
            cost = service["service_cost"]
            earmarked = (min(cost, ledger.balance(j, MC_SLOT_RESERVE))
                         if route == tender.ROUTE and cfg.get("freight_tender") else 0)
            if ledger.balance(j, operator) + earmarked >= cost:
                event = f"solar:route-service:{route}:{day}"
                if earmarked:
                    ledger.transfer(j, event + ":earmarked", MC_SLOT_RESERVE, ROUTE_SERVICE, earmarked,
                                    moment(day), "Техническая проверка оплачена из транспортной надбавки", event)
                if cost > earmarked:
                    ledger.transfer(j, event, operator, ROUTE_SERVICE, cost - earmarked, moment(day),
                                    "Оплачена результативная техническая проверка", event)
                m["wear"][route] = 0
                serviced.append(route)
                amount(m, "route_service_count", 1)
        sent = []
        contest = None
        handled = False
        docket_event = None
        food_window = {} if m["belt_unfed"] else None
        for lane in cfg["lanes"]:
            route = lane["route"]
            if route == tender.ROUTE and cfg.get("freight_tender"):
                if handled:
                    continue
                handled = True
                if food_window is not None:
                    for competing in cfg["lanes"]:
                        if competing["route"] == route and supply_situation.inbound_food(competing):
                            shipment_quote(m, s, competing, cap[route], limits=food_window.setdefault(competing["from"], {}))
                offers, contest = tender.clear(m, s, day, cap[route], shipment_quote, dispatch)
            elif lane["id"] == earth_spares.LANE:
                single, docket_event = garden_docket.cycle(s, m, lane, day, cap[route],
                                                          route in blocked, shipment_quote, dispatch)
                offers = [single] if single else []
            else:
                if food_window is not None and supply_situation.inbound_food(lane):
                    shipment_quote(m, s, lane, cap[route], limits=food_window.setdefault(lane["from"], {}))
                single = dispatch(m, s, lane, day, cap[route])
                offers = [single] if single else []
            for order in offers:
                slots = order.get("slots",order["qty"])
                cap[route] -= slots
                m["wear"][route] += slots
                sent.append(order)
            if route == tender.ROUTE:
                relief = restart.dispatch(s, m, cap[tender.ROUTE], day, moment(day),
                                          minerals.mark_up(m), dividend.protected_cash(m))
                if relief:
                    amount(m, "sent_belt_parts", relief["qty"])
                    cap[tender.ROUTE] -= relief["qty"]
                    m["wear"][tender.ROUTE] += relief["qty"]
                    m["orders"].append(relief)
                    sent.append(relief)
        if nutrients := ceres_nutrients.dispatch(s,m,day,cap.get(ceres_nutrients.ROUTE,0)):
            sent.append(nutrients)
            cap[ceres_nutrients.ROUTE] -= 1
            m["wear"][ceres_nutrients.ROUTE] += 1
        report = {"day":day, "closed":sorted(blocked), "available_after_dispatch":cap,
                  "sent":[public_order(o) for o in sent], "arrived":[], "serviced":serviced,
                  "mars_unfed":m["mars_unfed"], "belt_unfed":m["belt_unfed"],
                  "crop":crop, "parts":parts}
        if transitions:
            report[stoppage.KEY] = transitions
        if maintenance_before:
            actions = [key for key in ("paid", "reused", "expired")
                       if maintenance_before[key] != m[preventive.KEY][key]]
            if actions:
                report[preventive.KEY] = actions
        if food_window is not None:
            report["ceres_food_window"] = supply_situation.capture(m, food_window, day, sent)
        # Ordinary shipments and local refurbishment go first.
        if materials.start(s, m, day, moment(day)):
            report["mars_materials_started"] = True
        if certified:
            report["mars_materials_certified"] = True
        if docket_event:
            report["garden_docket"] = docket_event
        if lunar_crop is not None:
            report["agroluna"] = lunar_crop
        if lunar_refit_ready:
            report["nf31_refit_certified"] = True
        if refit := agroluna_local.fund(s, m, day, moment(day)):
            report["nf31_refit_order"] = refit
        if remanufacture:
            report["mars_refurbish_paid"] = remanufacture * cfg[mars_reclaim.KEY]["cost"]
        if reserve_used:
            report["restart_meals"] = reserve_used
        if civic_rations:
            report["civic_restart_meals"] = civic_rations
        if ration_receipt is not None:
            report["mars_rations"] = ration_receipt
        dividends = dividend.distribute(s, m, moment(day))
        if dividends:
            report["freight_dividend"] = dividends
        ceres_water_loop.procure(s,m,day)
        if local_food := ceres_food.procure(s, m, day, moment(day), amount):
            report[ceres_food.KEY] = local_food
        if local := m.get(ceres_food.KEY, {}).get("last"):
            if local["day"] == day:
                report["ceres_food_accepted"] = local["accepted"]
        if contest:
            report["freight_tender"] = contest
    if recent:
        if report is None:
            report = {"day":day, "closed":[], "sent":[], "arrived":[]}
        report["arrived"] = [public_order(o) for o in recent]
    if report:
        m["reports"] = (m["reports"] + [report])[-REPORT_LIMIT:]


def public_order(row):
    result = {k: row[k] for k in ("route", "origin", "destination", "cargo", "qty", "due")}
    if row.get("earth_spares"):
        result["earth_spares"] = True
    if row.get("water_recovery"):
        result["water_recovery"] = row["water_recovery"]
    if "slots" in row:
        result["slots"] = row["slots"]
    if row.get("nf31_match"):
        result["nf31_match"] = row["nf31_match"]
    if row.get("premium"):
        result["freight_premium"] = row["premium"]
    if "restart_payment" in row:
        result["restart_payment"] = row["restart_payment"]
    if row.get("restart"):
        result["restart"] = True
    elif row["cargo"] == "parts" and "value" in row:
        result["unit_price"] = row.get("unit_price", row["value"] // row["qty"])
    return result


def ration_import(s):
    """Accept exactly once into the existing Tokyo stock, not a second shop."""
    m = s.solar_exchange
    if not m or not m["earth_waiting"]:
        return 0
    qty = m["earth_waiting"]
    m["earth_waiting"] = 0
    amount(m, "unloaded_earth_food", qty)
    return qty


def repair_capacity(s, planned):
    m = s.solar_exchange
    if not m or not m["active"]:
        return planned
    return min(planned, m["lunar_service_slots"]
               + m["stock"]["moon_parts"] * m["cfg"]["production"]["lunar_repairs_per_part"])


def repairs(s, completed):
    m = s.solar_exchange
    if not m or not m["active"] or not completed:
        return
    p = m["cfg"]["production"]["lunar_repairs_per_part"]
    slots = m["lunar_service_slots"]
    opened = (max(0, completed - slots) + p - 1) // p
    if opened > m["stock"]["moon_parts"]:
        raise ValueError("Unfunded physical maintenance")
    m["lunar_service_slots"] += opened * p - completed
    amount(m, "tracked_repairs", completed)
    m["stock"]["moon_parts"] -= opened
    amount(m, "used_moon_parts", opened)
    before = m["totals"]["used_moon_parts"] - opened
    recovered = (before + opened) // 2 - before // 2
    m["stock"]["moon_scrap"] += recovered
    amount(m, "recovered_moon_scrap", recovered)


def local_market(s):
    m = s.solar_exchange
    if not m or not m["active"]:
        return None, None
    loc = s.current_location
    key = next((key for key, port in m["ports"].items()
                if (loc.get("planet"), loc.get("city")) == (port["planet"], port["city"])), None)
    return (m, key) if key else (None, None)


def label(m, key):
    return m["ports"][key]["city"]


def goods(cargo):
    return {"food":"пайки (партии)", "parts":"ремкомплекты (партии)", "scrap":"возвратный лом (партии)", "farm_kits":"оснастка теплиц (комплекты)", "nutrients":"сухая питательная смесь"}[cargo]


def feed(s):
    m, key = local_market(s)
    if not m:
        return []
    rows = []
    for report in m["reports"]:
        lines = []
        for route in report["closed"]:
            if any(l["route"] == route and key in (l["from"], l["to"]) for l in m["cfg"]["lanes"]):
                labels = {"ROUTE-MC":"Марс ↔ Церера", "ROUTE-LB":"Луна ↔ Церера", "ROUTE-EM":"Земля ↔ Марс"}
                line = f"В новом окне нет отправлений: {labels.get(route, route)}. Рейсы, уже вышедшие, не отменены."
                if route in report.get("serviced", ()):
                    line += " Техническую проверку окон завершили."
                lines.append(line)
        contest = report.get("freight_tender")
        if key in ("mars", "belt") and contest:
            lines.append(f"Конкурс за окно Марс ↔ Церера: заявлено {contest['requested']} партий, "
                         f"погружено {contest['loaded']}, не прошли отбор {contest['deferred']}. "
                         f"В резерве до приёмки: {contest['premium']} ₡ надбавки на содержание маршрута.")
        if key == "moon" and report.get("nf31_refit_certified"):
            lines.append("NF31: местная оснастка прошла проверку. Это не поставка Цереры.")
        if key == "moon" and (refit := report.get("nf31_refit_order")):
            lines.append(f"NF31 оплатил местную перенастройку из лунного лома: {refit['paid']} ₡. "
                         f"Испытание не раньше дня {refit['due']}; нового урожая пока нет.")
        if key == "moon" and (farm := report.get("agroluna")) is not None:
            lines.append(f"AgroLuna: собрано {farm['grown']} партий, выдано местным {farm['local']}, в местном резерве {farm['reserve']}.")
            if farm.get("stock_hold"):
                lines.append("NF31 выдаёт пайки из имеющегося запаса. Новый цикл не оплачен и оснастка не расходуется.")
        if key == "mars" and (docket := report.get("garden_docket")):
            lines.append("Закупочная комиссия Белого Сада: " + garden_docket.MESSAGES[docket["reason"]])
            if docket.get("decision"):
                lines.append(garden_docket.DECISIONS[docket["decision"]])
        if key == "mars" and (rem := report.get("mars_refurbish_paid")):
            lines.append(f"Белый Сад: из одного местного возвратного узла восстановлена оснастка теплиц; оплачено {rem} ₡.")
        if key == "mars" and report.get("mars_materials_certified"):
            lines.append("Белый Сад: испытания пройдены, один тепличный узел из списанных корпусов принят.")
        if key == "mars" and (service_actions := report.get(preventive.KEY)):
            labels = {
                "paid": "Белый Сад оплатил проверку и калибровку установленного узла на следующий цикл.",
                "reused": "Один новый урожай собран на уже установленном узле; после работы он списан.",
                "expired": "Срок допуска истёк без урожая; узел списан, повторной оплаты нет.",
            }
            lines.extend(labels[x] for x in service_actions)
        if key == "mars" and report.get("mars_materials_started"):
            lines.append("Белый Сад: начата оплаченная переработка списанных корпусов; готового узла ещё нет.")
        if key == "belt" and (phase := report.get(ceres_food.KEY)):
            lines.append(ceres_food.LABELS[phase])
        if key == "belt" and (accepted := report.get("ceres_food_accepted")):
            lines.append(f"Церера: принято и оплачено местных партий питания: {accepted}.")
        if key == "belt" and report.get("restart_meals"):
            lines.append(f"Из резерва пусковой смены выдано партий пайков: {report['restart_meals']}.")
        if key == "belt" and report.get("civic_restart_meals"):
            lines.append(restart.release_line(report["civic_restart_meals"]))
        port_share = report.get("freight_dividend", {}).get(key, {})
        if port_share.get("paid"):
            lines.append(f"В фонд дополнительных смен порта поступило {port_share['paid']} ₡ с принятого фрахта.")
        if port_share.get("withheld"):
            lines.append("Часть отчисления осталась у оператора на ремонт и оборотные расходы. Долг не начислен.")
        for status in ("arrived","sent"):
            for shipment in report[status]:
                if key not in (shipment["origin"], shipment["destination"]):
                    continue
                city = label(m, shipment["destination"] if status == "sent" else shipment["origin"])
                progress = f"Отправлено: {city}" if status == "sent" else f"Принято из узла «{city}»"
                lines.append(f"{progress} · {goods(shipment['cargo'])}: {shipment['qty']}."
                             + (" Договор перезапуска теплиц с оборотным авансом." if shipment.get("restart") else ""))
                if shipment.get("earth_spares"):
                    lines.append("Это технически совместимые узлы из конечного земного резерва, не поставка Цереры.")
                if utility := shipment.get("water_recovery"):
                    lines.append(f"Водная служба Белого Сада: {utility} ₡ "
                                 + ("в резерве под один отправленный узел, без оплаты до приёмки." if status == "sent"
                                    else "использовано в расчёте после приёмки узла."))
                if match := shipment.get("nf31_match"):
                    if status == "sent":
                        lines.append(f"Из оборотной кассы Цереры зарезервировано {match} ₡ "
                                     "на физический комплект для продовольственного резерва NF31. "
                                     "До приёмки денег и оснастки у получателей нет.")
                    else:
                        lines.append(f"Контракт NF31 закрыт по приёмке; {match} ₡ из расчёта были "
                                     "собственным софинансированием оператора, а не новым доходом.")
                if (payment := shipment.get("restart_payment")) is not None:
                    lines.append(f"В счёт аванса перечислено {payment['paid']} ₡, остаток долга {payment['remaining']} ₡."
                                 + (f" Из расчёта отложено {payment['deferred']} ₡: деньги нужны на следующий урожай."
                                    if payment["deferred"] else ""))
                    if result := payment.get("petition"):
                        lines.append({
                            "approved":"Совет Белого Сада оставил оборотный запас на два урожая при этом расчёте.",
                            "declined":"Совет Белого Сада не повысил запас: комплектов на складе достаточно.",
                            "expired":"Срок рассмотрения петиции истёк до расчёта.",
                        }[result])
        if transition := report.get(stoppage.KEY, {}).get(key):
            lines.append(stoppage.line(key, transition))
        if key in ("mars","belt") and f"{key}_unfed" in report:
            missing = report[f"{key}_unfed"]
            if missing:
                lines.append(f"В расчётном периоде не хватило партий пайков: {missing}.")
                if key == "belt" and "ceres_food_window" in report:
                    lines.extend(supply_situation.lines(report["ceres_food_window"]))
            if key == "mars":
                lines.append(f"Теплицы выпустили партий: {report['crop']}.")
                if (meal := report.get("mars_rations")) is not None:
                    lines.append(f"Домохозяйства внесли {meal['paid']} ₡ за {meal['contributed']} партий; "
                                 f"без доплаты выдано партий: {meal['waived']}.")
            else:
                lines.append(f"Мастерские выпустили партий: {report['parts']}.")
        if lines:
            day = report["day"] - m["epoch"]
            rows.append({"id":f"solar:{day}", "day":day, "kind":"logistics", "source":SOURCE,
                         "text":" ".join(lines)})
    if key == "belt" and minerals.KEY in m:
        for index, entry in enumerate(m[minerals.KEY]["notices"]):
            day = entry["day"] - m["epoch"]
            rows.append({"id":f"mineral:{day}:{index}", "day":day, "kind":"industry",
                         "source":"Церера · промышленный бюллетень", "text":entry["text"]})
    return sorted(rows, key=lambda row:row["day"])


def view(s):
    m, key = local_market(s)
    if not m:
        return None
    pending = [public_order(r) for r in m["orders"] if key in (r["origin"], r["destination"])]
    pending.sort(key=lambda r:r["due"])
    data = {
        "node":label(m, key), "day":m["last_day"] - m["epoch"],
        "in_transit":[{"from":label(m,r["origin"]), "to":label(m,r["destination"]),
                       "goods":goods(r["cargo"]), "qty":r["qty"], "eta":r["due"] - m["epoch"],
                       **({"price":r["unit_price"]} if r.get("unit_price") else {})}
                      for r in pending[:8]],
    }
    if (inputs := m.get(ceres_nutrients.KEY)) and inputs["last"] and key in ("earth","moon","belt"):
        data[ceres_nutrients.KEY] = {**inputs["last"],"accepted":inputs["accepted"],
                                     "line":ceres_nutrients.TEXT[inputs["last"]["stage"]]}
    if key=="belt" and (loop:=ceres_water_loop.public(m)) is not None:
        data[ceres_water_loop.KEY]=loop
    if key == "belt" and (cofinance := ceres_ration_cofinance.public(m)) is not None:
        data[ceres_ration_cofinance.KEY] = cofinance
    if key in ("mars","belt"):
        data["food_stock"] = m["stock"][f"{key}_food"]
        data["shortage"] = m[f"{key}_unfed"]
        data["parts_stock"] = m["stock"][f"{key}_parts"]
        if episode := stoppage.public(m, key):
            data[stoppage.KEY] = episode
            data["production_status_line"] = stoppage.line(key, episode)
        data["ration_price"] = price(m, key) if retail_food(m,key) else None
        if m["cfg"].get("retail"):
            data["retail_packs"] = retail_food(m,key)
            data["packs_per_lot"] = econ.size(m["cfg"]["retail"])
        data["retail_district"] = m["retail_districts"][key]
        if key == "belt" and (trial := ceres_food.public(m)) is not None:
            data[ceres_food.KEY] = trial
        if key == "belt" and (release := restart.public_release(m)):
            data[restart.RELIEF] = release
        if key == "belt" and data["shortage"]:
            # Arrival-only reports don't replace the previous dispatch window.
            window = next((r for r in reversed(m["reports"]) if "belt_unfed" in r), {})
            if "ceres_food_window" in window:
                data["food_window"] = window["ceres_food_window"]
                data["food_window_lines"] = supply_situation.lines(data["food_window"])
    if earth_spares.KEY in m["cfg"]:
        if key == "mars":
            data["received_earth_spares"] = m["totals"].get("received_earth_spares", 0)
            if book := m.get(water.KEY):
                data["water_recovery"] = {"shipped": book["orders"], "arrived": book["arrived"],
                                          "limit": m["cfg"][water.KEY]["max_orders"]}
            if docket := garden_docket.public(m):
                data["garden_docket"] = docket
        elif key == "earth":
            data["earth_spares_stock"] = m["stock"]["earth_parts"]
    if key == "mars" and (reclaim := m["cfg"].get(mars_reclaim.KEY)):
        done = m["totals"].get("refurbished_mars_parts", 0)
        data["local_reclaim"] = {"restored": done, "cost_per_repair": reclaim["cost"],
                                 "paid": done * reclaim["cost"], "cores": m["stock"]["mars_scrap"]}
    if key == "mars" and (contract := materials.public(m)) is not None:
        data["material_recovery"] = contract
    if key == "mars" and (service := preventive.public(m)) is not None:
        data[preventive.KEY] = service
    if key == "moon" and (refit := agroluna_local.public(m)) is not None:
        data[agroluna_local.KEY] = refit
    sector = minerals.overview(m)
    if sector and key == "belt":
        data["minerals"] = sector
        data["treasury"] = treasury.public(s, m)
        data["parts_price"] = parts_price(m) if data["parts_stock"] else None
    if sector and key in ("mars", "moon"):
        lane = next(l for l in m["cfg"]["lanes"] if l["from"] == "belt" and l["to"] == key and l["cargo"] == "parts")
        data["parts_quote"] = lane["unit_price"] + sector["parts_markup"]
    ch = s.character
    if ch.get("specialization") == "SPEC_PILOT":
        data["role_note"] = "Диспетчерский обзор: расписание показывает реальные рейсы. Место экипажа уточняют у оператора."
    elif ch.get("origin") == "ORIGIN_EARTH_CORP_HEIR":
        data["role_note"] = "Контрактный обзор: видны поставки и объёмы. Чужими резервами распоряжается только держатель мандата."
    else:
        data["role_note"] = "Общественная сводка: объёмы и даты доставки, без частных счетов."
    return data


def prompt(s):
    v = view(s)
    if not v:
        return []
    rows = feed(s)
    data = [f"{SOURCE} · {v['node']}. {v['role_note']}"]
    if rows:
        data.append(rows[-1]["text"])
    if refit := v.get(agroluna_local.KEY):
        data.append(f"NF31: оплаченных местных восстановлений {refit['paid_refits']}, "
                    f"установленных узлов {refit['fitted']}; израсходовано партий лома {refit['scrap_lots']}.")
    if "food_stock" in v:
        data.append(f"Запас партий пайков {v['food_stock']}; недостающие партии за период {v['shortage']}.")
    if text := v.get("production_status_line"):
        if not rows or text not in rows[-1]["text"]:
            data.append(text)
    data.extend(line for line in v.get("food_window_lines", ()) if not rows or line not in rows[-1]["text"])
    if (release := v.get(restart.RELIEF)) and release["last_lots"]:
        line = f"День {release['last_day']}: " + restart.release_line(release["last_lots"])
        if not rows or restart.release_line(release["last_lots"]) not in rows[-1]["text"]:
            data.append(line)
    if "retail_packs" in v:
        data.append(f"В рознице доступно индивидуальных трёхдневных пайков: {v['retail_packs']}; цена одного: {v['ration_price']}.")
    if (docket := v.get("garden_docket")) is not None:
        data.append("Закупки Белого Сада: " + docket["reason"])
        if docket["review"]:
            data.append(docket["review"] + " Груз и деньги меняет только движок.")
    if "received_earth_spares" in v:
        data.append(f"Белый Сад принял {v['received_earth_spares']} совместимых узлов из конечного земного резерва.")
    if aid := v.get("water_recovery"):
        data.append(f"Софинансирование водной службы: отправлено {aid['shipped']} из {aid['limit']}, "
                    f"принято {aid['arrived']}. Отправка не равна приёмке.")
    if "earth_spares_stock" in v:
        data.append(f"В земном резерве {v['earth_spares_stock']} совместимых тепличных узлов.")
    if (reclaim := v.get("local_reclaim")) is not None:
        data.append(f"Белый Сад: восстановлено оснасток из местных узлов {reclaim['restored']}; "
                    f"всего оплачено {reclaim['paid']} ₡; пригодных к переработке узлов на складе {reclaim['cores']}.")
    if (contract := v.get("material_recovery")) is not None:
        data.append(f"Белый Сад: списанных корпусов {contract['discarded_cores']}; "
                    f"узлов после сертификации {contract['certified']}.")
        if contract["inspection_day"] is not None:
            data.append(f"Испытание партии в день {contract['inspection_day']}, узел пока не принят.")
    if (service := v.get(preventive.KEY)):
        data.append(f"Белый Сад: урожаи на повторно калиброванном узле — {service['reused']}. "
                    "Калибровка не создаёт оснастку и не обещает урожай.")
        if service["hold_spares"]:
            data.append("Совет разрешил оплачивать калибровку, чтобы не вскрывать единственный запасной узел.")
        if service["next_cycle"] is not None:
            data.append(f"Установленный узел допущен только к циклу дня {service['next_cycle']}.")
    if "minerals" in v:
        x = v["minerals"]
        data.append(f"Руда Цереры: на складе {x['ore_in_stock']}, в пути {x['inbound_ore']}; лом на складе {x['scrap_in_stock']}.")
        if x["primary_exhausted"]:
            data.append("Основная выработка исчерпана и не восстановится.")
    if v.get("treasury"):
        pub = v["treasury"]
        data.append(f"Казна промышленного узла {pub['balance']} ₡, резерв {pub['reserve']} ₡; разведка оплачена на {pub['survey_spend']} ₡.")
        if (civic := pub.get("civic_works")) is not None:
            data.append(f"За последний расчётный период фонд получил {civic['royalties']} ₡ роялти; "
                        f"в региональную смету переведено {civic['paid']} ₡. "
                        "Это ещё не оплата смен.")
        if cofund := pub.get("cofund"):
            data.append(f"Разведка «{cofund['name']}»: утверждено {cofund['public_share']} ₡ из свободной сметы, "
                        f"не хватает {cofund['gap']} ₡. Взнос из личных средств не даёт права на участок.")
    if "parts_quote" in v:
        data.append(f"Текущая расчётная цена промпартии с Цереры {v['parts_quote']} ₡, это не гарантированный рейс.")
    data.append("Не придумывай отгрузки, деньги и полномочия. Дата прибытия в расписании не является приёмкой.")
    return data


def check(s):
    m = s.solar_exchange
    if not m:
        return {}
    st, opening, t = m["stock"], m["opening"], m["totals"]
    g = t.get
    order_total = sum(r["value"] + r["freight"] for r in m["orders"])
    balances = {
        "mars_food": opening["mars_food"] + g("made_mars_food",0) - g("eaten_mars_food",0) - g("sent_mars_food",0) - g("sold_mars_food",0),
        "belt_food": opening["belt_food"] + g("made_belt_local_food",0) + g("received_belt_food",0) - g("eaten_belt_food",0) - g("sold_belt_food",0),
        "belt_parts": opening["belt_parts"] + g("made_belt_parts",0) - g("sent_belt_parts",0) - g("sent_belt_farm_kits",0) - g("st07_fitted_parts",0) - g("sold_belt_parts",0),
        "mars_parts": opening["mars_parts"] + g("received_mars_parts",0) + g("refurbished_mars_parts",0) + g("remade_mars_parts",0) - g("used_mars_parts",0),
        "moon_parts": opening["moon_parts"] + g("received_moon_parts",0) - g("used_moon_parts",0),
        "belt_ore": opening["belt_ore"] - g("used_ore",0),
        "belt_scrap": opening["belt_scrap"] + g("received_belt_scrap",0) - g("used_scrap",0),
        "mars_scrap": opening["mars_scrap"] + g("recovered_mars_scrap",0) - g("refurbished_mars_parts",0) - g("sent_mars_scrap",0),
        "moon_scrap": opening["moon_scrap"] + g("recovered_moon_scrap",0) - g("sent_moon_scrap",0) - lunar_recovery.lots(m) - agroluna_local.scrap_used(m),
    }
    for cargo, origins, destinations in (
        ("food", ("mars", "moon"), ("belt", "earth")),
        ("farm_kits", ("belt",), ("moon",)),
        ("parts", ("belt", "earth"), ("mars", "moon")),
        ("scrap", ("mars", "moon"), ("belt",)),
    ):
        needed = sum(g(f"sent_{key}_{cargo}",0) for key in origins) - sum(
            g(f"received_{key}_{cargo}",0) for key in destinations)
        balances[f"ongoing_{cargo}"] = needed
    return {
        **minerals.check(s, m),
        **treasury.check(s, m),
        "solar_ration_packs": all(
            econ.shelf_balanced(g(f"sold_{key}_food",0), g(f"sold_{key}_packs",0),
                                m.get("loose_packs",{}).get(key,0), econ.size(m["cfg"]["retail"]))
            for key in ("mars","belt")) if m["cfg"].get("retail") else True,
        "solar_stock": all(st[k] == n and n >= 0 for k, n in balances.items() if not k.startswith("ongoing_")),
        "solar_in_transit": all(n == sum(r["qty"] for r in m["orders"] if r["cargo"] == k.removeprefix("ongoing_"))
                                for k,n in balances.items() if k.startswith("ongoing_")),
        "solar_escrow": order_total == ledger.balance(s.economic_ledger, ESCROW),
        "solar_earth_receipts": m["earth_waiting"] == g("received_earth_food",0) - g("unloaded_earth_food",0),
        "solar_route_limits": all(
            0 <= room and room + sum(r.get("slots",r["qty"]) for r in report["sent"] if r["route"] == route)
            == (0 if route in report["closed"] else tender.capacity(m["cfg"], route, report["day"] - m["epoch"]))
            for report in m["reports"] for route,room in report.get("available_after_dispatch", {}).items()),
        "solar_freight_tender": all(
            contest["requested"] == contest["loaded"] + contest["deferred"]
            and contest["deferred"] > 0
            and contest["loaded"] == sum(row["qty"] for row in report["sent"] if row["route"] == contest["route"] and not row.get("restart"))
            and contest["premium"] == sum(row.get("freight_premium", 0) for row in report["sent"]
                                          if row["route"] == contest["route"] and not row.get("restart"))
            for report in m["reports"] if (contest := report.get("freight_tender"))
        ),
        **watch.check(s, m),
        **dividend.check(s, m),
        **mars_rations.check(s, m),
        **preventive.check(s, m),
        **restart.check(s, m),
        **ceres_food.check(s, m),
        **ceres_nutrients.check(s, m),
        **ceres_water_loop.check(s, m),
        **ceres_ration_cofinance.check(s, m),
        **agroluna.check(s, m),
        **agroluna_local.check(s, m),
        **mars_reclaim.check(s, m),
        **earth_spares.check(s, m),
        **water.check(s, m, ESCROW),
        **materials.check(s, m),
        **lunar_recovery.check(s, m),
        "solar_service_slots": m["lunar_service_slots"] == (
            g("used_moon_parts",0) * m["cfg"]["production"]["lunar_repairs_per_part"]
            + lunar_recovery.lots(m) * m["cfg"].get(lunar_recovery.KEY, {}).get("slots", 0)
            - g("tracked_repairs",0)),
    }


RETAIL_ITEM = "SOLAR_COOP_RATION"
PART_ITEM = "SOLAR_WORKSHOP_LOT"
MANAGED_ITEMS = (RETAIL_ITEM, PART_ITEM)


def parts_price(m):
    return m["cfg"].get("retail",{}).get("part_retail",110) + minerals.mark_up(m)


def price(m, key):
    # Retail quote from current stock and recent unmet demand, not a random
    # ticker; none of these figures apply to unrelated items or the whole city.
    p = m["cfg"]["production"]
    typical = p[f"{key}_local_food"]
    stock = m["stock"][f"{key}_food"]
    retail = m["cfg"].get("retail",{})
    pressure = max(0, (typical - stock + 2) // 3) + (m[f"{key}_unfed"] + 2) // 3
    scale = retail.get("ration_pressure_step",1)
    return retail.get("pack_price",8) + min(10,pressure) * scale if retail else 8 + pressure


def retail_food(m, key):
    stock = restart.unreserved_food(m) if key == "belt" else m["stock"][f"{key}_food"]
    return econ.retail_count(stock,m.get("loose_packs",{}).get(key,0),
                             econ.size(m["cfg"].get("retail",{})))


def on_market(s, m, key):
    return key in ("mars", "belt") and s.current_location.get("district") == m["retail_districts"][key]


def offers(s, items):
    m, key = local_market(s)
    if not m or key not in ("mars", "belt"):
        return items
    # Do not bypass a shortage by showing the legacy untracked copy here.
    items = [i for i in items if i["id"] != "C_RATION_3D"]
    retail = m["cfg"].get("retail",{})
    if on_market(s, m, key) and retail_food(m,key):
        items.append({"id": RETAIL_ITEM, "category": "consumables", "name": "Кооперативный рацион",
                      "price": price(m, key), "base_price": retail.get("pack_price",8), "rarity":"common",
                      "stats":"Один индивидуальный паёк на трое суток" if retail else "Пайковая партия с местного склада",
                      "stock":retail_food(m,key)})
    if on_market(s, m, key) and key == "belt" and minerals.overview(m) and m["stock"]["belt_parts"]:
        items.append({"id":PART_ITEM, "category":"materials", "name":"Партия ремкомплектов Цереры",
                      "price":parts_price(m), "base_price":retail.get("part_retail",110), "rarity":"common",
                      "stats":"Партия из того же склада, что снабжает Луну и Марс", "stock":m["stock"]["belt_parts"]})
    return items


def sale(s, item, minute):
    if item["id"] not in MANAGED_ITEMS:
        return False
    m, key = local_market(s)
    is_part = item["id"] == PART_ITEM
    if not m or not on_market(s, m, key) or (is_part and (key != "belt" or not minerals.overview(m))):
        raise ValueError("Invalid managed trade location")
    cargo = "parts" if is_part else "food"
    stock = f"{key}_{cargo}"
    quoted = parts_price(m) if is_part else price(m, key)
    retail = m["cfg"].get("retail",{})
    if (m["stock"][stock] if is_part else retail_food(m,key)) < 1 or item["price"] != quoted:
        raise ValueError("Invalid managed trade quote")
    counter = f"sold_{stock}"
    split = bool(retail) and not is_part
    series = f"{key}:parts" if is_part else f"{key}:pack" if split else key
    tick = f"sold_{key}_packs" if split else counter
    event = f"solar:retail:{series}:{m['totals'].get(tick, 0) + 1}"
    ledger.transfer(s.economic_ledger, event, "hero:wallet", m["cfg"]["operating_accounts"][key], quoted,
                    minute, "Розничная выдача на местном рынке", event, wallet=s.character)
    if split:
        shelf = m.setdefault("loose_packs",{})
        m["stock"][stock], shelf[key], opened = econ.open_and_sell(m["stock"][stock], shelf.get(key,0), econ.size(retail))
        amount(m,counter,int(opened))
        amount(m,tick,1)
    else:
        m["stock"][stock] -= 1
        amount(m, counter, 1)
    return True
