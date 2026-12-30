"""Original-currency cash balances, including legacy single-currency accounts."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext


MONEY_STEP = Decimal("0.00000001")


def amount(value):
    with localcontext() as context:
        context.prec = 50
        return float(value.quantize(MONEY_STEP, rounding=ROUND_HALF_UP))


def trade_cash_change(row):
    """Signed cash flow in trade currency. Unknown fees stay unknown."""
    fee, gross, action = row.get("fee"), row.get("gross_amount"), row["action"]
    if fee is None or gross is None or action not in {"buy", "sell"}:
        return None
    movement = Decimal(str(gross))
    if action == "buy":
        movement = -movement
    return amount(movement - Decimal(str(fee)))


def balances(account):
    if "cash_balances" in account:
        return dict(account["cash_balances"])
    return {account.get("cash_currency", "CNY"): account["cash"]} if account.get("cash") is not None else {}


def mode(account):
    return account.get("cash_mode", "manual" if balances(account) else "auto")


def normalize_balances(value, *, label="库存现金"):
    if not isinstance(value, dict) or not value or not set(value) <= {"CNY", "HKD", "USD", "KRW"}:
        raise ValueError(f"请选择人民币、港币、美元、韩元中的至少一种{label}币种")
    result = {}
    for currency, raw in value.items():
        try:
            number = Decimal(str(raw))
        except InvalidOperation:
            raise ValueError(f"{currency} {label}须为有效金额") from None
        if not number.is_finite() or not 0 <= number <= 10**12:
            raise ValueError(f"{currency} {label}须在 0 到 1 万亿之间")
        if number != number.quantize(Decimal("0.01")):
            raise ValueError(f"{currency} {label}最多保留两位小数")
        result[currency] = float(number)
    return result


def settle_sale(account, trade):
    """Post actual sale proceeds, or just their delta on fee completion."""
    if mode(account) == "manual" and trade["origin"] == "adjust" and trade["action"] == "sell":
        _post_cash(account, trade)


def settle_buy(account, trade):
    """An opening or additional purchase can draw on margin."""
    if mode(account) == "manual" and trade["origin"] in {"opening", "adjust"} and trade["action"] == "buy":
        _post_cash(account, trade)


def _post_cash(account, trade):
    movement = trade_cash_change(trade)
    if movement is None:
        trade["cash_posted"] = None
        return
    currency = trade["currency"]
    posted = Decimal(str(trade.get("cash_posted") or 0))
    change = Decimal(str(movement)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    amounts = balances(account)
    amounts[currency] = Decimal(str(amounts.get(currency, 0))) + change - posted
    if trade["action"] == "buy":
        # Purchases can take manual balances negative. Preserve the original margin policy.
        amounts = {key: float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
                   for key, value in amounts.items()}
    else:
        amounts = normalize_balances(amounts)
    if "cash_balances" not in account and len(amounts) == 1:
        account["cash"] = amounts[currency]
    else:
        account["cash_balances"] = amounts
        account.pop("cash", None)
        account.pop("cash_currency", None)
    trade["cash_posted"] = float(change)
