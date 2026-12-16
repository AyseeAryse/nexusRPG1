"""NF31 pilot terraces: paid production, local ration floor, physical kit wear."""

from . import economic_ledger as ledger

KEY = "agroluna"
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
    m[KEY] = {"opened":None, "charges":0}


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
    # No claim on L-01 repair kits: these modules live in a separate farm store.
    if not (state["charges"] or st["moon_farm_kits"]) or ledger.balance(j, FARM) < cfg["cost"]:
        made = 0
    if made:
        if not state["charges"]:
            st["moon_farm_kits"] -= 1
            increment(m,"used_moon_farm_kits",1)
            state["charges"] = cfg["kit_life"]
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
    return {"grown":made,"local":local,"unfed":cfg["home_rations"]-local,"reserve":min(cfg["home_rations"],st["moon_food"])}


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
        lead = -(-lane["days"] // m["cfg"]["cycle_days"])
        if cover > lead or any(x["cargo"] == "farm_kits" for x in m["orders"]):
            return None
        # Leave two kits in the common Ceres pool; L-01 bids already ran.
        available = max(0,m["stock"]["belt_parts"] - 2)
        cash_floor = (lead + 1) * cfg["cost"]
        return ("belt_parts",available,FARM,belt,cash_floor)
    return None


def check(s, m):
    if KEY not in m:
        return {}
    g = m["totals"].get
    st, opening, cfg = m["stock"], m["opening"], m["cfg"][KEY]
    j = s.economic_ledger
    return {"nf31_stock": st["moon_food"] == opening["moon_food"] + g("made_moon_food",0)
            - g("eaten_moon_food",0) - g("sent_moon_food",0)
            and st["moon_farm_kits"] == opening["moon_farm_kits"] + g("received_moon_farm_kits",0) - g("used_moon_farm_kits",0),
            "nf31_wear": m[KEY]["charges"] == g("used_moon_farm_kits",0) * cfg["kit_life"] - g("moon_harvests",0)
            and ledger.balance(j,EXPENSES) == cfg["cost"] * g("moon_harvests",0)}
