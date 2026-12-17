"""Replay and reconcile the managed part of a campaign without modifying it."""
from . import ceres_company_accounts, charter_budget as charter, economic_scale as econ, economic_ledger as ledger, local_payroll, lunar_filters, lunar_recovery, market_network, opening_flight, polar_procurement, ration_finance, regional_work, solar_exchange


def inspect(state):
    accuracy = {}
    balances = {}
    j = state.economic_ledger
    if j:
        try:
            accuracy["cash_replayed"] = ledger.reconcile(j)
        except (TypeError, ValueError, KeyError):
            accuracy["cash_replayed"] = False
        balances = {name: {k: row[k] for k in ("opening", "balance", "basis")}
                    for name, row in j["accounts"].items()}
    o = state.orbit
    if o:
        accuracy["tokyo_stock"] = o["stock"] == 12 + o["delivered"] + o["imports"] - o["used"] - o["sold"]
        retail = o.get("retail",{})
        if retail:
            accuracy["tokyo_ration_packs"] = econ.shelf_balanced(o["sold"],retail.get("sold_packs",0),retail.get("loose",0),econ.size(retail))
        order = o["contract"] or {}
        accuracy["tokyo_cargo"] = o["made"] == o["delivered"] + o.get("cancelled", 0) + order.get("qty", 0)
        if ration_finance.active(state):
            accuracy["tokyo_escrow"] = ledger.balance(j, ration_finance.ESCROW) == (
                order.get("payment", 0) if order.get("escrowed") else 0)
    w = state.citylife.get(lunar_filters.KEY)
    if w:
        accuracy["lunar_stock"] = w["initial"] + w["received"] + w["remanufactured"] == w["issued"] + w["stock"]
    p = state.citylife.get(polar_procurement.KEY)
    if p:
        accuracy["workshop_cash"] = ledger.balance(j, polar_procurement.WORKSHOP) == sum(
            r["cost"] for r in p["repair_orders"].values()) - lunar_recovery.paid(state.solar_exchange or {})
    sponsor_totals = charter.public_sponsors(state)
    if sponsor_totals is not None:
        prefix = f"{charter.KEY}:sponsor:"
        calls = {key: row for key, row in state.citylife[charter.KEY]["calls"].items()
                 if key.startswith(prefix)}
        posts = {key: row for key, row in j["entries"].items() if key.startswith(prefix)}
        assessed = sum(row["amount"] for row in calls.values())
        paid = sum(row["paid"] for row in calls.values())
        accuracy["l01_sponsor_funding"] = (
            sponsor_totals == {"assessed": assessed, "paid": paid, "arrears": assessed - paid}
            and set(posts) == {key for key, row in calls.items() if row["paid"]}
            and all(row["amount"] == calls[key]["paid"] and row["payee"] == polar_procurement.MAINTENANCE
                    and row["reference"] == charter.SPONSOR_REF
                    and row["payer"] == charter.sponsor_account(key.split(":")[2])
                    for key, row in posts.items())
        )
    m = state.citylife.get(market_network.KEY)
    if m:
        accuracy["calloff_credit"] = market_network.credit_reconciles(state, m)
        order = m["order"]
        accuracy["calloff_escrow"] = ledger.balance(j, market_network.ESCROW) == (order["total"] if order else 0)
        accuracy["module_custody"] = (
            m["initial_modules"] + m["produced"] == m["available_modules"] + m["received"] + m["in_transit"]
            and m["initial_cores"] == m["cores"] + m["produced"])
        accuracy["capacity"] = all(0 <= row["filter_points"] + row["food_points"] + row.get("nutrient_points",0) <= row["capacity"]
                                   for row in m["reports"])
    accuracy.update(local_payroll.audit(state))
    accuracy.update(local_payroll.audit_assignments(state))
    accuracy.update(opening_flight.audit(state))
    accuracy.update(regional_work.check(state))
    accuracy.update(solar_exchange.check(state))
    if venture := ceres_company_accounts.statement(state, audit=True):
        accuracy["ceres_company_statement"] = venture["verified"]
    return {"covered": bool(accuracy), "balanced": bool(accuracy) and all(accuracy.values()),
            "checks": accuracy, "entries": len(j.get("entries", {})), "accounts": balances}
