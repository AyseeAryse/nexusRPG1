"""A charter treasury, finite survey program and transfer of suspended concessions."""
from copy import deepcopy
from hashlib import sha256

from src.content.origin_context import is_magnate

from . import ceres_fiscal, economic_ledger as ledger, mineral_market as mineral, ceres_royalty_works as civic

FILE = "CERES_TREASURY_2387.json"
KEY = "treasury"
LEGACY_NO_TREASURY = "legacy_no_ceres_treasury"
FUND = "Ceres:charter_treasury"
WALLET = "hero:wallet"
PREFIX = "Софинансировать разведку Цереры · "
MINUTES = 30
ACQUIRE = "Купить концессию Цереры · "
ACQUISITION = "private_concession"
VENTURE = "Ceres:private_project_company"

SERVICES = "Ceres:common_infrastructure_receipts"
SURVEY = "Ceres:geological_survey_receipts"
SPONSOR = "Ceres:industrial_partner_fund"


def preserve_saved_authority(state):
    """An established Ceres market is not a vote to add an opening budget."""
    market = (state.solar_exchange or {}).get(mineral.KEY)
    if not market or KEY in market:
        return
    journal = state.economic_ledger
    accounts = {FUND, SPONSOR, SERVICES, SURVEY}
    opened = accounts.intersection(journal.get("accounts", {}))
    if not opened:
        market[LEGACY_NO_TREASURY] = True
        return
    # An untouched programme whose complete opening book already exists can
    # recover its setup. Never erase prior obligations or fabricate cash.
    if opened != accounts or any(row.get("payer") in accounts or row.get("payee") in accounts
                                for row in journal.get("entries", {}).values()):
        raise ValueError("Recorded Ceres charter activity has no saved fiscal state")


def install(m, s, spec, day):
    v = m.get(mineral.KEY)
    if not v or KEY in v or v.get(LEGACY_NO_TREASURY) or not spec:
        return
    keys = ("opening", "sponsor_opening", "reserve", "royalty_pct", "period_days",
            "common_service", "site_fee", "missed_to_suspend", "buyer_reserve",
            "asset_value", "survey_threshold")
    if (any(type(spec[k]) is not int or spec[k] <= 0 for k in keys)
            or spec["royalty_pct"] >= 100 or spec["period_days"] % 30
            or spec["policy"] not in ("invest", "reserve")):
        raise ValueError("Invalid fiscal policy")
    ids = {x["id"] for x in v["cfg"]["sites"]}
    for p in spec["prospects"]:
        fields = ("survey_cost", "survey_days", "commission", "geological_floor", "geological_span",
                  "viable_lots", "grade", "lot_limit", "days", "work_cost", "ask")
        if (p["id"] in ids or not p["label"] or any(type(p[k]) is not int or p[k] <= 0 for k in fields)
                or p["survey_days"] % 30 or p["days"] % 5 or p["grade"] > 100
                or p["ask"] <= p["work_cost"] or p["ask"] > v["cfg"]["max_unit_bid"]):
            raise ValueError("Invalid prospect")
        ids.add(p["id"])
    j = ledger.book(s)
    ledger.open_account(j, FUND, spec["opening"], spec["capital_basis"])
    ledger.open_account(j, SPONSOR, spec["sponsor_opening"], spec["sponsor_basis"])
    ledger.open_account(j, SERVICES, 0, "Фактическая оплата содержания общей промышленной инфраструктуры.")
    ledger.open_account(j, SURVEY, 0, "Оплаченные выезды геологов и ввод подтверждённых участков.")
    v[KEY] = {"cfg": deepcopy(spec), "installed": day, "next_dues": None, "arrears": 0,
              "royalties": 0, "fees": 0, "services": 0, "survey_spend": 0, "assets": 0,
              "program": {}, "last_deferral": None}
    civic.install(s, m, v[KEY])


def state(m):
    return m.get(mineral.KEY, {}).get(KEY)


def collect(s, m, arrivals, day, minute):
    t = state(m)
    if not t:
        return
    for order in arrivals:
        value = order["qty"] * order["ask"] * t["cfg"]["royalty_pct"] // 100
        if not value:
            continue
        ref = order["id"] + ":royalty"
        ledger.transfer(s.economic_ledger, ref, order["seller"], FUND, value, minute,
                        "Доля уставного фонда с принятой минеральной партии", order["id"])
        t["royalties"] += value


def owner(site, r):
    return r.get("owner", site["account"])


def _levy(s, v, t, day, minute):
    cfg = t["cfg"]
    j = s.economic_ledger
    amount = cfg["common_service"] + t["arrears"]
    paid = min(ledger.balance(j, FUND), amount)
    if paid:
        ref = f"ceres:services:{day}"
        ledger.transfer(j, ref, FUND, SERVICES, paid, minute, "Содержание промышленного узла", ref)
        t["services"] += paid
    t["arrears"] = amount - paid
    for site in v["cfg"]["sites"]:
        sid = site["id"]
        r = v["sites"][sid]
        if not r["permitted"] or not r["remaining"] or sid in v["paused_sites"] or r.get("suspended"):
            continue
        name = owner(site, r)
        due = r.get("fee_arrears", 0) + cfg["site_fee"]
        ref = f"ceres:site-dues:{sid}:{day}"
        if ledger.balance(j, name) >= due:
            ledger.transfer(j, ref, name, FUND, due, minute, "Плата за промышленную инфраструктуру участка", ref)
            t["fees"] += due
            r["fee_arrears"] = r["missed"] = 0
        else:
            r["fee_arrears"] = due
            r["missed"] = r.get("missed", 0) + 1
            if r["missed"] >= cfg["missed_to_suspend"]:
                r["suspended"] = True
                mineral.notice(v, day, f"Участок «{site['label']}» приостановлен: не оплачено содержание. Договоры в пути сохраняются.")


def _transferable(v, site, rec):
    return bool(rec.get("suspended") and rec["remaining"]
                and not any(o["site"] == site["id"] for o in v["orders"]))


def _buyers(j, v, cfg, holder):
    candidates = {SPONSOR}
    candidates.update(owner(x, v["sites"][x["id"]]) for x in v["cfg"]["sites"]
                      if v["sites"][x["id"]]["permitted"]
                      and not v["sites"][x["id"]].get("suspended")
                      and x["id"] not in v["paused_sites"])
    # A player may fund and operate one project, but the AI may not use
    # that company's cash to sign subsequent purchases on the player's behalf.
    candidates.difference_update((holder, VENTURE))
    return sorted((n for n in candidates
                   if ledger.balance(j, n) >= cfg["asset_value"] + cfg["buyer_reserve"]),
                  key=lambda n: (-ledger.balance(j, n), n))


def _sale(j, t, rec, holder, buyer, ref, minute):
    price, dues = t["cfg"]["asset_value"], rec["fee_arrears"]
    ledger.transfer(j, ref + ":dues", buyer, FUND, dues, minute, "Новый держатель погашает долг участка", ref)
    if price > dues:
        ledger.transfer(j, ref + ":seller", buyer, holder, price - dues, minute,
                        "Остаток цены оборудования прежнему держателю", ref)
    t["fees"] += dues
    t["assets"] += 1
    rec.update(owner=buyer, fee_arrears=0, missed=0, suspended=False)


def _transfer_sites(s, v, t, day, minute):
    j, cfg = s.economic_ledger, t["cfg"]
    for site in v["cfg"]["sites"]:
        sid = site["id"]
        r = v["sites"][sid]
        if not _transferable(v, site, r):
            continue
        holder = owner(site, r)
        # Receipts in transit may have restored solvency; prefer clearing debt to selling the asset.
        dues = r["fee_arrears"]
        ref = f"ceres:asset:{sid}:{day}"
        if ledger.balance(j, holder) >= dues + site["work_cost"]:
            ledger.transfer(j, ref + ":cure", holder, FUND, dues, minute, "Оператор погасил просрочку", ref)
            t["fees"] += dues
            r.update(fee_arrears=0, missed=0, suspended=False)
            label = "Оператор погасил просрочку и возобновил работы на участке"
        else:
            buyers = _buyers(j, v, cfg, holder)
            price = cfg["asset_value"]
            if not buyers or price < dues:
                continue
            _sale(j, t, r, holder, buyers[0], ref, minute)
            label = f"Права и оборудование выкуплены за {price} ₡, долг погашен. Остаток руды сохранён на участке"
        mineral.notice(v, day, f"{label} «{site['label']}».")

def geology(seed, p):
    digits = sha256(f"{seed}:ceres-v1:{p['id']}".encode()).hexdigest()[:12]
    return p["geological_floor"] + int(digits, 16) % p["geological_span"]


def _program(s, m, v, t, day, minute):
    j, cfg = s.economic_ledger, t["cfg"]
    for p in cfg["prospects"]:
        rec = t["program"].get(p["id"])
        if not rec:
            continue
        if rec["status"] == "survey" and rec["due"] <= day:
            rec["proved"] = geology(s.id, p)
            rec["status"] = "proved" if rec["proved"] >= p["viable_lots"] else "barren"
            message = (f"подтверждено партий {rec['proved']}" if rec["status"] == "proved"
                       else "промышленный запас не подтвердился")
            mineral.notice(v, day, f"Разведка «{p['label']}» завершена: {message}.")
        if rec["status"] == "proved":
            if ledger.balance(j, SPONSOR) < p["commission"] + cfg["buyer_reserve"]:
                continue
            ref = f"ceres:survey:{p['id']}:commission"
            ledger.transfer(j, ref, SPONSOR, SURVEY, p["commission"], minute,
                            "Частный партнёр оплатил ввод разведанного участка", ref)
            site = {k: p[k] for k in ("id", "label", "lot_limit", "grade", "days", "work_cost", "ask")}
            site.update(account=SPONSOR, permit=p["commission"], reserve=rec["proved"])
            v["cfg"]["sites"].append(site)
            v["sites"][p["id"]] = {"remaining": rec["proved"], "contracted": 0, "received": 0,
                                   "permitted": True}
            rec["status"] = "operating"
            mineral.notice(v, day, f"Промышленное партнёрство оплатило ввод «{p['label']}». Участок участвует в торгах.")
    candidate = survey_quote(s, m, v, t)
    if candidate is None:
        return
    p, public_cash = candidate
    if cfg["policy"] != "invest" or public_cash < p["survey_cost"]:
        key = "reserve" if cfg["policy"] != "invest" else "funding"
        if t["last_deferral"] != key:
            mineral.notice(v, day, "Разведка отложена: " + ("решено сохранить резерв." if key == "reserve"
                           else "средств сверх обязательств и резерва не хватило."))
        t["last_deferral"] = key
        return
    _start_survey(s, v, t, p, p["survey_cost"], 0, day, minute)


def survey_quote(s, m, v, t):
    if m["stock"]["belt_ore"] or v["opened"] is None:
        return None
    usable = sum(r["remaining"] for sid, r in v["sites"].items()
                 if not r.get("suspended") and sid not in v["paused_sites"])
    cfg = t["cfg"]
    if (usable + v["ore"] >= cfg["survey_threshold"]
            or any(r["status"] in ("survey", "proved") for r in t["program"].values())):
        return None
    p = next((p for p in cfg["prospects"] if p["id"] not in t["program"]), None)
    if p is None:
        return None
    liquidity = ceres_fiscal.liquidity(t, ledger.balance(s.economic_ledger, FUND))
    return p, liquidity["survey_capacity"]


def _cost_shares(s, m):
    t = state(m)
    if not t or t["cfg"]["policy"] != "invest" or t["last_deferral"] != "funding":
        return None
    quote = survey_quote(s, m, m[mineral.KEY], t)
    if quote is not None:
        p, public_cash = quote
        # Both parties must be solvent within the published terms. This is
        # co-financing, not a shortcut around a refusal or an insolvent charter.
        if 0 < public_cash < p["survey_cost"]:
            return p, public_cash, p["survey_cost"] - public_cash
    return None


def _start_survey(s, v, t, p, public_cash, private_cash, day, minute):
    j = s.economic_ledger
    ref = f"ceres:survey:{p['id']}"
    ledger.transfer(j, ref + ":commissioning_survey", FUND, SURVEY, public_cash, minute,
                    "Из казны оплачена геологоразведка", ref + ":commissioning_survey")
    out = {"status": "survey", "due": day + p["survey_days"]}
    if private_cash:
        ledger.transfer(j, ref + ":patron", WALLET, SURVEY, private_cash, minute,
                        "Целевой безвозвратный взнос на геологоразведку", ref, wallet=s.character)
        out["patron_share"] = private_cash
    t["program"][p["id"]] = out
    t["survey_spend"] += public_cash
    t["last_deferral"] = None
    if private_cash:
        mineral.notice(v, day, f"Разведка «{p['label']}» оплачена: {public_cash} ₡ из казны, "
                               f"{private_cash} ₡ целевого взноса. Это ещё не открытие участка.")
    else:
        mineral.notice(v, day, f"Казна оплатила разведку «{p['label']}»: {public_cash} ₡.")


def _player_quote(e):
    from . import solar_exchange

    s = e.state
    m, key = solar_exchange.local_market(s)
    if (key != "belt" or s.phase != "playing" or e.combat_engine.in_combat
            or s.character.get("age", 30) < 18):
        return None
    # Only the receiving port registers a signed patron agreement. The whole
    # settlement can read the same public project without visiting the desk.
    if not all(s.current_location.get(k) == val for k, val in m["ports"]["belt"].items()):
        return None
    now = e._campaign_minute()
    day = m["last_day"]
    if now < solar_exchange.moment(day) or now + MINUTES >= solar_exchange.moment(day + 1):
        return None
    quote = _cost_shares(s, m)
    if not quote:
        return None
    p, public_cash, private_cash = quote
    entries = s.economic_ledger["entries"]
    ref = f"ceres:survey:{p['id']}"
    if (s.character.get("credits", 0) < private_cash
            or ref + ":patron" in entries or ref + ":commissioning_survey" in entries):
        return None
    return day, p, public_cash, private_cash


def _command(quote):
    day, p, public_cash, private_cash = quote
    return f"{PREFIX}{p['id']}:{day}:{public_cash}:{private_cash}"


def _acquisition_quotes(e):
    from . import economic_scale, solar_exchange

    s = e.state
    m, key = solar_exchange.local_market(s)
    c = s.character
    if (key != "belt" or s.phase != "playing" or e.combat_engine.in_combat
            or not is_magnate(c) or c.get("age", 0) < 18
            or s.economic_scale.get("preset", {}).get("id") != economic_scale.LIVING_PROFILE
            or not all(s.current_location.get(k) == val for k, val in m["ports"]["belt"].items())):
        return []
    t = state(m)
    if not t or ACQUISITION in t or t["next_dues"] is None:
        return []
    v, j, cfg = m[mineral.KEY], s.economic_ledger, t["cfg"]
    day, now = m["last_day"], e._campaign_minute()
    if now < solar_exchange.moment(day) or now + MINUTES >= solar_exchange.moment(day + 1):
        return []
    quotes = []
    for site in v["cfg"]["sites"]:
        sid = site["id"]
        rec = v["sites"][sid]
        if not rec["permitted"] or sid in v["paused_sites"] or not _transferable(v, site, rec):
            continue
        holder = owner(site, rec)
        ref = f"ceres:asset:{sid}:{day}"
        dues, price = rec["fee_arrears"], cfg["asset_value"]
        reserve = max(cfg["buyer_reserve"], site["work_cost"] + cfg["site_fee"])
        if (holder == VENTURE or not 0 < dues <= price or c["credits"] < price + reserve
                or ledger.balance(j, holder) >= dues + site["work_cost"]
                or _buyers(j, v, cfg, holder)
                or any(f"{ref}:{suffix}" in j["entries"] for suffix in ("dues", "seller", "cure", "capital"))):
            continue
        # The action carries the observed day and terms, so a stale UI cannot
        # silently accept a new amount or a different scheduled sale.
        snapshot = sha256(f"{holder}:{rec['remaining']}:{rec['contracted']}".encode()).hexdigest()[:16]
        command = f"{ACQUIRE}{sid}:{day}:{price}:{dues}:{reserve}:{snapshot}"
        quotes.append((command, site, rec, holder, ref, price, dues, reserve))
    return quotes


def _acquire(e, action):
    quote = next((q for q in _acquisition_quotes(e) if q[0] == action), None)
    if quote is None:
        return {"error": "Выкуп недоступен: проверь предложение, личный капитал и полномочия кассы порта.",
                "game_state": e._get_client_state()}
    _, site, rec, holder, ref, price, dues, reserve = quote
    s = e.state
    m, j = s.solar_exchange, s.economic_ledger
    t = state(m)
    minute = e._campaign_minute() + MINUTES
    ledger.open_account(j, VENTURE, 0, "Вклад владельца в одну проектную компанию, не личный кошелёк или публичная смета.")
    ledger.transfer(j, ref + ":capital", WALLET, VENTURE, price + reserve, minute,
                    "Личный вклад в капитал компании; цена концессии и оборотный резерв", ref, wallet=s.character)
    _sale(j, t, rec, holder, VENTURE, ref, minute)
    t[ACQUISITION] = {"site": site["id"], "ref": ref, "price": price, "dues": dues,
                      "reserve": reserve, "seller": holder, "minute": minute}
    mineral.notice(m[mineral.KEY], m["last_day"], f"Концессия «{site['label']}» переоформлена. "
                   "Долг погашен, запас руды сохранён на участке.")
    s.conversation_history.append({"role": "user", "content": f"Выкуп концессии «{site['label']}»"})
    return e._finish_timed_action("Выкуп концессии",
        f"В компанию внесено {price + reserve} ₡ из личных средств. Цена выкупа {price} ₡, "
        f"включая {dues} ₡ долга; {reserve} ₡ осталось компании для работы. "
        "Руда не поступила в инвентарь. Прибыли без продаж нет.", MINUTES)


def investment(s):
    from . import solar_exchange

    m, key = solar_exchange.local_market(s)
    if key != "belt" or s.phase != "playing" or not is_magnate(s.character):
        return None
    t = state(m)
    deal = t.get(ACQUISITION) if t else None
    if not deal:
        return None
    site = next(x for x in m[mineral.KEY]["cfg"]["sites"] if x["id"] == deal["site"])
    rec = m[mineral.KEY]["sites"][deal["site"]]
    return {"name": site["label"], "capital": deal["price"] + deal["reserve"],
            "operating_cash": ledger.balance(s.economic_ledger, VENTURE),
            "holding": owner(site, rec) == VENTURE}


def options(e):
    offers = []
    if quote := _player_quote(e):
        _, p, _, private_cash = quote
        offers.append({"title": f"Внести безвозвратно {private_cash} ₡ из личных средств: «{p['label']}»",
                       "action": _command(quote)})
    for action, site, _, _, _, price, _, reserve in _acquisition_quotes(e):
        offers.append({"title": f"Выкупить «{site['label']}»: {price} ₡ за права и {reserve} ₡ в оборотку компании",
                       "action": action})
    return offers


def route(e, action):
    if action.startswith(ACQUIRE):
        return _acquire(e, action)
    if not action.startswith(PREFIX):
        return None
    quote = _player_quote(e)
    if quote is None or action != _command(quote):
        return {"error": "Взнос не принят: изменились условия, истёк срок или нет доступа к кассе порта.",
                "game_state": e._get_client_state()}
    day, p, public_cash, private_cash = quote
    s = e.state
    m = s.solar_exchange
    _start_survey(s, m[mineral.KEY], state(m), p, public_cash, private_cash, day, e._campaign_minute() + MINUTES)
    s.conversation_history.append({"role": "user", "content": f"Софинансировать «{p['label']}» за {private_cash} ₡"})
    return e._finish_timed_action(
        "Софинансировать разведку Цереры",
        f"Геологи получили {public_cash + private_cash} ₡, из них {private_cash} ₡ из твоего кошелька. "
        "Взнос не даёт прав на участок или гарантии найти руду.", MINUTES)


def cycle(s, m, day, minute):
    t = state(m)
    v = m.get(mineral.KEY)
    if not t or v["opened"] is None:
        return
    if t["next_dues"] is None:
        t["next_dues"] = day + t["cfg"]["period_days"]
    close_period = day >= t["next_dues"]
    if close_period:
        _levy(s, v, t, day, minute)
        t["next_dues"] += t["cfg"]["period_days"]
    _transfer_sites(s, v, t, day, minute)
    _program(s, m, v, t, day, minute)
    if close_period and (flow := civic.close(s, m, t, FUND, day, minute)):
        if flow["paid"]:
            mineral.notice(v, day, f"Из полученного роялти направлено на районные смены {flow['paid']} ₡. "
                           "Это пополнение сметы, а не уже выполненные смены.")
        elif flow["withheld"]:
            mineral.notice(v, day, "Роялти остались в промышленной смете: первоочередные обязательства и резерв.")


def public(s, m):
    t = state(m)
    if not t or t["next_dues"] is None:
        return None
    cofund = _cost_shares(s, m)
    return {"cofund": ({"name": cofund[0]["label"], "public_share": cofund[1], "gap": cofund[2]}
                       if cofund else None),
            "policy": t["cfg"]["policy"], "balance":ledger.balance(s.economic_ledger,FUND),
            "reserve": t["cfg"]["reserve"], "public_arrears":t["arrears"],
            "royalties":t["royalties"], "fees":t["fees"], "public_costs":t["services"],
            "survey_spend":t["survey_spend"], "transfers":t["assets"],
            **({"civic_works":dict(t[civic.KEY]["last"])} if t.get(civic.KEY,{}).get("last") else {}),
            "program":[{"name":p["label"], "status":t["program"][p["id"]]["status"],
                         "patron_share":t["program"][p["id"]].get("patron_share", 0)}
                       for p in t["cfg"]["prospects"] if p["id"] in t["program"]]}


def _acquisition_audit(j, deal):
    if not deal:
        return VENTURE not in j["accounts"]
    ref, price, dues = (deal[k] for k in ("ref", "price", "dues"))
    amounts = (price + deal["reserve"], dues, price - dues)
    for (suffix, payer, payee), amount in zip((
            (":capital", WALLET, VENTURE), (":dues", VENTURE, FUND),
            (":seller", VENTURE, deal["seller"])), amounts):
        row = j["entries"].get(ref + suffix)
        if not amount:
            if row:
                return False
            continue
        if (amount < 0 or not row or row["reference"] != ref or row["payer"] != payer
                or row["payee"] != payee or row["amount"] != amount or row["minute"] != deal["minute"]
                or row["payer_external"] != (payer == WALLET) or row.get("payee_external") or row["imported"]):
            return False
    return j["accounts"].get(VENTURE, {}).get("opening") == 0


def check(s, m):
    t = state(m)
    if not t:
        return {}
    v = m[mineral.KEY]
    by_id = {x["id"]:x for x in v["cfg"]["sites"]}
    j = s.economic_ledger
    def survey_matches(p):
        ref = f"ceres:survey:{p['id']}"
        r = t["program"][p["id"]]
        public_cash = j["entries"].get(ref + ":commissioning_survey", {}).get("amount", 0)
        private = j["entries"].get(ref + ":patron")
        share = r.get("patron_share", 0)
        return (public_cash > 0 and public_cash + share == p["survey_cost"]
                and ((share == 0 and private is None)
                     or (private is not None and share > 0 and private["amount"] == share
                         and private["payer"] == WALLET and private["payee"] == SURVEY
                         and private["payer_external"] and not private["imported"])))

    return {
        **civic.check(s, m, t, FUND),
        "ceres_public_budget": t["arrears"] >= 0
        and ledger.balance(j, FUND) == t["cfg"]["opening"] + t["royalties"] + t["fees"] - t["services"] - t["survey_spend"] - t.get(civic.KEY, {}).get("paid", 0),
        "ceres_private_title_funding": _acquisition_audit(j, t.get(ACQUISITION)),
        "ceres_survey_sources": all(survey_matches(p) for p in t["cfg"]["prospects"] if p["id"] in t["program"]),
        "ceres_prospect_titles": all(
            (r["status"] == "operating") == (sid in by_id)
            and (sid not in by_id or by_id[sid]["reserve"] == r["proved"])
            and f"ceres:survey:{sid}:commissioning_survey" in j["entries"]
            and (sid not in by_id or f"ceres:survey:{sid}:commission" in j["entries"])
            for sid,r in t["program"].items()),
        "ceres_fee_liabilities": all(r.get("fee_arrears",0) >= 0
             and (not r.get("suspended") or r.get("fee_arrears",0) > 0)
             and owner(by_id[sid], r) in j["accounts"] for sid,r in v["sites"].items()),
    }
