"""Original-currency cash balances, including legacy single-currency accounts."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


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
    """Post an actual sale to manual cash, or just its delta on fee completion."""
    from .portfolio_trades import trade_details

    if mode(account) != "manual" or trade["origin"] != "adjust" or trade["action"] != "sell":
        return
    # The estimate already releases the sold cost plus realized P&L in auto mode.
    movement = trade_details(trade)["cash_change"]
    if movement is None:
        trade["cash_posted"] = None  # Legacy submission without an explicit selling fee.
        return
    currency = trade["currency"]
    posted = Decimal(str(trade.get("cash_posted") or 0))
    proceeds = Decimal(str(movement)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    amounts = balances(account)
    amounts[currency] = Decimal(str(amounts.get(currency, 0))) + proceeds - posted
    amounts = normalize_balances(amounts)
    if "cash_balances" not in account and len(amounts) == 1:
        account["cash"] = amounts[currency]
    else:
        account["cash_balances"] = amounts
        account.pop("cash", None)
        account.pop("cash_currency", None)
    trade["cash_posted"] = float(proceeds)


def settle_buy(account, trade):
    """Post an actual purchase to manual cash, mirroring settle_sale."""
    from .portfolio_trades import trade_details

    if mode(account) != "manual" or trade["origin"] not in {"opening", "adjust"} or trade["action"] != "buy":
        return
    movement = trade_details(trade)["cash_change"]
    if movement is None:
        trade["cash_posted"] = None  # Legacy submission without an explicit buying fee.
        return
    currency = trade["currency"]
    posted = Decimal(str(trade.get("cash_posted") or 0))
    outflow = Decimal(str(movement)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    amounts = balances(account)
    amounts[currency] = Decimal(str(amounts.get(currency, 0))) + outflow - posted
    # A purchase may take manual cash negative (margin); keep two decimals
    # instead of normalize_balances, which rejects negative manual input.
    amounts = {key: float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
               for key, value in amounts.items()}
    if "cash_balances" not in account and len(amounts) == 1:
        account["cash"] = amounts[currency]
    else:
        account["cash_balances"] = amounts
        account.pop("cash", None)
        account.pop("cash_currency", None)
    trade["cash_posted"] = float(outflow)
