"""Optional ST-07 pilot: survey, finite material, and paid local acceptance."""
from hashlib import sha256

from . import ceres_ration_cofinance as cofinance, economic_ledger as ledger, freight_dividend, mineral_market, solar_restart

KEY = "ceres_local_food"
FLAG = "NEXUS_CERES_LOCAL_FOOD_PILOT"
LINER_FLAG = "NEXUS_CERES_RETURN_LINERS_PILOT"
SERVICE = "Ceres:st07_food_contractor_receipts"
PREFIX = "ceres:local-food:"
LABELS = {
    "survey": "На Церере оплачено обследование водного участка. Запас ещё не подтверждён.",
    "proved": "Обследование подтвердило конечный пригодный запас воды. Производства пока нет.",
    "dry": "Обследование Цереры не подтвердило пригодный для опытного участка запас воды.",
    "fitting": "Оплачен монтаж опытного участка. Использована местная оснастка, пайки ещё не приняты.",
    "fitting_liners": "Для стенда Цереры приняты каркасы из оплаченных рудных поставок. Ремонтные лоты не забирали.",
    "ready": "Опытный участок Цереры прошёл приёмку. Выпуск зависит от воды, смеси и бюджета.",
}
FIELDS = ("survey_days","fitting_days","survey_cost","fitting_cost","crop_cost","crop",
          "minimum_water","water_span","parts","part_floor","nutrient_cap","trigger_ore")


def install(s,m):
    cfg = m["cfg"].get(KEY)
    if cfg is None:
        return
    days = m["cfg"]["cycle_days"]
    if (any(type(cfg[k]) is not int or cfg[k] <= 0 for k in FIELDS)
            or any(cfg[k] % days for k in ("survey_days","fitting_days"))
            or cfg["crop"] > m["cfg"]["production"]["belt_food_to_run"]
            or cfg["nutrient_cap"] < 2 * cfg["crop"] or not cfg["basis"]
            or (cfg.get("return_liners") and type(cfg.get("lots_per_liner")) is not int)
            or (cfg.get("return_liners") and cfg["lots_per_liner"] <= 0)):
        raise ValueError("Invalid ST-07 food trial")
    ledger.open_account(s.economic_ledger,SERVICE,0,cfg["basis"])
    m[KEY] = {"phase":"candidate","due":None,"surveyed":None,"fitted":None,
              "first_yield":None,"proved":None,"water":0,"harvests":0,
              "nutrients":0,"recovered":0,"last":None}


def sample(seed,cfg):
    return int(sha256(f"{seed}:st07-food-survey-v1".encode()).hexdigest()[:12],16) % cfg["water_span"]


def payer(m):
    return m["cfg"]["operating_accounts"]["belt"]


def can_pay(s,m,cost):
    return ledger.balance(s.economic_ledger,payer(m)) >= freight_dividend.protected_cash(m) + cost


def pay(s,m,key,minute,amount,note):
    tag = PREFIX + key
    ledger.transfer(s.economic_ledger,tag,payer(m),SERVICE,amount,minute,note,tag)


def proved_liners(m):
    """Frames were shipped around actual, accepted ore, not forged from the ore.

    Each site qualifies a frame only after a whole contract block. Fractional
    blocks from different sites are not pooled. Nobody in the ordinary spare
    market accepts these as certified pressure or transport equipment.
    """
    policy = m["cfg"][KEY]
    if not policy.get("return_liners"):
        return 0
    sites = m.get(mineral_market.KEY, {}).get("sites", {})
    return sum(site["received"] // policy["lots_per_liner"] for site in sites.values())


def frame_supply(m):
    cfg = m["cfg"][KEY]
    if cfg.get("return_liners"):
        return proved_liners(m) - m["totals"].get("st07_used_liners",0) >= cfg["parts"]
    return m["stock"]["belt_parts"] >= cfg["part_floor"] + cfg["parts"]


def procure(s,m,day,minute,inc):
    """Follow ordinary orders; protect next-cycle operating reserves."""
    x = m.get(KEY)
    if not x:
        return None
    cfg, st = m["cfg"][KEY], m["stock"]
    phase = x["phase"]
    if phase == "survey" and day >= x["due"]:
        proved = sample(s.id,cfg)
        viable = proved >= cfg["minimum_water"]
        x.update(phase="proved" if viable else "dry", due=None,
                 proved=proved, water=proved if viable else 0)
        return x["phase"]
    if phase == "fitting" and day >= x["due"]:
        x.update(phase="ready",due=None,first_yield=day+m["cfg"]["cycle_days"])
        return "ready"
    if phase == "candidate":
        ore = st["belt_ore"] + m.get(mineral_market.KEY,{}).get("ore",0)
        if ore > cfg["trigger_ore"] or not can_pay(s,m,cfg["survey_cost"]):
            return None
        pay(s,m,"survey",minute,cfg["survey_cost"],LABELS["survey"])
        x.update(phase="survey",due=day+cfg["survey_days"],surveyed=day)
        return "survey"
    if phase == "proved" and frame_supply(m):
        if can_pay(s,m,cfg["fitting_cost"] + cfg["crop_cost"] * 2):
            if cfg.get("return_liners"):
                pay(s,m,"fit",minute,cfg["fitting_cost"],
                    "Оплачена приёмка стенда на каркасах фактически принятых рудных поставок")
                inc(m,"st07_used_liners",cfg["parts"])
            else:
                pay(s,m,"fit",minute,cfg["fitting_cost"],LABELS["fitting"])
                st["belt_parts"] -= cfg["parts"]
                inc(m,"st07_fitted_parts",cfg["parts"])
            x.update(phase="fitting",due=day+cfg["fitting_days"],fitted=day)
            return "fitting_liners" if cfg.get("return_liners") else "fitting"
    return None


def harvest(s,m,day,minute,inc):
    """Accept only material output. Current-cycle consumption is not a feedstock."""
    x = m.get(KEY)
    if not x or x["phase"] != "ready" or day < x["first_yield"]:
        return 0
    cfg = m["cfg"][KEY]
    home = m["cfg"]["production"]["belt_local_food"]
    missing = max(0,home - solar_restart.unreserved_food(m))
    made = min(cfg["crop"],missing,x["water"],x["nutrients"]//2)
    if not made or f"{PREFIX}harvest:{day}" in s.economic_ledger["entries"]:
        return 0
    if not can_pay(s,m,cfg["crop_cost"]) and not cofinance.cover(s,m,payer(m),day,minute,cfg["crop_cost"]):
        return 0
    pay(s,m,f"harvest:{day}",minute,cfg["crop_cost"],
        "Церера: приняты местные партии; оплачены энергия, работа и проверка")
    x["water"] -= made
    x["nutrients"] -= 2*made
    x["harvests"] += 1
    x["last"] = {"day":day,"accepted":made}
    if not x["water"]:
        x["phase"] = "depleted"
    m["stock"]["belt_food"] += made
    inc(m,"made_belt_local_food",made)
    return made


def collect(m,issued):
    x = m.get(KEY)
    if x and x["phase"] in ("fitting","ready") and issued:
        n = min(issued,max(0,m["cfg"][KEY]["nutrient_cap"]-x["nutrients"]))
        x["nutrients"] += n
        x["recovered"] += n


def public(m):
    x = m.get(KEY)
    if x is None:
        return None
    return {"phase":x["phase"],"accepted":m["totals"].get("made_belt_local_food",0),
            "due":None if x["due"] is None else x["due"]-m["epoch"],
            **({"frames":m["totals"]["st07_used_liners"]} if m["totals"].get("st07_used_liners") else {})}


def check(s,m):
    x = m.get(KEY)
    if not x:
        return {}
    cfg,t = m["cfg"][KEY],m["totals"]
    produced = t.get("made_belt_local_food",0)
    expected = {}
    if x["surveyed"] is not None:
        expected[PREFIX+"survey"] = (x["surveyed"],cfg["survey_cost"])
    if x["fitted"] is not None:
        expected[PREFIX+"fit"] = (x["fitted"],cfg["fitting_cost"])
    seen = {}
    harvests = expenses = 0
    for k,row in s.economic_ledger["entries"].items():
        if not k.startswith(PREFIX):
            continue
        if (row["payer"] != payer(m) or row["payee"] != SERVICE or row["reference"] != k
                or any(row.get(key) for key in ("imported","payer_external","payee_external"))
                or row["minute"] % 1440 != 480):
            return {KEY:False}
        day = row["minute"]//1440
        if k == f"{PREFIX}harvest:{day}":
            if x["first_yield"] is None or day < x["first_yield"] or row["amount"] != cfg["crop_cost"]:
                return {KEY:False}
            harvests += 1
        else:
            seen[k] = (day,row["amount"])
        expenses += row["amount"]
    viable = x["proved"] is not None and x["proved"] >= cfg["minimum_water"]
    fitted = cfg["parts"] if x["fitted"] is not None else 0
    liners = t.get("st07_used_liners",0)
    return {KEY:seen == expected and harvests == x["harvests"]
            and harvests <= produced <= harvests*cfg["crop"]
            and ("ceres_nutrient_corridor" in m or not x.get("imported",0))
            and (x["proved"] is None or x["proved"] == sample(s.id,cfg))
            and x["water"] == ((x["proved"] if viable else 0)
                +m.get("ceres_water_loop",{}).get("accepted",0)-produced) >= 0
            and x["nutrients"] == x["recovered"]+x.get("imported",0)-2*produced
            and 0 <= x["nutrients"] <= cfg["nutrient_cap"]+x.get("imported",0)
            and x["recovered"] <= t.get("eaten_belt_food",0)
            and liners == (fitted if cfg.get("return_liners") else 0)
            and liners <= proved_liners(m)
            and t.get("st07_fitted_parts",0) == (0 if cfg.get("return_liners") else fitted)
            and ledger.balance(s.economic_ledger,SERVICE) == expenses}
