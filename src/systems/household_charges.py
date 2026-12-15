"""Cash-book boundary for household grocery payments and emergency service.

A billed expense can remain unpaid. Households' background jobs and other
expenses are still outside the managed cash book. Book only the cash that
actually crosses that boundary; do not cash out a credit against itself.
"""
from . import economic_ledger as ledger, market_network as market, polar_procurement, ration_finance as ration

CLINIC = "L01:emergency_service_receipts"


def install(state):
    j = ledger.book(state)
    ledger.open_account(j, CLINIC, 0, "Поступления местным службам за аварийное обслуживание, не выручка всей колонии.")


def collect(state, zone, resident, home, kind, due, cash, block, day):
    records = home.setdefault("service_debts", {})
    rec = records.get(kind, {"principal": 0, "since": day})
    invoice = due + rec["principal"]
    paid = min(invoice, max(0, cash))
    recipient, reason = {
        "food": (ration.KITCHEN, "Оплата выданных рационов"),
        "filters": (CLINIC, "Оплата аварийного обслуживания"),
        "maintenance": (polar_procurement.MAINTENANCE, "Целевой взнос по фактически полученному обслуживанию"),
    }[kind]
    if paid:
        wallet = {"credits": cash}
        ledger.transfer(state.economic_ledger, f"household:{zone}:{resident}:{kind}:{block}",
                        f"{zone}:household:{resident}", recipient, paid, market.minute(day),
                        reason,
                        f"{zone}:{kind}:since:{rec['since']}", wallet=wallet)
    if invoice > paid:
        records[kind] = {"principal": invoice - paid, "since": rec["since"]}
    else:
        records.pop(kind, None)
    return paid, invoice - paid
