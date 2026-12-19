"""Read-only consolidated statements for specific public programs, not national wealth."""

from collections import defaultdict

from . import ceres_fiscal, ceres_royalty_works, ceres_title, ceres_treasury, charter_budget, l01_freight_accounts, lunar_filters, lunar_fiscal, market_network, mars_water_recovery as water, mineral_market, polar_procurement, regional_work, solar_exchange

DAY = 1440
WINDOW = 30

# Fixed public categories. Never relay the original description, reference,
# private wallet identifier, or balances of unlisted counterparties.
EARNS = {
    "allocations": "Целевые взносы",
    "fees": "Инфраструктурные сборы",
    "royalties": "Роялти по принятой руде",
    "community": "Добровольное финансирование",
    "utility": "Вода и энергия фактических тепличных циклов",
    "other_in": "Прочие поступления",
}
SPENDS = {
    "wages": "Выполненные дополнительные смены",
    "freight": "Принятая перевозка или поставка",
    "repair": "Восстановленные фильтры",
    "maintenance": "Содержание инфраструктуры",
    "survey": "Оплаченная разведка",
    "utility_cost": "Оплаченные насосы и технические смены",
    "utility_spares": "Средства под отправленную оснастку",
    "other_out": "Прочие выплаты",
}


def _kind(entry_id, direction):
    if direction == "in":
        if entry_id.startswith("solar:harvest:"):
            return "utility"
        if entry_id.startswith("polar_procurement:voluntary:"):
            return "community"
        if entry_id.startswith(("polar_procurement:contribution:", "charter_budget:", "corridor:grant:")):
            return "allocations"
        if entry_id.endswith(":royalty"):
            return "royalties"
        if entry_id.startswith(("ceres:site-dues:", "ceres:asset:")):
            return "fees"
        return "other_in"
    if entry_id.endswith(":pump-settled"):
        return "utility_cost"
    if entry_id.endswith(water.LEG):
        return "utility_spares"
    if entry_id.startswith("regional:") and (":site:" in entry_id or entry_id.endswith(":player")):
        return "wages"
    if (entry_id.startswith("polar_procurement:settle:") or entry_id.endswith(":received")
            or (entry_id.startswith("corridor:filters:") and entry_id.endswith((":principal", ":fee")))):
        return "freight"
    if entry_id.startswith("polar_procurement:repair:"):
        return "repair"
    if entry_id.startswith("ceres:services:"):
        return "maintenance"
    if entry_id.startswith("ceres:survey:") and entry_id.endswith(":commissioning_survey"):
        return "survey"
    return "other_out"


def _fact(label, amount, unit="₡"):
    return {"label": label, "amount": amount, "unit": unit}


def _scopes(s):
    loc = s.current_location
    planet = loc.get("planet")
    if s.phase != "playing" or not s.economic_ledger:
        return []
    scopes = []
    m = s.solar_exchange
    # All books below are local; remapping an arbitrary query parameter to
    # accounts would expose the campaign's private positions.
    if regional_work.enabled(s, planet):
        order = s.citylife[regional_work.KEY]["live"].get(planet)
        scopes.append((
            "regional_work", "Фонд дополнительных смен",
            [(regional_work.account(planet, "fund"), "Остаток сметы"),
             (regional_work.account(planet, "escrow"), "Под размещённые заказы")],
            [_fact("Заказанные смены до приёмки", sum(order["slots"].values()) if order else 0, "смен")],
        ))
    if (planet == "Луна" and loc.get("city") == "Южнополярная колония"
            and polar_procurement.KEY in s.citylife):
        facts = []
        sponsor = charter_budget.public_sponsors(s)
        if sponsor is not None:
            facts += [_fact("Просрочка дополнительных взносов к получению", sponsor["arrears"])]
        if w := s.citylife.get(lunar_filters.KEY):
            facts += [_fact("Годные модули в местном резерве", w["stock"], "шт.")]
        scopes.append((
            "polar_charter", "Целевые счета хартии L-01",
            [(polar_procurement.FREIGHT, "Целевой фрахт"),
             (polar_procurement.MAINTENANCE, "Целевой ремонт")], facts,
        ))
        if extra := s.citylife.get(market_network.KEY):
            scopes.append((
                "polar_supply", "Совместная товарная смета пяти подписантов",
                [(market_network.BUYER, "Остаток сметы"),
                 (market_network.ESCROW, "Под размещённую поставку")],
                [_fact("Заказанные модули до приёмки", (extra["order"] or {}).get("quantity", 0), "шт.")],
            ))
    if (m and m["active"] and water.SETTLEMENT in m and planet == m["ports"]["mars"]["planet"]
            and loc.get("city") == m["ports"]["mars"]["city"]):
        scopes.append(("white_garden_water", "Водная служба Белого Сада",
                       [(water.SOURCE, "Касса оплаченных тепличных услуг")], []))
    if (m and m["active"] and planet == m["ports"]["belt"]["planet"]
            and loc.get("city") == m["ports"]["belt"]["city"]
            and (t := ceres_treasury.state(m))):
        mr = m[mineral_market.KEY]
        facts = []
        if t["next_dues"] is not None:
            facts.append(_fact("Руда на складе узла (не имущество фонда)", m["stock"]["belt_ore"] + mr["ore"], "партий"))
        scopes.append((
            "industrial_charter", "Уставный фонд промышленного узла Цереры",
            [(ceres_treasury.FUND, "Касса фонда")], facts,
        ))
    return [item for item in scopes if all(key in s.economic_ledger["accounts"] for key, _ in item[2])]


def available(s):
    return bool(_scopes(s))


def view(s, now):
    """Replay disclosed flows once, on demand. Projection has no save data."""
    scopes = _scopes(s)
    loc = s.current_location
    if not scopes:
        return {"place": loc.get("city"), "window_days": WINDOW, "books": []}
    j = s.economic_ledger
    titles = ceres_title.Register(s.solar_exchange) if any(x[0] == "industrial_charter" for x in scopes) else None
    group_for = {}
    for name, _, accounts, _ in scopes:
        for key, _ in accounts:
            if key in group_for:
                raise ValueError("Cash account included in two public statements")
            group_for[key] = name
    replay = {key: j["accounts"][key]["opening"] for key in group_for}
    sums = {name: {"in": defaultdict(int), "out": defaultdict(int),
                   "last_in": 0, "last_out": 0, "internal": 0, "cross_in": 0, "cross_out": 0} for name, _, _, _ in scopes}
    treasury = ceres_treasury.state(s.solar_exchange) if titles is not None else None
    royalty_rate = treasury["cfg"]["royalty_pct"] if treasury is not None else 0
    verified_royalty = 0
    royalty_mismatch = False
    lunar = any(k == "polar_charter" for k, *_ in scopes)
    freight = {}
    for key, row in j["entries"].items():
        if lunar and key.startswith(l01_freight_accounts.PREFIX):
            freight[key] = row
        if titles is not None:
            titles.include(key, row)
            if key.endswith(":royalty") and row["payee"] == ceres_treasury.FUND and not row.get("payee_external"):
                ref = row["reference"]
                accepted = j["entries"].get(ref + ":accepted")
                if (key == ref + ":royalty" and accepted and not row.get("payer_external")
                        and not accepted.get("payee_external") and not accepted.get("payer_external")
                        and not row.get("imported") and not accepted.get("imported")
                        and accepted["reference"] == ref and accepted["payer"] == mineral_market.ESCROW
                        and accepted["payee"] == row["payer"]
                        and accepted["minute"] == row["minute"]
                        and row["amount"] == accepted["amount"] * royalty_rate // 100):
                    verified_royalty += row["amount"]
                else:
                    royalty_mismatch = True
        payer = None if row.get("payer_external") else group_for.get(row["payer"])
        payee = None if row.get("payee_external") else group_for.get(row["payee"])
        if not (payer or payee):
            continue
        amount = row["amount"]
        if payer:
            replay[row["payer"]] -= amount
        if payee:
            replay[row["payee"]] += amount
        if payer == payee:
            sums[payer]["internal"] += amount
            continue
        if payer and payee:
            sums[payer]["cross_out"] += amount
            sums[payee]["cross_in"] += amount
            continue
        current = now - WINDOW * DAY < row["minute"] <= now
        if payer:
            sums[payer]["out"][_kind(key, "out")] += amount
            if current:
                sums[payer]["last_out"] += amount
        if payee:
            sums[payee]["in"][_kind(key, "in")] += amount
            if current:
                sums[payee]["last_in"] += amount
    books = []
    for name, title, accounts, facts in scopes:
        rows = [{"label": label, "initial": j["accounts"][key]["opening"],
                 "cash": j["accounts"][key]["balance"], "basis": j["accounts"][key]["basis"]}
                for key, label in accounts]
        fact = sums[name]
        start = sum(row["initial"] for row in rows)
        cash = sum(row["cash"] for row in rows)
        received = sum(fact["in"].values())
        paid = sum(fact["out"].values())
        books.append({
            "id": name, "title": title,
            "opening": start, "received": received, "paid": paid, "cash": cash,
            "balanced": cash == start + received - paid + fact["cross_in"] - fact["cross_out"]
                        and all(replay[key] == j["accounts"][key]["balance"] for key, _ in accounts),
            "internal_moves": fact["internal"],
            **({"interprogram": {"received": fact["cross_in"], "paid": fact["cross_out"]}}
               if fact["cross_in"] or fact["cross_out"] else {}),
            "recent": {"received": fact["last_in"], "paid": fact["last_out"]},
            "receipt_types": [_fact(label, fact["in"][key]) for key, label in EARNS.items() if fact["in"].get(key)],
            "payment_types": [_fact(label, fact["out"][key]) for key, label in SPENDS.items() if fact["out"].get(key)],
            "accounts": rows, "separate_facts": facts,
        })
        if name == "white_garden_water":
            result = books[-1]
            proved = result["balanced"] and all(water.check(s, s.solar_exchange, solar_exchange.ESCROW).values())
            position = water.statement(s, s.solar_exchange) if proved else None
            result["utility_reconciled"] = proved
            if position is not None:
                result["utility_position"] = position
                result["separate_facts"].extend([
                    _fact("Остаток выручки после расходов, до перечисления под груз", position["net"]),
                    _fact("Защищённый минимум работы водной службы", position["minimum"]),
                    _fact("В резерве под ещё не принятые узлы", position["pending"]),
                    _fact("Списано под принятые узлы", position["disbursed"]),
                    _fact("Предел по выручке после обязательного резерва", position["budget_limit"]),
                    _fact("Предельное число узлов с учётом склада и лимита договора", position["compatible_unbooked"], "шт."),
                    _fact("Предел участия после проверки склада, не обещание закупки", position["available"]),
                ])
        if name == "industrial_charter":
            position = ceres_fiscal.liquidity(treasury, cash)
            # Even aggregate operator arrears can reveal a single private
            # debtor by comparing successive statements against public titles.
            position["operator_receivables"] = "outside_public_scope"
            position["cash_reconciled"] = books[-1]["balanced"]
            position["royalty_reconciled"] = not royalty_mismatch and verified_royalty == treasury["royalties"]
            if not position["cash_reconciled"]:
                for key in ("cash_after_payable", "maintenance_shortfall", "survey_capacity", "civic_capacity"):
                    position[key] = None
            if (w := treasury.get(ceres_royalty_works.KEY)) is not None:
                position["civic"] = (ceres_fiscal.civic_preview(treasury, w, position["civic_capacity"])
                                     if position["cash_reconciled"] and position["royalty_reconciled"]
                                     and 0 <= w["cleared"] <= treasury["royalties"] else None)
            books[-1]["fiscal_position"] = position
        if name == "polar_supply" and (debt := market_network.loan_due(s.citylife[market_network.KEY])):
            books[-1]["separate_facts"] += [
                _fact("Непогашенная ссуда перевозчика под бронь (не долг сметы)", debt["principal"]),
                _fact("Комиссия перевозчика к приёмке (в пределах накладной)", debt["fee"]),
                _fact("Приёмка по графику, день кампании", debt["days"], "дн."),
            ]
            books[-1]["contract_credit"] = debt
    report = {"place": loc.get("city"), "window_days": WINDOW, "books": books}
    if any("interprogram" in b for b in books):
        report["combined"] = {k: sum(b[k] for b in books) for k in ("opening", "received", "paid", "cash")}
        report["combined"]["balanced"] = all(b["balanced"] for b in books) and (
            report["combined"]["opening"] + report["combined"]["received"] - report["combined"]["paid"]
            == report["combined"]["cash"])
    if lunar:
        source = next((b for b in books if b["id"] == "polar_supply"), None)
        bases = [b for b in books if b["id"] in {"polar_charter", "polar_supply"}]
        report["freight_contracts"] = (l01_freight_accounts.report(s, freight, source["paid"] if source else 0)
                                       if all(b["balanced"] for b in bases) else {"verified": False})
        if mandates := lunar_fiscal.statement(s):
            report["national_appropriations"] = mandates
    if titles is not None:
        report["concessions"] = titles.rows()
    return report


def route(e, action):
    # Reading is deliberately neither a paid action nor a source of invented
    # assets from the narrator. The UI and both text APIs use the same book.
    if action.lower().rstrip(".!?") not in ("публичные бюджеты", "читать публичные бюджеты",
                                            "читаю публичные бюджеты"):
        return None
    report = view(e.state, e._campaign_minute())
    rows = report["books"]
    lines = ["Это отдельные программы, не капитал всего региона."] if rows else []
    for b in rows:
        label = "сверено" if b["balanced"] else "остаток расходится с проводками"
        lines.append(f"{b['title']}: {b['opening']} ₡ на старте, получено {b['received']} ₡, "
                     f"оплачено {b['paid']} ₡, остаток {b['cash']} ₡ ({label}).")
        if position := b.get("utility_position"):
            lines.append(f"Из оплаты теплиц ушло на насосы и смены: {position['paid']} ₡. "
                         f"Под узлы в пути удержано {position['pending']} ₡; "
                         f"по принятому грузу перечислено {position['disbursed']} ₡. "
                         f"Текущий предел участия {position['available']} ₡, не утверждённая закупка.")
        elif b.get("utility_reconciled") is False:
            lines.append("Доступные суммы водной службы не публикуются до сверки услуг и грузов.")
        if pos := b.get("fiscal_position"):
            lines.append(f"Просрочено по содержанию: {pos['service_payable']} ₡. "
                         "Неоплаченные сборы операторов в кассу не входят; суммы закрыты.")
            if pos["survey_capacity"] is not None:
                lines.append(f"После содержания и резерва доступно до {pos['survey_capacity']} ₡ "
                             "на разведку. Это предел, а не утверждённый платёж.")
            else:
                lines.append("Доступные к расходованию суммы скрыты до сверки кассы.")
        if debt := b.get("contract_credit"):
            lines.append(f"Ссуда перевозчика под бронь накладной: тело {debt['principal']} ₡, "
                         f"комиссия {debt['fee']} ₡ к приёмке. Это не дополнительный долг сметы.")
        if (flow := b.get("interprogram")) is not None:
            lines.append(f"Переводы между программами: +{flow['received']} / −{flow['paid']} ₡. "
                         "Не новые доходы или выплаты из совокупной сметы.")
    if report.get("national_appropriations"):
        lines.append("Пять земных подписантов: отдельные сметы L-01, не общий капитал государств.")
        for row in report["national_appropriations"]:
            for p in row["programmes"]:
                label = f"{row['actor']} · {p['label']}"
                lines.append(f"{label}: перечислено {p['paid']} ₡, просрочка {p['overdue']} ₡."
                             if p["verified"] else f"{label}: проводки не сверены.")
    if freight := report.get("freight_contracts"):
        if freight["verified"]:
            lines.append(f"Приёмка рейсов L-01: оплачено {freight['gross']} ₡ по двум контурам. "
                         "Бронь и возвращённый резерв не входят в оплату.")
            if extra := freight["additional"]:
                lines.append(f"По дополнительным партиям в оплате {extra['gross']} ₡; "
                             f"погашено ссуды {extra['principal']} ₡, комиссия {extra['interest']} ₡. "
                             f"После кредита по накладным осталось {extra['cash_after_credit']} ₡ до учёта работ и модулей.")
        else:
            lines.append("Расчёты по рейсам L-01 не сверены; разбивка не опубликована.")
    for r in report.get("concessions", []):
        deal = r["last_transfer"]
        if deal:
            lines.append(f"Концессия «{r['name']}»: последнее переоформление за {deal['price']} ₡, "
                         "просрочка закрыта. Это цена сделки, не оценка руды.")
    return {"narrative": "\n".join(lines) if lines else "Здесь публичная выписка не опубликована.",
            "game_state": e._get_client_state()}
