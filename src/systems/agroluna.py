"""NF31 pilot terraces: paid production, local ration floor, physical kit wear."""

from . import agroluna_local as refit, economic_ledger as ledger, freight_dividend

KEY = "agroluna"
CADENCE_FLAG = "NEXUS_AGROLUNA_STOCK_CADENCE_PILOT"
FARM = "NF31:pilot_terraces"
EXPENSES = "NF31:power_water_and_grower_receipts"


def shape(cfg, spec):
    if not spec:
        return
    cfg[KEY] = spec
    cfg["production"].update(moon_food_opening=0, moon_farm_kits_opening=spec["opening_kits"])
    lanes = [
        {"id":"moon_to_belt_food", "route":"ROUTE-LB", "from":"moon", "to":"belt",
         "cargo":"food","lots_per_slot":spec["food_per_pallet"],"limit":spec["food_per_pallet"]*3,
         "safety":6,"cycle_demand":18, "unit_price":spec["export_price"],"freight":spec["freight"]},
        {"id":"belt_to_moon_farm_kits","route":"ROUTE-LB","from":"belt","to":"moon",
         "cargo":"farm_kits","limit":1,"safety":1,"cycle_demand":1,
         "unit_price":spec["kit_price"],"freight":spec["freight"]},
    ]
    # Keep safety-critical standard parts first, but food is more urgent than
    # return scrap. No new windows: these orders share the three existing ones.
    offset = next(i for i,lane in enumerate(cfg["lanes"]) if lane["id"] == "moon_to_belt_reclaim")
    cfg["lanes"][offset:offset] = lanes


def install(s, m):
    cfg = m["cfg"].get(KEY)
    if not cfg:
        return
    fields = ("opening_kits", "opening_cash", "crop", "home_rations", "stock_max",
              "cost", "kit_life", "food_per_pallet", "export_price", "freight", "kit_price", "trigger_ore")
    if (any(type(cfg[k]) is not int or cfg[k] <= 0 for k in fields)
            or cfg["home_rations"] * 2 >= cfg["crop"]
            or cfg["stock_max"] < cfg["crop"] or not cfg["basis"]):
        raise ValueError("Invalid NF31 field programme")
    j = ledger.book(s)
    ledger.open_account(j, FARM, cfg["opening_cash"], cfg["basis"])
    ledger.open_account(j, EXPENSES, 0, "Поступления поставщиков воды и энергии и смен тепличного кооператива.")
    compact = cfg.get("reserve_contract")
    if compact and (type(compact["limit"]) is not int or compact["limit"] <= 0
                    or type(compact["share_pct"]) is not int or not 0 < compact["share_pct"] < 100
                    or not compact["basis"]):
        raise ValueError("Invalid NF31 reserve contract")
    m[KEY] = {"opened":None, "charges":0}
    if compact:
        m[KEY]["committed"] = 0


def cycle(s, m, day, minute, increment):
    if KEY not in m:
        return None
    state, cfg, st = m[KEY], m["cfg"][KEY], m["stock"]
    if state["opened"] is None:
        if st["belt_ore"] > cfg["trigger_ore"] or not m["belt_unfed"]:
            return None
        state["opened"] = day
    made = min(cfg["crop"], max(0, cfg["stock_max"] + cfg["home_rations"] - st["moon_food"]))
    j = s.economic_ledger
    # When viable stock already covers the current and next home issue and one
    # food pallet, a replenishment cycle would prepay storage instead of food
    # demand. Nothing is sold in advance and no wear/cash is charged for waiting.
    paused_for_stock = bool(cfg.get("stock_cadence") and
                            st["moon_food"] >= 2 * cfg["home_rations"] + cfg["food_per_pallet"])
    if paused_for_stock:
        made = 0
    # No claim on L-01 repair kits: these modules live in a separate farm store.
    if not (state["charges"] or st["moon_farm_kits"] or refit.ready(m)) or ledger.balance(j, FARM) < cfg["cost"]:
        made = 0
    if made:
        if not state["charges"]:
            if st["moon_farm_kits"]:
                st["moon_farm_kits"] -= 1
                increment(m,"used_moon_farm_kits",1)
                state["charges"] = cfg["kit_life"]
            else:
                state["charges"] = refit.use(m)
        state["charges"] -= 1
        ref = f"solar:nf31-harvest:{day}"
        ledger.transfer(j, ref, FARM, EXPENSES, cfg["cost"], minute,
                        "Оплачены работа, вода и энергия фактического лунного урожая", ref)
        st["moon_food"] += made
        increment(m,"made_moon_food",made)
        increment(m,"moon_harvests",1)
    local = min(st["moon_food"], cfg["home_rations"])
    st["moon_food"] -= local
    increment(m,"eaten_moon_food",local)
    return {"grown":made,"local":local,"unfed":cfg["home_rations"]-local,"reserve":min(cfg["home_rations"],st["moon_food"]),
            **({"stock_hold": True} if paused_for_stock else {})}


def terms(s, m, lane):
    src, dst, cargo = lane["from"], lane["to"], lane["cargo"]
    cfg = m["cfg"].get(KEY)
    state = m.get(KEY)
    if not state or state["opened"] is None:
        return None
    belt = m["cfg"]["operating_accounts"]["belt"]
    if (src,dst,cargo) == ("moon","belt","food"):
        # Reserve a full next local withdrawal before any pallet can leave.
        available = max(0,m["stock"]["moon_food"] - cfg["home_rations"])
        return ("moon_food",available,belt,FARM,0)
    if cargo == "farm_kits":
        # A new kit needs five cycles to arrive. Do not stockpile finance in
        # spares: wait until forecast cover is short and allow one in transit.
        cover = state["charges"] + m["stock"]["moon_farm_kits"] * cfg["kit_life"]
        cover += refit.ready(m) * m["cfg"].get(refit.KEY, {}).get("cycles", 0)
        lead = -(-lane["days"] // m["cfg"]["cycle_days"])
        if cover > lead or any(x["cargo"] == "farm_kits" for x in m["orders"]):
            return None
        # Leave two kits in the common Ceres pool; L-01 bids already ran.
        available = max(0,m["stock"]["belt_parts"] - 2)
        cash_floor = (lead + 1) * cfg["cost"]
        if cfg.get("reserve_contract") and m["belt_unfed"] and not cover:
            # A cold farm spends nothing while the kit is in transit. Keep two
            # paid cycles at restart, not a reserve for months it cannot work.
            cash_floor = 2 * cfg["cost"]
        return ("belt_parts",available,FARM,belt,cash_floor)
    return None


def cofinance(s, m, lane, invoice, farm_budget):
    """Cover a real kit invoice shortfall without raiding protected operations."""
    if lane["id"] != "belt_to_moon_farm_kits" or not m["belt_unfed"]:
        return 0
    state, cfg = m[KEY], m["cfg"][KEY]
    compact = cfg.get("reserve_contract")
    if not compact or farm_budget < 0 or farm_budget >= invoice:
        return 0
    belt = m["cfg"]["operating_accounts"]["belt"]
    if any(m["wear"][route] >= rule["wear_limit"]
           for route, rule in m["cfg"]["maintenance"].items() if rule["operator"] == "belt"):
        return 0
    free = ledger.balance(s.economic_ledger, belt) - freight_dividend.protected_cash(m)
    gap = invoice - farm_budget
    if gap > min(invoice * compact["share_pct"] // 100, compact["limit"] - state["committed"], free):
        return 0
    return gap


def commit(s, m, order, escrow, contribution, when):
    funder = m["cfg"]["operating_accounts"]["belt"]
    ref = order["id"]
    ledger.transfer(s.economic_ledger, ref + ":nf31-match", funder, escrow,
                    contribution, when, "Церера: покрыта часть заказа на оснастку продовольственного резерва", ref)
    m[KEY]["committed"] += contribution
    order["nf31_match"] = contribution


def funding_balances(s, m):
    state, proceeds = m[KEY], s.economic_ledger["entries"]
    cap = m["cfg"][KEY].get("reserve_contract")
    if not cap:
        return "committed" not in state
    shipped = {r["id"]:r for r in m["orders"] if r.get("nf31_match")}
    funder = m["cfg"]["operating_accounts"]["belt"]
    total = 0
    for key, entry in proceeds.items():
        if not key.endswith(":nf31-match"):
            continue
        ref, grant = entry["reference"], entry["amount"]
        ordinary = proceeds.get(ref + ":reserve", {})
        order = shipped.get(ref)
        if (not ref.startswith("solar:belt_to_moon_farm_kits:") or entry["payer"] != funder
                or ordinary.get("payer") != FARM or ordinary.get("payee") != entry["payee"]
                or not ordinary.get("amount", 0)):
            return False
        invoice = grant + ordinary["amount"]
        if grant * 100 > invoice * cap["share_pct"]:
            return False
        if order is not None:
            if (order["nf31_match"] != grant or order["value"] + order["freight"] != invoice
                    or order["qty"] != 1 or order["origin"] != "belt" or order["destination"] != "moon"
                    or order["cargo"] != "farm_kits"):
                return False
        else:
            value, freight = (proceeds.get(ref + suffix, {}) for suffix in (":value", ":freight"))
            if (value.get("payee") != funder or freight.get("payee") != funder
                    or value["amount"] + freight["amount"] != invoice):
                return False
        total += grant
    return (all(ref + ":nf31-match" in proceeds for ref in shipped)
            and total == state["committed"] <= cap["limit"])


def check(s, m):
    if KEY not in m:
        return {}
    g = m["totals"].get
    st, opening, cfg = m["stock"], m["opening"], m["cfg"][KEY]
    j = s.economic_ledger
    return {"nf31_funding": funding_balances(s, m),
            "nf31_stock": st["moon_food"] == opening["moon_food"] + g("made_moon_food",0)
            - g("eaten_moon_food",0) - g("sent_moon_food",0)
            and st["moon_farm_kits"] == opening["moon_farm_kits"] + g("received_moon_farm_kits",0) - g("used_moon_farm_kits",0),
            "nf31_wear": m[KEY]["charges"] == g("used_moon_farm_kits",0) * cfg["kit_life"]
            + m.get(refit.KEY, {}).get("used", 0) * m["cfg"].get(refit.KEY, {}).get("cycles", 0) - g("moon_harvests",0)
            and ledger.balance(j,EXPENSES) == cfg["cost"] * g("moon_harvests",0)}
