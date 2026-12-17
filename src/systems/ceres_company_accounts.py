"""Owner's cash statement for one project company, not a valuation or public book."""
from . import ceres_treasury as title, mineral_market as ore


def _exact(j, key, payer, payee, reference):
    r = j["entries"].get(key)
    if (r and r["id"] == key and r["payer"] == payer and r["payee"] == payee
            and r["reference"] == reference and not any(
                r.get(k) for k in ("imported", "payer_external", "payee_external"))
            and type(r["amount"]) is int and r["amount"] > 0):
        return r
    return None


def statement(s):
    company = title.investment(s)
    if company is None or s.character.get("age", 0) < 18:
        return None
    m, j = s.solar_exchange, s.economic_ledger
    t = title.state(m)
    deal = t[title.ACQUISITION]
    owner = title.VENTURE
    site = next(p for p in m[ore.KEY]["cfg"]["sites"] if p["id"] == deal["site"])
    plot = m[ore.KEY]["sites"][site["id"]]
    result = {"name": company["name"], "holding": company["holding"], "verified": False}
    if not title._acquisition_audit(j, deal):
        return result

    income = dict(capital=0, accepted_ore=0, disposal_cash=0, other=0)
    paid = dict(acquisition=0, extraction=0, royalty=0, site_fees=0, other=0)
    balance = accepted = awaiting = 0
    ref = deal["ref"]
    mine = f"solar:mineral:{site['id']}:"
    charter = f"ceres:site-dues:{site['id']}:"
    asset = f"ceres:asset:{site['id']}:"
    orders = {o["id"]:o for o in m[ore.KEY]["orders"] if o["seller"] == owner}
    counted = set()
    for key, row in j["entries"].items():
        debit = row["payer"] == owner and not row.get("payer_external")
        credit = row["payee"] == owner and not row.get("payee_external")
        if not (debit or credit):
            continue
        amount = row["amount"]
        if (debit and credit or row.get("imported") or row["id"] != key
                or type(amount) is not int or amount <= 0 or row["minute"] < deal["minute"]):
            return result
        before, after = (("payer_before", "payer_after") if debit else ("payee_before", "payee_after"))
        change = -amount if debit else amount
        if row[before] != balance or row[after] != balance + change or balance + change < 0:
            return result
        balance += change
        if key == ref + ":capital":
            income["capital"] += amount
        elif key in (ref + ":dues", ref + ":seller"):
            paid["acquisition"] += amount
        elif key.startswith(mine) and key.endswith(":extract"):
            tag = key.removesuffix(":extract")
            r = _exact(j, key, owner, ore.WORK, tag)
            held = _exact(j, tag + ":reserved", m["cfg"]["operating_accounts"]["belt"], ore.ESCROW, tag)
            qty, remainder = divmod(amount, site["work_cost"])
            if (not r or not held or held["minute"] != r["minute"] or remainder
                    or not 0 < qty <= site["lot_limit"]):
                return result
            got = j["entries"].get(tag + ":accepted")
            order = orders.get(tag)
            if got:
                due = r["minute"] + site["days"] * 1440
                receipt = _exact(j, tag + ":accepted", ore.ESCROW, owner, tag)
                if (order or not receipt or receipt["amount"] != held["amount"] or receipt["minute"] != due):
                    return result
                royalty = receipt["amount"] * t["cfg"]["royalty_pct"] // 100
                tribute = _exact(j, tag + ":royalty", owner, title.FUND, tag)
                if (royalty and (not tribute or tribute["amount"] != royalty or tribute["minute"] != due)
                        or not royalty and tag + ":royalty" in j["entries"]):
                    return result
                accepted += qty
            else:
                if not order or order["qty"] != qty or order["qty"] * order["ask"] != held["amount"]:
                    return result
                counted.add(tag)
                awaiting += held["amount"]
            paid["extraction"] += amount
        elif key.startswith(mine) and key.endswith((":accepted", ":royalty")):
            tag, suffix = key.rsplit(":",1)
            if not _exact(j, tag + ":extract", owner, ore.WORK, tag):
                return result
            if suffix == "accepted" and credit:
                income["accepted_ore"] += amount
            elif suffix == "royalty" and debit:
                if tag + ":accepted" not in j["entries"]:
                    return result
                paid["royalty"] += amount
            else:
                return result
        elif debit and (key.startswith(charter) or key.startswith(asset) and key.endswith(":cure")):
            if not _exact(j, key, owner, title.FUND, key.removesuffix(":cure") if key.endswith(":cure") else key):
                return result
            paid["site_fees"] += amount
        elif credit and key.startswith(asset) and key.endswith(":seller"):
            tag = key.removesuffix(":seller")
            dues = _exact(j, tag + ":dues", row["payer"], title.FUND, tag)
            if (company["holding"] or not dues or not _exact(j, key, row["payer"], owner, tag)
                    or dues["minute"] != row["minute"] or amount + dues["amount"] != deal["price"]):
                return result
            income["disposal_cash"] += amount
        else:
            (paid if debit else income)["other"] += amount
    if (balance != company["operating_cash"] or sum(income.values()) - sum(paid.values()) != balance
            or counted != orders.keys() or income["capital"] != deal["price"] + deal["reserve"]):
        return result
    known_operating = income["accepted_ore"] - paid["extraction"] - paid["royalty"] - paid["site_fees"]
    return {
        **result, "verified": True, "cash": balance, "received": income, "paid": paid,
        "known_operating_cash_flow": known_operating, "accepted_lots": accepted,
        "reserved_at_buyer": awaiting, "remaining_lots": plot["remaining"] if company["holding"] else None,
        "site_arrears": plot.get("fee_arrears", 0) if company["holding"] else None,
    }


def route(e, action):
    if action.lower().rstrip(".!?") not in ("выписка моей компании", "открыть выписку моей компании"):
        return None
    r = statement(e.state)
    if r is None:
        line = "У тебя нет доступа к выписке проектной компании в этом месте."
    elif not r["verified"]:
        line = "Касса компании не сверена с проводками. Итоги пока скрыты."
    else:
        a, p = r["received"], r["paid"]
        line = (
            f"«{r['name']}»: вклад владельца {a['capital']} ₡, оплата концессии {p['acquisition']} ₡. "
            f"Принято {r['accepted_lots']} партий руды, выручка {a['accepted_ore']} ₡. "
            f"Добыча {p['extraction']} ₡, роялти {p['royalty']} ₡, сборы {p['site_fees']} ₡. "
            f"Ещё {r['reserved_at_buyer']} ₡ удерживает покупатель до приёмки, это не выручка. "
            f"В кассе компании {r['cash']} ₡, не в личном кошельке. "
            "Это движение денег, не оценка компании и не дивиденды."
        )
        if a["disposal_cash"]:
            line += f" При передаче прав прежней компании перечислено {a['disposal_cash']} ₡."
    return {"narrative":line, "game_state":e._get_client_state()}
