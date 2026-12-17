"""Paid, lossy water reclamation for the optional ST-07 game trial."""
from . import ceres_food as food, ceres_nutrients as supplies, ceres_ration_cofinance as cofinance, economic_ledger as ledger

KEY = "ceres_water_loop"
FLAG = "NEXUS_CERES_WATER_LOOP_PILOT"
SERVICE = cofinance.WATER_SERVICE
PREFIX = "ceres:water-loop:"
TEXT = {
    "fit":"Церера: монтаж сбора воды оплачен. Готовой очищенной воды пока нет.",
    "work":"Церера: из накопленного оборотного запаса оплачена обработка. Идёт проверка.",
    "accepted":"Церера: возвратная вода принята после проверки. Это не новое месторождение.",
}
FIELDS = ("ratio","cap","min_batch","max_batch","install_cost","treat_cost","days","min_output","trigger")


def install(s,m):
    c=m["cfg"].get(KEY)
    if not c:
        return
    if (food.KEY not in m or not m["cfg"][food.KEY].get("return_liners")
            or any(type(c[k]) is not int or c[k] <= 0 for k in FIELDS)
            or c["ratio"] < 2 or not c["cap"] >= c["max_batch"] >= c["min_batch"]
            or c["days"] % m["cfg"]["cycle_days"] or not c["basis"]):
        raise ValueError("Invalid ST-07 water loop")
    ledger.open_account(s.economic_ledger,SERVICE,0,c["basis"])
    m[KEY]={"installed":None,"start":None,"tank":0,"lost":0,"accepted":0,"pending":None,
            "last":None}


def _leg(s,m,key,day,amount,caption,*, workshop=False):
    ref=PREFIX+key
    payer = cofinance.SPONSOR if workshop else food.payer(m)
    ledger.transfer(s.economic_ledger,ref,payer,SERVICE,amount,day*1440+480,caption,ref)


def collect(m,before,after):
    """Only later, actual harvests contribute. Overflow is discarded."""
    x=m.get(KEY)
    if not x or x["installed"] is None:
        return
    c=m["cfg"][KEY]
    eligible=(after-x["start"])//c["ratio"]-(before-x["start"])//c["ratio"]
    stored=min(eligible,c["cap"]-x["tank"])
    x["tank"]+=stored
    x["lost"]+=eligible-stored


def receive(m,day):
    x=m.get(KEY)
    o=x and x["pending"]
    if not o or day<o["due"]:
        return 0
    f=m[food.KEY]
    f["water"]+=o["qty"]
    x["accepted"]+=o["qty"]
    if f["phase"]=="depleted":
        f["phase"]="ready"
    x["pending"]=None
    x["last"]={"day":day-m["epoch"],"event":"accepted","qty":o["qty"]}
    if o.get("workshop"):
        x["last"]["payer"] = "workshop"
    x["last_accepted"]=dict(x["last"])
    return o["qty"]


def _workshop_will_treat(s,m,p,field,qty):
    if "water_paid" not in m.get(cofinance.KEY,{}) or not m["belt_unfed"]:
        return False
    nutrient, shipment = m["cfg"][supplies.KEY], m[supplies.KEY]["order"]
    crop_cfg = m["cfg"][food.KEY]
    cost = p["treat_cost"] + crop_cfg["crop_cost"]
    on_hand = field["nutrients"] // 2
    if on_hand >= crop_cfg["crop"] or (shipment and shipment["phase"] == "belt"):
        # Already available input, or actually loaded on the final paid leg.
        useful = field["water"] < crop_cfg["crop"]
    else:
        # Bootstrap only when cleaning opens a real order that cannot
        # otherwise fit. Both invoices must be payable out of existing cash.
        cost += nutrient["value"] + nutrient["earth_freight"] + nutrient["luna_freight"]
        useful = (not shipment and supplies.available(s,m) >= nutrient["lot"]
                  and 2*field["water"] < nutrient["lot"] <= 2*(field["water"]+qty))
    return useful and cofinance.available(s,m) >= cost


def procure(s,m,day):
    x=m.get(KEY)
    if not x:
        return
    p,f=m["cfg"][KEY],m[food.KEY]
    if f["phase"] not in ("ready","depleted"):
        return
    if x["installed"] is None:
        # A dedicated discarded frame, never a repair lot or one of the food
        # tray frames. No new capital or water is credited by installation.
        already=m["totals"].get("st07_used_liners",0)
        made=m["totals"].get("made_belt_local_food",0)
        if (made < p["min_output"] or food.proved_liners(m)-already < 1
                or not food.can_pay(s,m,p["install_cost"]+p["treat_cost"])):
            return
        _leg(s,m,"fit",day,p["install_cost"],TEXT["fit"])
        x.update(installed=day,start=made,last={"day":day-m["epoch"],"event":"fit"})
        return
    if x["pending"] or f["water"] > p["trigger"] or x["tank"] < p["min_batch"]:
        return
    qty=min(x["tank"],p["max_batch"])
    workshop = not food.can_pay(s,m,p["treat_cost"])
    if workshop and not _workshop_will_treat(s,m,p,f,qty):
        return
    _leg(s,m,f"treat:{day}:{qty}",day,p["treat_cost"],TEXT["work"],workshop=workshop)
    x["pending"]={"qty":qty,"started":day,"due":day+p["days"]}
    x["tank"]-=qty
    x["last"]={"day":day-m["epoch"],"event":"work","qty":qty}
    if workshop:
        x["pending"]["workshop"] = True
        x["last"]["payer"] = "workshop"
        m[cofinance.KEY]["water_paid"] += p["treat_cost"]


def check(s,m):
    x=m.get(KEY)
    if not x:
        return {}
    c=m["cfg"][KEY]
    t=m["totals"]
    pending=x["pending"]
    j=s.economic_ledger
    installation=None
    processed=bills=0
    newest=None
    matched=False
    for key,row in j["entries"].items():
        if not key.startswith(PREFIX):
            continue
        workshop = row["payer"] == cofinance.SPONSOR and "water_paid" in m.get(cofinance.KEY,{})
        if (row["reference"]!=key or (row["payer"]!=food.payer(m) and not workshop) or row["payee"]!=SERVICE
                or row["minute"]%1440!=480
                or any(row.get(k) for k in ("imported","payer_external","payee_external"))):
            return {KEY:False}
        day=row["minute"]//1440
        if key==PREFIX+"fit":
            if workshop or row["amount"]!=c["install_cost"]:
                return {KEY:False}
            installation=day
        else:
            try:
                n=int(key.rsplit(":",1)[1])
            except ValueError:
                return {KEY:False}
            if (key!=f"{PREFIX}treat:{day}:{n}" or row["amount"]!=c["treat_cost"]
                    or x["installed"] is None or day<=x["installed"]
                    or not c["max_batch"]>=n>=c["min_batch"]):
                return {KEY:False}
            bills+=1
            if pending and pending["started"]==day:
                if (matched or pending["qty"]!=n or pending["due"]!=day+c["days"]
                        or bool(pending.get("workshop")) != workshop):
                    return {KEY:False}
                matched=True
            elif day+c["days"]>m["last_day"]:
                return {KEY:False}
            else:
                processed+=n
                newest=max(newest or (0,0,False),(day+c["days"],n,workshop))
    made=t.get("made_belt_local_food",0)
    if x["installed"] is None:
        return {KEY:installation is None and x["start"] is None and
                not any((x["tank"],x["lost"],x["accepted"],pending,processed))}
    return {KEY:installation==x["installed"] and bool(pending)==matched
            and food.proved_liners(m)>=t.get("st07_used_liners",0)+1
            and c["min_output"]<=x["start"]<=made and 0<=x["tank"]<=c["cap"] and x["lost"]>=0
            and ledger.balance(j,SERVICE)==c["install_cost"]+bills*c["treat_cost"]
            and x["accepted"]==processed
            and x.get("last_accepted")==({"day":newest[0]-m["epoch"],"event":"accepted","qty":newest[1],
                                           **({"payer":"workshop"} if newest[2] else {})}
                                         if newest else None)
            and (made-x["start"])//c["ratio"]==x["tank"]+x["lost"]+processed+(pending["qty"] if pending else 0)}


def public(m):
    x=m.get(KEY)
    if not x or x["last"] is None:
        return None
    event=x["last"]["event"]
    line=TEXT[event]
    if event != "accepted" and x.get("last_accepted",{}).get("day") == x["last"]["day"]:
        line=TEXT["accepted"]+" "+line
    return {**x["last"],"accepted":x["accepted"],"line":line,
            "due":x["pending"]["due"]-m["epoch"] if x["pending"] else None}
