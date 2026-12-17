"""Versioned monetary/physical units for the tracked 2387 economy.

A legacy save has no profile. Its prices, balances and in-flight contracts are
not retroactively converted. Physical capacities are independent of prices.
"""
from copy import deepcopy
from os import environ

from . import ceres_food, ceres_nutrients, ceres_water_loop, ceres_ration_cofinance, agroluna, agroluna_local, earth_spares, lunar_recovery, mars_preventive_service, mars_water_recovery, solar_restart

FILE = "ECONOMIC_SCALE_2387.json"


PROFILE_ENV = "NEXUS_ECONOMY_PRESET"
LIVING_PROFILE = "solar-living-2387"
PILOTS = (
    ("solar", "agroluna", "NEXUS_AGROLUNA_PILOT"),
    ("solar", "mars_reclaim", "NEXUS_MARS_RECLAIM_PILOT"),
    ("solar", "earth_spares", "NEXUS_EARTH_SPARES_PILOT"),
    ("solar", "mars_water_recovery", "NEXUS_MARS_WATER_RECOVERY_PILOT"),
    ("solar", "mars_material_recovery", "NEXUS_MARS_MATERIAL_RECOVERY_PILOT"),
    ("treasury", "royalty_works", "NEXUS_CERES_ROYALTY_WORKS_PILOT"),
    ("regional_work", "civic_shift", "NEXUS_CERES_CIVIC_SHIFT_PILOT"),
)


def install(s, spec):
    if not spec or s.economic_scale:
        return
    profile = deepcopy(spec)
    integrated = environ.get(PROFILE_ENV) == LIVING_PROFILE
    default = "1" if integrated else "0"
    enabled = []
    blocked = []
    for group, name, flag in PILOTS:
        rules = profile.get(group, {})
        if environ.get(flag, default) != "1":
            rules.pop(name, None)
        elif name == "mars_water_recovery" and not rules.get("earth_spares"):
            if rules.pop(name, None):
                blocked.append({"pilot": name, "requires": "earth_spares"})
        elif rules.get(name):
            enabled.append(name)
    if environ.get("NEXUS_MARS_PREVENTIVE_SERVICE_PILOT") != "1":
        profile.get("solar", {}).pop("mars_preventive_service", None)
    elif environ.get(mars_preventive_service.PRESERVE_FLAG) != "1":
        if terms := profile.get("solar", {}).get(mars_preventive_service.KEY):
            terms.pop("hold_spares", None)
    solar = profile.get("solar", {})
    if environ.get(mars_water_recovery.SETTLEMENT_FLAG) != "1" or not solar.get(mars_water_recovery.KEY):
        solar.pop(mars_water_recovery.SETTLEMENT, None)
    if environ.get(lunar_recovery.FLAG) != "1":
        profile.get("solar", {}).pop(lunar_recovery.KEY, None)
    if environ.get(ceres_food.FLAG) != "1":
        solar.pop(ceres_food.KEY, None)
    elif ceres_food.KEY in solar and environ.get(ceres_food.LINER_FLAG) == "1":
        solar[ceres_food.KEY]["return_liners"] = True
    if environ.get(ceres_nutrients.FLAG) != "1" or ceres_food.KEY not in solar:
        solar.pop(ceres_nutrients.KEY,None)
    if (environ.get(ceres_water_loop.FLAG) != "1"
            or not solar.get(ceres_food.KEY,{}).get("return_liners")):
        solar.pop(ceres_water_loop.KEY,None)
    if environ.get(ceres_ration_cofinance.FLAG) != "1" or ceres_water_loop.KEY not in solar:
        solar.pop(ceres_ration_cofinance.KEY,None)
    elif (environ.get(ceres_ration_cofinance.FREIGHT_FLAG) == "1"
          and ceres_ration_cofinance.KEY in solar and ceres_nutrients.KEY in solar):
        solar[ceres_ration_cofinance.KEY]["nutrient_freight"] = True
        if environ.get(ceres_ration_cofinance.WATER_FLAG) == "1":
            solar[ceres_ration_cofinance.KEY]["water_service"] = True
    if agroluna.KEY in solar and environ.get(agroluna.CADENCE_FLAG) == "1":
        solar[agroluna.KEY]["stock_cadence"] = True
    if environ.get(agroluna_local.FLAG) != "1" or not solar.get(agroluna.KEY):
        solar.pop(agroluna_local.KEY, None)
    if environ.get(solar_restart.RELIEF_FLAG) != "1":
        solar.get(solar_restart.KEY, {}).pop(solar_restart.RELIEF, None)
    if integrated:
        # The engine loads saved rules, not a recomputation from current env.
        profile["preset"] = {"id": LIVING_PROFILE, "pilots": enabled, "blocked": blocked}
    s.economic_scale = profile


def shape(s, key, original):
    scale = s.economic_scale
    if not scale or not original:
        return original
    values = scale[key]
    config = deepcopy(original)
    b = scale["benchmarks"]

    def operating(bill):
        return bill["crew_shifts"] * b["technician_shift"] + sum(v for k,v in bill.items() if k != "crew_shifts")

    if key == "tokyo":
        config["finance"].update(kitchen_opening=values["kitchen_opening"], sponsor_opening=values["restart_reserve"])
        config.update(unit=values["materials_per_lot"], tender_margin=values["tender_margin_per_lot"],
                      pack_price=b["ration_pack_price"], packs_per_lot=b["packs_per_food_lot"])
        for o in config["offices"]:
            o.update(budget=values["contractor_cash"][o["id"]], levy=values["contractor_levy"][o["id"]])
    elif key == "lunar":
        if "production" in config:  # shared terminal
            lunar = config["lunar"]
            lunar.update(unit_cost=values["terminal_unit"], handling_per_module=values["terminal_handling"],
                         voyage_cost=values["terminal_voyage"], buyer_opening=values["terminal_opening"],
                         carrier_opening=values["terminal_carrier"], maintenance_co_pay_per_issued=values["household_co_pay"])
            lunar["invoice_total"] = lunar["quantity"] * (lunar["unit_cost"] + lunar["handling_per_module"]) + lunar["voyage_cost"]
            amounts = values["terminal_contributions"]
            for row in lunar["opening_funds"]["appropriation"]:
                row["credits"] = amounts[row["actor"]]
            lunar["opening_funds"]["operator"][0]["credits"] = lunar["carrier_opening"]
            config["production"]["energy_and_labor_per_unit"] = values["manufacture_unit"]
            config["credit"].update(lender_cash=values["credit_opening"], draw_cap=values["draw_cap"])
            config["food_household_rate_per_lot"] = scale["tokyo"]["household_rate"]
        elif "charter_cycle" in config:
            config.update(treasury_opening=values["treasury_opening"], maintenance_per_module=values["maintenance_per_module"])
            config["appropriation"].update(freight=values["freight_appropriation"], maintenance=values["maintenance_appropriation"])
            config["route"].update(**{n:values[n] for n in ("crew_per_voyage_day","port_fixed","handling_per_unit","carrier_working_cash")})
            cycle = config["charter_cycle"]
            cycle["amount"] = values["charter_assessment"]
            if "charter_base_term" in values:
                cycle["base_term"] = values["charter_base_term"]
            if values.get("maintenance_sponsors"):
                config["charter_cycle"]["sponsors"] = deepcopy(values["maintenance_sponsors"])
            if values.get("sponsor_review"):
                config["charter_cycle"]["sponsor_review"] = deepcopy(values["sponsor_review"])
            config["charter_cycle"]["emergency"]["cap"] = values["emergency_cap"]
        else:   # local household backup
            config["emergency_cost"] = values["emergency_cost"]
    elif key == "solar":
        if values.get("freight_watch"):
            config["freight_watch"] = {**values["freight_watch"], "wage": b["technician_shift"]}
        if values.get("freight_dividend"):
            config["freight_dividend"] = deepcopy(values["freight_dividend"])
        if values.get("restart_compact"):
            config["restart_compact"] = deepcopy(values["restart_compact"])
        if values.get("freight_tender"):
            config["freight_tender"] = deepcopy(values["freight_tender"])
        for actor, account in config["operating_accounts"].items():
            config["accounts"][account]["opening"] = values["operator_opening"][actor]
        for lane in config["lanes"]:
            lane.update(values["lanes"][lane["id"]])
        config.update(protected_local_cash=values["protected_cash"], retail={
            "pack_price":b["ration_pack_price"], "packs_per_lot":b["packs_per_food_lot"],
            **{n:values[n] for n in ("part_retail","ration_pressure_step","material_premium","part_pressure_step")},
        })
        if values.get(lunar_recovery.KEY):
            spec = deepcopy(values[lunar_recovery.KEY])
            spec["cost"] = operating(spec.pop("bill"))
            config[lunar_recovery.KEY] = spec
        if values.get("mars_ration_coop"):
            terms = deepcopy(values["mars_ration_coop"])
            terms["net_wages"] = values["plant_cycle"]["crew_shifts"] * b["technician_shift"]
            terms["cycle_food_budget"] = terms.pop("household_food_shifts") * b["technician_shift"]
            config["mars_ration_coop"] = terms
        if values.get("mars_reclaim"):
            spec = deepcopy(values["mars_reclaim"])
            spec["cost"] = operating(spec.pop("bill"))
            config["mars_reclaim"] = spec
        if values.get("mars_material_recovery"):
            spec = deepcopy(values["mars_material_recovery"])
            spec["cost"] = operating(spec.pop("bill"))
            config["mars_material_recovery"] = spec
        if values.get("mars_preventive_service"):
            spec = deepcopy(values["mars_preventive_service"])
            spec["cost"] = operating(spec.pop("bill"))
            config["mars_preventive_service"] = spec
        agroluna.shape(config, deepcopy(values.get("agroluna")))
        if values.get(agroluna_local.KEY) and config.get(agroluna.KEY):
            spec = deepcopy(values[agroluna_local.KEY])
            spec["cost"] = operating(spec.pop("bill"))
            config[agroluna_local.KEY] = spec
        if trial := values.get(ceres_food.KEY):
            terms = deepcopy(trial)
            for key in ("survey", "fitting", "crop"):
                terms[key + "_cost"] = operating(terms.pop(key + "_bill"))
            config[ceres_food.KEY] = terms
        if feed := values.get(ceres_nutrients.KEY):
            config[ceres_nutrients.KEY] = deepcopy(feed)
        if water_loop := values.get(ceres_water_loop.KEY):
            terms = deepcopy(water_loop)
            for key in ("install","treat"):
                terms[key+"_cost"] = operating(terms.pop(key+"_bill"))
            config[ceres_water_loop.KEY] = terms
        if cofinance := values.get(ceres_ration_cofinance.KEY):
            config[ceres_ration_cofinance.KEY] = deepcopy(cofinance)
        earth_spares.shape(config, deepcopy(values.get("earth_spares")))
        if values.get("mars_water_recovery"):
            config["mars_water_recovery"] = deepcopy(values["mars_water_recovery"])
        if values.get(mars_water_recovery.SETTLEMENT):
            bill = deepcopy(values[mars_water_recovery.SETTLEMENT])
            bill["cost"] = operating(bill.pop("bill"))
            config[mars_water_recovery.SETTLEMENT] = bill
        config["production"].update(mars_crop_operating_cost=operating(values["plant_cycle"]),
                                    belt_ore_work_cost=operating(values["smelting"]),
                                    belt_reclaim_work_cost=operating(values["reclaim"]))
        for route, cost in values["service_cash"].items():
            config["maintenance"][route]["service_cost"] = cost
    elif key == "mineral":
        config.update(**{n:values[n] for n in ("workshop_cash_reserve","max_unit_bid","max_part_markup")})
        config["scarcity_premium"] = scale["solar"]["material_premium"]
        for site in config["sites"]:
            site.update(values["sites"][site["id"]])
    elif key == "treasury":
        if values.get("royalty_works"):
            config["royalty_works"] = deepcopy(values["royalty_works"])
        config.update(opening=sum(values["appropriation"].values()), asset_value=sum(values["asset_bill"].values()),
                      **{n:values[n] for n in ("sponsor_opening","reserve","common_service","site_fee","buyer_reserve")})
        for p in config["prospects"]:
            terms = values["prospects"][p["id"]]
            p.update(survey_cost=operating(terms["survey_bill"]), commission=operating(terms["commission_bill"]),
                     work_cost=terms["work_cost"], ask=terms["ask"])
    elif key == "heir":
        config.update(values)
    return config


def size(config):
    return config.get("packs_per_lot", 1)


def retail_count(full, loose, capacity):
    return full * capacity + loose


def open_and_sell(full, loose, capacity):
    """Break one real sealed lot only if there are no packets on the counter."""
    if loose:
        return full, loose - 1, False
    if full:
        return full - 1, capacity - 1, True
    raise ValueError("Ration shelf empty")


def shelf_balanced(full_lots_opened, sold_packs, loose, capacity):
    return 0 <= loose < capacity and full_lots_opened * capacity == sold_packs + loose


def view(s):
    spec = s.economic_scale
    if not spec:
        return None
    b = spec["benchmarks"]
    preset = {"preset": deepcopy(spec["preset"])} if "preset" in spec else {}
    return {**b, **preset, "price_per_day": b["ration_pack_price"] // b["days_per_pack"],
            "district_month_base":b["district_day_wage"] * b["paid_shifts_month"],
            "technician_month_base":b["technician_shift"] * b["paid_shifts_month"]}


def no_buyback(s, item):
    return bool(s.economic_scale and item == "C_RATION_3D")
