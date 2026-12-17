"""Dry, certified Tokyo residue via actual spare capacity, never from unissued food."""
from . import ceres_food as food, ceres_ration_cofinance as cofinance, economic_ledger as ledger, market_network

KEY = "ceres_nutrient_corridor"
FLAG = "NEXUS_CERES_NUTRIENT_CORRIDOR_PILOT"
ESCROW = cofinance.TRANSIT
TOKYO = "Tokyo:certified_residue_receipts"
LUNA = "Luna:nutrient_forwarding_receipts"
PREFIX = cofinance.FREIGHT
ROUTE = "ROUTE-LB"
TEXT = {
    "earth": "Запас сырья из фактически выданных местных рационов отправлен из Нью-Токио через свободное окно.",
    "moon": "Сырьё принято на Луне; оно ещё не доставлено на Цереру.",
    "belt": "Луна: оплаченная партия сухой смеси отправлена на Цереру через свободный грузовой слот.",
    "accepted": "Церера: сухая смесь принята; оплачен завершённый рейс, урожай ещё не поступил.",
    "expired": "На Луне не нашлось второго окна в срок. Неиспользованный фрахт возвращён; груз не поступил.",
}


def install(s,m):
    p = m["cfg"].get(KEY)
    if not p:
        return
    if (food.KEY not in m or market_network.KEY not in s.citylife
            or not any(x["route"] == ROUTE and x["from"] == "moon" and x["to"] == "belt"
                       for x in m["cfg"]["lanes"])
            or any(type(p[x]) is not int or p[x] <= 0 for x in
                   ("ratio","lot","max_wait","value","earth_freight","luna_freight"))
            or not p["basis"]):
        raise ValueError("Invalid ST-07 nutrient corridor")
    p["earth_days"] = s.citylife[market_network.KEY]["policy"]["lunar"]["voyage_days"]
    p["belt_days"] = next(x["days"] for x in m["cfg"]["lanes"] if
                        x["route"] == ROUTE and x["from"] == "moon" and x["to"] == "belt")
    j = s.economic_ledger
    for account in (ESCROW,TOKYO,LUNA):
        ledger.open_account(j,account,0,p["basis"])
    m[KEY] = {"order":None,"shipped":0,"accepted":0,"expired":0,"last":None}


def available(s,m):
    # Conservative: first subtract all imports and the opening pantry from
    # every used lot. A sold, ordered or imported ration does not qualify.
    o = s.orbit
    p = m["cfg"][KEY]
    return max(0,(o["used"]-o["imports"]-12)//p["ratio"]-m[KEY]["shipped"])


def _event(x,m,stage,day,order):
    x["last"] = {"stage":stage,"day":day-m["epoch"]}
    if order.get("workshop"):
        x["last"]["payer"] = "workshop"


def _payer(m,order):
    return cofinance.SPONSOR if order.get("workshop") else food.payer(m)


def _pay(s,o,tag,payer,payee,total,minute,note):
    ledger.transfer(s.economic_ledger,o["id"]+":"+tag,payer,payee,total,minute,note,o["id"])


def after_terminal(s,day,row):
    """Reserve at most one point after household cargo and repair orders."""
    m = s.solar_exchange
    x = m.get(KEY) if m and m["active"] else None
    if (not x or not row or row["day"] != day or x["order"]
            or (x["last"] and x["last"]["day"] == day - m["epoch"])):
        return
    p,f = m["cfg"][KEY],m[food.KEY]
    if (not m["belt_unfed"] or f["phase"] != "ready" or not f["water"]
            or f["nutrients"] >= 2*m["cfg"][food.KEY]["crop"]
            or available(s,m) < p["lot"]
            or row["filter_points"]+row["food_points"] >= row["capacity"]):
        return
    cost = p["value"]+p["earth_freight"]+p["luna_freight"]
    use_workshop = not food.can_pay(s,m,cost)
    if use_workshop and not cofinance.may_buy_inputs(s,m,cost):
        return
    order = {"id":PREFIX+str(day),"qty":p["lot"],"sent":day,"due":day+p["earth_days"],
             "phase":"earth"}
    if use_workshop:
        order["workshop"] = True
    _pay(s,order,"hold",_payer(m,order),ESCROW,cost,day*1440+480,TEXT["earth"])
    if use_workshop:
        cofinance.count_freight(m,"held",cost)
    x["order"] = order
    x["source_at_dispatch"] = max(x.get("source_at_dispatch",0),x["shipped"] + available(s,m))
    x["shipped"] += p["lot"]
    row["nutrient_points"] = 1
    _event(x,m,"earth",day,order)


def receive(s,m,day,minute):
    x = m.get(KEY)
    o = x and x["order"]
    if not o or day < o["due"]:
        return
    p = m["cfg"][KEY]
    if o["phase"] == "earth":
        _pay(s,o,"origin",ESCROW,TOKYO,p["value"],minute,TEXT["moon"])
        _pay(s,o,"first",ESCROW,market_network.CARRIER,p["earth_freight"],minute,TEXT["moon"])
        o.update(phase="moon",due=day+p["max_wait"])
        _event(x,m,"moon",day,o)
    elif o["phase"] == "moon":
        _pay(s,o,"refund",ESCROW,_payer(m,o),p["luna_freight"],minute,TEXT["expired"])
        if o.get("workshop"):
            cofinance.count_freight(m,"returned",p["luna_freight"])
        x["expired"] += o["qty"]
        x["order"] = None
        _event(x,m,"expired",day,o)
    elif o["phase"] == "belt":
        f = m[food.KEY]
        # Transit may outlast the site, so receiving custody is not a harvest.
        _pay(s,o,"last",ESCROW,LUNA,p["luna_freight"],minute,TEXT["accepted"])
        x["accepted"] += o["qty"]
        f["imported"] = f.get("imported",0)+o["qty"]
        f["nutrients"] += o["qty"]
        x["order"] = None
        _event(x,m,"accepted",day,o)


def dispatch(s,m,day,capacity):
    x = m.get(KEY)
    o = x and x["order"]
    if not o or o["phase"] != "moon" or capacity <= 0:
        return None
    p = m["cfg"][KEY]
    o.update(phase="belt",due=day+p["belt_days"])
    _event(x,m,"belt",day,o)
    return {"route":ROUTE,"origin":"moon","destination":"belt","cargo":"nutrients",
            "qty":o["qty"],"slots":1,"due":o["due"]}


def check(s,m):
    x = m.get(KEY)
    if not x:
        return {}
    p = m["cfg"][KEY]
    source = max(0,(s.orbit["used"]-s.orbit["imports"]-12)//p["ratio"])
    # Import purchases cannot retroactively disqualify previously shipped
    # verified domestic material; provenance high-water is stored on booking.
    source = max(source,x.get("source_at_dispatch",0))
    total = p["value"]+p["earth_freight"]+p["luna_freight"]
    expected = {
                "origin":(ESCROW,TOKYO,p["value"]),"first":(ESCROW,market_network.CARRIER,p["earth_freight"]),
                "last":(ESCROW,LUNA,p["luna_freight"])}
    counts = {}
    j = s.economic_ledger
    for key,row in j["entries"].items():
        if not key.startswith(PREFIX):
            continue
        ref, tag = key.rsplit(":",1)
        held_row = j["entries"].get(ref+":hold",{})
        payer = held_row.get("payer")
        if payer != food.payer(m) and not (payer == cofinance.SPONSOR and
                                          "freight" in m.get(cofinance.KEY,{})):
            return {KEY:False}
        expected_legs = {"hold": (payer,ESCROW,total), "refund": (ESCROW,payer,p["luna_freight"])}
        if (row["reference"] != ref or (row["payer"],row["payee"],row["amount"])
                != expected_legs.get(tag, expected.get(tag))
                or any(row.get(k) for k in ("imported","payer_external","payee_external"))):
            return {KEY:False}
        counts.setdefault(ref,set()).add(tag)
    o = x["order"]
    pending = o and o["id"]
    needed = {"hold"} if o and o["phase"] == "earth" else {"hold","origin","first"}
    closed = [tags for ref,tags in counts.items() if ref != pending]
    valid = all(tags in ({"hold","origin","first","last"},{"hold","origin","first","refund"}) for tags in closed)
    held = (p["value"]+p["earth_freight"] if o and o["phase"] == "earth" else 0)+(p["luna_freight"] if o else 0)
    return {KEY: valid and (not o or (o["qty"] == p["lot"] and counts.get(pending) == needed
            and j["entries"][o["id"]+":hold"]["payer"] == _payer(m,o)))
            and sum("last" in t for t in closed)*p["lot"] == x["accepted"]
            and sum("refund" in t for t in closed)*p["lot"] == x["expired"]
            and x["shipped"] == x["accepted"]+x["expired"]+(p["lot"] if o else 0)
            and 0 <= x.get("source_at_dispatch",0) <= s.orbit["delivered"] // p["ratio"]
            and x["accepted"] == m[food.KEY].get("imported",0)
            and x["shipped"] <= source and ledger.balance(j,ESCROW) == held}
