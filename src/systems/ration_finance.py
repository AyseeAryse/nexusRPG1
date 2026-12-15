"""Funding for the existing district food circuit, separate from physical lots."""
from . import economic_ledger as ledger

KEY = "tokyo_ration_finance"
KITCHEN = "Tokyo:district_kitchen_operating"
ESCROW = "Tokyo:ration_contract_escrow"
SPONSOR = "Tokyo:contractor_recovery_fund"
WORK = "Tokyo:ration_operations_receipts"
PRODUCER = "Tokyo:ration_material_receipts"
IMPORTER = "Tokyo:ration_import_receipts"
REPLACEMENT = "Tokyo:replacement_meal_receipts"


def install(s, cfg):
    if not cfg or s.orbit.get(KEY):
        return
    j = ledger.book(s)
    if KITCHEN not in j["accounts"]:
        for account, amount, basis in (
            (KITCHEN, cfg["kitchen_opening"], "Тестовая начальная смета районной столовой, не выручка города."),
            (ESCROW, 0, "Расчёты по предстоящим приёмкам из средств столовой."),
            (SPONSOR, cfg["sponsor_opening"], "Конечный тестовый фонд восстановления участков, не эмиссия."),
            (WORK, 0, "Поступления службам участков за переключение и обработку."),
            (PRODUCER, 0, "Средства за ингредиенты и упаковку."),
            (IMPORTER, 0, "Поступления внешнему поставщику за принятый импорт."),
            (REPLACEMENT, 0, "Поступления продавцам замещающих рационов от домохозяйств."),
        ):
            ledger.open_account(j, account, amount, basis)
        for group in s.orbit["groups"]:
            ledger.open_account(j, account_for(group), group["budget"],
                                "Остаток местного участка на дату подключения, не весь капитал фракции.")
    s.orbit[KEY] = {"replacement_target_lots": cfg["replacement_target_lots"]}
    for g in s.orbit["groups"]:
        g["budget"] = balance(s, account_for(g))


def active(s):
    return bool(s.orbit and s.orbit.get(KEY))


def account_for(group):
    return f"Tokyo:ration_contractor:{group['id']}"


def balance(s, account):
    return ledger.balance(s.economic_ledger, account)


def receipt(s, phase, sequence, source, destination, amount, minute, reason, reference=None, wallet=None):
    if amount:
        return ledger.transfer(s.economic_ledger, f"{KEY}:{phase}:{sequence}", source, destination,
                               amount, minute, reason, reference or f"Tokyo:rations:{sequence}", wallet=wallet)


def restart(s, g, period, minute):
    """Never overwrite a contractor's residual cash or create it from a formula."""
    account = account_for(g)
    target = s.orbit[KEY]["replacement_target_lots"] * s.orbit["unit"]
    short = max(0, target - balance(s, account))
    if short > balance(s, SPONSOR):
        return False
    receipt(s, "restart", f"{period}:{g['id']}", SPONSOR, account, short, minute,
            "Целевой взнос на открытие местного участка")
    g["budget"] = balance(s, account)
    return True


def replacement(s, home, row_id, minute, due, headroom):
    """Collect actually payable cash. Remember the rest separately from wallet debt."""
    if not active(s):
        return 0, 0
    due += home.get("meal_arrears", 0)
    paid = min(due, max(0, headroom))
    if paid:
        wallet = {"credits": headroom}
        receipt(s, "household", row_id, f"Tokyo:household:{row_id.split(':')[-1]}", REPLACEMENT,
                paid, minute, "Замещающее питание при недопоставке", wallet=wallet)
    return paid, due - paid
