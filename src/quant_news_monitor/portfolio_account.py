from __future__ import annotations

import math
from datetime import timedelta
from zoneinfo import ZoneInfo

from .market_sessions import CalendarUnavailable, MARKETS, SessionCalendar
from .models import utc_now
from .portfolio_alerts import _time as quote_time_utc
from .portfolio_alerts import conversion_current, quote_usable
from .portfolio_dividends import summarize, position_reduction
from .portfolio_trades import summarize as summarize_trades
from . import portfolio_cash


_CALENDAR = SessionCalendar()
_REFERENCE_AGE = timedelta(minutes=20)


def _latest_quote_session(market, day, now):
    try:
        session = _CALENDAR.session(market, day)
        return session if session and now >= session.open else _CALENDAR.previous(market, day)
    except CalendarUnavailable:
        return None


def _fx_reference_start(now):
    # FX references may remain at Friday's close while markets are shut over the weekend.
    local = now.astimezone(ZoneInfo("America/New_York"))
    if local.weekday() >= 5 or (local.weekday() == 4 and local.hour >= 17):
        try:
            return _CALENDAR.last_completed("US", now).close - _REFERENCE_AGE
        except CalendarUnavailable:
            pass
    return now - _REFERENCE_AGE


def amount(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def recorded_assets(account, convert):
    """Explicitly opted-in statement values, separate from market quote positions."""
    rows = []
    stamp = (account.get("source_import", {}).get("screenshot") or {}).get("as_of")
    remaining_receivable = amount(account.get("receivable_balances", {}).get("CNY")) or 0
    for kind, source in (("receivable", account.get("receivable_positions") or []),
                         ("unresolved", account.get("unresolved_positions") or [])):
        for index, item in enumerate(source):
            value, quantity, cost = (amount(item.get(key)) for key in ("market_value_cny", "quantity", "displayed_cost"))
            date = item.get("as_of") or stamp
            included = bool(item.get("include_in_market_value") is True and date
                            and value is not None and value >= 0 and convert(value) is not None)
            if kind == "receivable":
                included = included and value <= remaining_receivable
                if included:
                    remaining_receivable -= value
            cost_value = quantity * cost if quantity is not None and quantity >= 0 and cost is not None and cost >= 0 else None
            pnl = value - cost_value if included and cost_value is not None else None
            rows.append({
                "id": f"{kind}:{index}", "record_type": kind, "name": item.get("name", ""),
                "symbol": item.get("symbol") if kind == "receivable" else None,
                "broker_code": item.get("broker_code", ""), "market": item.get("market", ""),
                "quantity": quantity, "average_cost": cost, "reference_value": value, "currency": "CNY", "as_of": date,
                "included_in_market_value": included, "valuation_current": False,
                "market_value_base": convert(value) if included else None,
                "cost_value_base": convert(cost_value) if included else None,
                "pnl_base": convert(pnl), "cost_value_cny": cost_value if included else None, "pnl_cny": pnl,
            })
    return rows


def session_trades(account, now, *, sessions=None):
    """Only executions that changed this book during its latest exchange session."""
    if not account.get("trades"):
        return {}
    from .portfolio_daily import _trades
    if sessions is None:
        sessions = {}
    groups = {}
    for trade in _trades(account):
        market = trade["market"]
        calendar = "CN" if market == "FUND" else market
        if calendar not in MARKETS:
            continue
        if calendar not in sessions:
            day = now.astimezone(ZoneInfo(MARKETS[calendar]["timezone"])).date()
            sessions[calendar] = _latest_quote_session(calendar, day, now)
        session = sessions[calendar]
        if session and trade["trade_date"] == session.date.isoformat():
            key = market, trade["symbol"]
            groups.setdefault(key, (session, []))[1].append(trade)
    return groups


def session_exits(account, now):
    """Keep the same exit baselines in the quote worker and the shared book."""
    return {key: fills[-1] for key, (_, fills) in session_trades(account, now).items()
            if fills[-1].get("closed")}


def _trade_day_pnl(row, trades, session, quote, now):
    """Reconstruct yesterday's units. Closed lots need no post-sale mark."""
    if any(t.get("fee") is None or t["currency"] != row["currency"] for t in trades):
        return None
    buys = [t for t in trades if t["action"] == "buy"]
    sells = [t for t in trades if t["action"] == "sell"]
    units = row["quantity"]
    start = round(units + sum(t["quantity"] for t in sells) - sum(t["quantity"] for t in buys), 6)
    if start < 0:
        return None
    repo = row["symbol"] == "204007.SS"
    regular = row["market"] == "US" and quote.get("regular_quote_time")
    stamp = quote_time_utc(regular or quote.get("quote_time"))
    previous = 100 if repo else amount(quote.get("regular_previous_close" if regular else "previous_close"))
    price = 100 if repo else amount(quote.get("regular_price" if regular else "price"))
    if not repo and (start or units):
        if (not stamp or not session.open <= stamp <= now + timedelta(minutes=5)
                or stamp.astimezone(ZoneInfo(MARKETS[session.market]["timezone"])).date() != session.date
                or quote.get("currency") not in (None, row["currency"])
                or quote.get("error") or quote.get("status") in {"error", "waiting"}
                # A stale extended-hours quote (e.g. overnight price a few
                # minutes old) must not reject reconstruction from the
                # verified regular close; only a stale quote without
                # regular-session fields is unusable here.
                or (quote.get("status") == "stale" and not regular)
                or (row["market"] == "US" and not regular and quote.get("quote_session") in {"pre","post","overnight"})
                or (start and (not previous or previous <= 0))
                or (units and (not price or price <= 0 or row["daily_pnl_base"] is None))):
            return None
    sold = sum(t["gross_amount"] for t in sells)
    basis = start * (previous or 0) + sum(t["gross_amount"] for t in buys)
    fees = sum(t["fee"] + t.get("extra_buy_fee", 0) for t in trades)
    return round(units * (price or 0) + sold - basis - fees, 8), basis


def apply_account(result, snapshot, account, *, now=None):
    """Add display-unit amounts without reinterpreting stored costs or legacy CNY fields."""
    rates = {**(snapshot.get("fx_rates") or {}), "CNY": 1}
    base = account.get("base_currency", "CNY")
    now = now or utc_now()
    denominator = amount(rates.get(base))
    def convert(value, currency="CNY"):
        number, rate = amount(value), amount(rates.get(currency))
        if number is not None and (currency == base or number == 0):
            return number
        return number * rate / denominator if number is not None and rate and denominator and rate > 0 and denominator > 0 else None
    summary = result["summary"]
    # Keep acquisition cash flows intact while showing the dividend-adjusted cost.
    cost_reductions = []
    for row in result["positions"]:
        stored = next((p for p in account.get("positions", []) if
                       (p["market"], p["symbol"]) == (row["market"], row["symbol"])), row)
        reduction = float(position_reduction(stored, account.get("dividends", [])))
        row["dividend_cost_reduction"] = reduction
        if not reduction:
            continue
        currency = row.get("currency", "CNY")
        row["acquisition_average_cost"] = row["average_cost"]
        row["average_cost"] -= reduction / row["quantity"]
        row["cost_value"] -= reduction
        if row.get("pnl") is not None:
            row["pnl"] += reduction
        row["pnl_pct"] = row["pnl"] / row["cost_value"] * 100 if row.get("pnl") is not None and row["cost_value"] > 0 else None
        rate = amount(rates.get(currency))
        for field in ("cost_value", "pnl"):
            row[field + "_cny"] = row[field] * rate if row.get(field) is not None and rate else None
        cost_reductions.append((reduction, currency))
    if cost_reductions:
        for field in ("total_cost_cny", "priced_cost_cny", "total_pnl_cny"):
            key = "cost_value_cny" if field != "total_pnl_cny" else "pnl_cny"
            values = [r[key] for r in result["positions"] if r.get(key) is not None and
                      (field != "priced_cost_cny" or r.get("pnl_cny") is not None)]
            summary[field] = sum(values) if values else None
    source_current = snapshot.get("status") not in {"stale", "error", "waiting"} and not snapshot.get("restored_from_cache")
    sessions = {}
    daily_times = []
    daily_periods = {}
    fx_reference_count = 0
    fx_reference_since = None

    def daily_fx_usable(currency, current):
        nonlocal fx_reference_since
        if current:
            return True
        if fx_reference_since is None:
            fx_reference_since = _fx_reference_start(now)
        return conversion_current(snapshot, currency, base, now, reference_since=fx_reference_since)

    delayed_count = prior_session_count = 0
    from .us_sessions import EXTENDED_SESSIONS, overnight_period, session_at, us_scheduled_periods
    us_rows = [r for r in result["positions"] if r.get("market") == "US"]
    us_market_session = us_last_session = None
    # A cold portfolio has no closing basis yet. Do not block its first
    # snapshot on loading the exchange calendar for an empty estimate.
    if source_current and any(r.get("quote_time") or r.get("regular_quote_time") for r in us_rows):
        us_day = now.astimezone(ZoneInfo("America/New_York")).date()
        sessions["US"] = _latest_quote_session("US", us_day, now)
        session = sessions["US"]
        if session and session.open <= now < session.close:
            us_market_session = "regular"
        else:
            us_periods = us_scheduled_periods(now)
            night_window = overnight_period(now.timestamp())
            if night_window:
                us_periods["overnight"] = night_window
            us_market_session = session_at(us_periods, now.timestamp())
            if us_market_session != "regular":
                us_last_session = session
    in_us_regular = us_market_session == "regular"
    ext_times = []
    ext_fx_reference_count = 0

    for row in result["positions"]:
        row["extended_pnl"] = None
        row["extended_pnl_base"] = None
        row["extended_pnl_cny"] = None
        row["extended_pnl_pct"] = None
        row["extended_previous_value_base"] = None
        row["extended_pnl_traded"] = False
        row["extended_pnl_note"] = None
        currency = row.get("currency") or "CNY"
        for key in ("market_value", "cost_value", "pnl", "daily_pnl"):
            row[key + "_base"] = convert(row.get(key), currency)
        quote = {"price": row.get("price"), "status": row.get("quote_status"),
                 "quote_time": row.get("quote_time"), "error": row.get("quote_error"),
                 "nav_date": row.get("nav_date")}
        market = row.get("market", "")
        fx_current = conversion_current(snapshot, currency, base, now)
        row["valuation_current"] = bool(source_current
            and quote_usable(quote, now, fund=market == "FUND", market=market)
            and fx_current)
        if row.get("price_kind") == "repo_principal":
            row["valuation_current"] = fx_current
        if market == "US" and us_market_session is not None and not in_us_regular:
            ext_qty = amount(row.get("quantity"))
            ext_price = amount(row.get("price"))
            ext_reg_price = amount(row.get("regular_price"))
            ext_reg_stamp = quote_time_utc(row.get("regular_quote_time"))
            ext_quote_stamp = quote_time_utc(row.get("quote_time"))
            ext_quote_session = row.get("quote_session")
            ext_fx = daily_fx_usable(currency, fx_current)
            ext_reg_valid = bool(
                us_last_session
                and ext_reg_price and ext_reg_price > 0
                and ext_reg_stamp
                and max(us_last_session.open, us_last_session.close - _REFERENCE_AGE)
                <= ext_reg_stamp <= us_last_session.close + timedelta(minutes=5)
            )
            if not source_current:
                row["extended_pnl_note"] = "行情源未更新，盘前盈亏待确认"
            elif not ext_fx:
                row["extended_pnl_note"] = "汇率未更新，盘前盈亏待确认"
            elif row.get("quote_fetch_error") or row.get("quote_status") in {"error", "waiting"}:
                row["extended_pnl_note"] = "行情源异常，盘前盈亏待更新"
            elif not ext_reg_valid:
                row["extended_pnl_note"] = "缺最近常规收盘基准，盘前盈亏待确认"
            elif not (ext_qty and ext_qty > 0 and ext_price and ext_price > 0
                      and ext_quote_stamp and ext_quote_stamp <= now + timedelta(minutes=1)):
                row["extended_pnl_note"] = "缺有效盘外报价，盘前盈亏待更新"
            elif (ext_quote_session in EXTENDED_SESSIONS
                  and ext_quote_stamp >= ext_reg_stamp
                  and ext_quote_stamp >= us_last_session.close - timedelta(minutes=1)):
                ext_amount = ext_qty * (ext_price - ext_reg_price)
                ext_basis = ext_qty * ext_reg_price
                rate = amount(rates.get(currency))
                row["extended_pnl"] = ext_amount
                row["extended_pnl_cny"] = ext_amount * rate if rate and rate > 0 else None
                row["extended_pnl_base"] = convert(ext_amount, currency)
                row["extended_pnl_pct"] = (ext_price / ext_reg_price - 1) * 100
                row["extended_previous_value_base"] = convert(ext_basis, currency)
                row["extended_pnl_traded"] = True
                ext_times.append(ext_quote_stamp)
                ext_fx_reference_count += not fx_current
            elif (ext_quote_session == "regular"
                  and ext_quote_stamp == ext_reg_stamp
                  and abs(ext_price - ext_reg_price) < 1e-9):
                ext_basis = ext_qty * ext_reg_price
                row["extended_pnl"] = 0.0
                row["extended_pnl_cny"] = 0.0
                row["extended_pnl_base"] = 0.0
                row["extended_pnl_pct"] = 0.0
                row["extended_previous_value_base"] = convert(ext_basis, currency)
                row["extended_pnl_note"] = "尚无盘外成交，按收盘基准计 0"
                ext_fx_reference_count += not fx_current
            else:
                row["extended_pnl_note"] = "盘外报价时间异常，盘前盈亏待确认"
        daily_quote = quote
        row["daily_change_pct"] = row.get("change_pct")
        row["daily_previous_value_base"] = convert((amount(row.get("quantity")) or 0) * (amount(row.get("previous_close")) or 0), currency)
        session = None
        if market == "US":
            has_regular = bool(row.get("regular_quote_time"))
            regular_time = row["regular_quote_time"] if has_regular else row.get("quote_time")
            stamp = quote_time_utc(regular_time)
            regular_price = amount(row.get("regular_price") if has_regular else row.get("price"))
            previous = amount(row.get("regular_previous_close") if has_regular else row.get("previous_close"))
            if stamp and regular_price and regular_price > 0 and previous and previous > 0:
                if market not in sessions:
                    day = now.astimezone(ZoneInfo("America/New_York")).date()
                    sessions[market] = _latest_quote_session(market, day, now)
                session = sessions[market]
            valid = bool(session and max(session.open, min(now, session.close) - _REFERENCE_AGE) <= stamp
                         <= min(now + timedelta(minutes=1), session.close + timedelta(minutes=5))
                         and not (row.get("quote_fetch_error") or (not has_regular and row.get("quote_error")))
                         and (has_regular or row.get("quote_session") not in {"pre", "post", "overnight"}))
            daily_amount = (row["quantity"] * (regular_price - previous)) if valid else None
            row["daily_pnl"] = daily_amount
            rate = amount(rates.get(currency))
            row["daily_pnl_cny"] = daily_amount * rate if daily_amount is not None and rate and rate > 0 else None
            row["daily_pnl_base"] = convert(daily_amount, currency)
            row["daily_change_pct"] = (regular_price / previous - 1) * 100 if valid else None
            row["daily_previous_value_base"] = convert(row["quantity"] * previous, currency) if valid else None
            daily_quote = {"price": regular_price, "quote_time": regular_time,
                           "status": "closed" if valid and now >= session.close else quote["status"],
                           "error": row.get("quote_fetch_error") or (row.get("quote_error") if not has_regular else None)}
            if valid:
                row["daily_pnl_basis"] = "close" if now >= session.close else "live"
                row["daily_pnl_note"] = f"{session.date:%m/%d} 收盘口径" if now >= session.close else None
            elif row.get("quote_fetch_error"):
                row["daily_pnl_note"] = "行情源异常，今日盈亏待更新"
            elif not has_regular and row.get("quote_session") in {"pre", "post", "overnight"}:
                row["daily_pnl_note"] = "只有延长时段报价，缺常规收盘基准"
            elif not stamp:
                row["daily_pnl_note"] = "缺常规时段报价时间，今日盈亏待确认"
            elif not regular_price or regular_price <= 0:
                row["daily_pnl_note"] = "缺常规收盘价，今日盈亏待更新"
            elif not previous or previous <= 0:
                row["daily_pnl_note"] = "缺昨收基准，今日盈亏待更新"
            elif session is None:
                row["daily_pnl_note"] = "交易日历不可用，今日盈亏待确认"
            else:
                row["daily_pnl_note"] = "常规报价不在最近交易时段，今日盈亏待确认"
        if row["daily_pnl_base"] is None:
            if not row.get("daily_pnl_note"):
                if row.get("quote_status") in {"error", "waiting"} or row.get("quote_fetch_error"):
                    row["daily_pnl_note"] = "行情源异常，今日盈亏待更新"
                elif row.get("quote_status") == "stale":
                    row["daily_pnl_note"] = "报价已过期，今日盈亏待更新"
                elif not amount(row.get("previous_close")):
                    row["daily_pnl_note"] = "缺昨收基准，今日盈亏待更新"
                else:
                    row["daily_pnl_note"] = "今日盈亏待确认"
            continue
        daily_fx = daily_fx_usable(currency, fx_current)
        stamp = quote_time_utc(daily_quote["quote_time"])
        zone = ZoneInfo(MARKETS[market]["timezone"]) if market in MARKETS else ZoneInfo("Asia/Shanghai")
        today = now.astimezone(zone).date()
        quote_day = stamp.astimezone(zone).date() if stamp else None
        delayed_reference = False
        if (source_current and daily_fx and daily_quote["status"] == "delayed" and not daily_quote["error"]
                and market in MARKETS and stamp and -timedelta(minutes=1) <= now - stamp <= timedelta(days=7)):
            # An estimate may use a timestamped delayed quote without passing the risk/valuation gate.
            if market not in sessions:
                sessions[market] = _latest_quote_session(market, today, now)
            session = sessions[market]
            if session and quote_day == session.date:
                earliest = max(session.open, min(now, session.close) - _REFERENCE_AGE)
                delayed_reference = stamp >= earliest
        daily_current = source_current and daily_fx and quote_usable(daily_quote, now, fund=market == "FUND", market=market)
        if not daily_current and not delayed_reference:
            row["daily_pnl_base"] = None
            row["daily_pnl_basis"] = None
            row["daily_pnl_note"] = ("汇率未更新，今日盈亏待确认" if source_current and not daily_fx
                                     else "行情源未更新，今日盈亏待确认")
            continue
        if stamp:
            daily_times.append(stamp)
            prior_session_count += quote_day < today
        delayed_count += delayed_reference
        fx_reference_count += not fx_current
        if market in MARKETS:
            if market not in sessions:
                sessions[market] = _latest_quote_session(market, today, now)
            session = sessions[market]
            if session:
                try:
                    previous_session = _CALENDAR.previous(market, session.date)
                    daily_periods[market] = {"market": market, "start": previous_session.close.isoformat(),
                        "end": min(now, session.close).isoformat(), "closed": now >= session.close}
                except CalendarUnavailable:
                    pass
    active = {(r["market"], r["symbol"]): r for r in result["positions"]}
    quotes = {q.get("symbol"): q for q in snapshot.get("quotes", [])}
    closed = []
    for key, (session, fills) in session_trades(account, now, sessions=sessions).items():
        market, symbol = key
        row = active.get(key)
        currency = fills[-1]["currency"]
        if row is None:
            if not fills[-1].get("closed"):
                continue  # Removing a holding is not an execution.
            row = dict(market=market, symbol=symbol, quantity=0, currency=currency)
            closed.append(row)
        quote = quotes.get(symbol, {})
        move = _trade_day_pnl(row, fills, session, quote, now)
        fx_current = conversion_current(snapshot, currency, base, now)
        if not source_current or not daily_fx_usable(currency, fx_current):
            move = None
        value, basis = move if move else (None, None)
        if value is None and row.get("daily_pnl_base") is not None:
            # Reconstruction failed (missing baseline/fee/FX), but the
            # regular-session daily P&L for the remaining units was
            # already computed. Keep it instead of wiping the card to
            # "--", and say the traded portion is not included yet.
            note = row.get("daily_pnl_note")
            row["daily_pnl_note"] = (f"{note} · 当日交易部分待确认" if note
                                     else "当日交易部分待确认")
            continue
        row["daily_pnl"] = value
        row["daily_pnl_base"] = convert(value, currency)
        row["daily_pnl_cny"] = value * rates[currency] if value is not None and rates.get(currency) else None
        row["daily_previous_value_base"] = convert(basis, currency)
        row["daily_change_pct"] = value / basis * 100 if basis else None
        if value is not None:
            row["daily_pnl_basis"] = "close" if now >= session.close else "live"
            row["daily_pnl_note"] = f"{session.date:%m/%d} 收盘口径" if now >= session.close else None
        elif not row.get("daily_pnl_note"):
            row["daily_pnl_note"] = "当日交易盈亏待确认（缺基准价或流水费用）"
        if move and not row["quantity"]:
            stamp = quote_time_utc(quote.get("regular_quote_time") or quote.get("quote_time"))
            if not stamp:
                stamp = quote_time_utc(fills[-1].get("recorded_at"))
            prior_session_count += session.date < now.astimezone(ZoneInfo(MARKETS[session.market]["timezone"])).date()
            fx_reference_count += not fx_current
            delayed_count += quote.get("status") == "delayed"
            if stamp:
                daily_times.append(stamp)
            try:
                prior = _CALENDAR.previous(session.market, session.date)
                daily_periods[market] = {"market": market, "start": prior.close.isoformat(),
                    "end": min(now, session.close).isoformat(), "closed": now >= session.close}
            except CalendarUnavailable:
                pass
    result["daily_closed"] = closed
    contributors = result["positions"] + closed
    for key in ("total_market_value", "total_cost", "total_pnl"):
        row_key = {"total_market_value": "market_value", "total_cost": "cost_value", "total_pnl": "pnl"}[key] + "_base"
        values = [r[row_key] for r in result["positions"] if r[row_key] is not None]
        summary[key + "_base"] = sum(values) if values or not result["positions"] else None
    for key in ("daily_pnl_base", "daily_pnl_cny"):
        values = [r[key] for r in contributors if r[key] is not None]
        summary[key] = sum(values) if values or not contributors else None
    result["recorded_assets"] = recorded_assets(account, convert)
    included = [r for r in result["recorded_assets"] if r["included_in_market_value"]]
    for total_key, row_key in (("total_market_value", "market_value"), ("total_cost", "cost_value"), ("total_pnl", "pnl")):
        for currency in ("base", "cny"):
            values = [r["reference_value"] if row_key == "market_value" and currency == "cny" else r[row_key + "_" + currency]
                      for r in included]
            values = [v for v in values if v is not None]
            if values:
                key = total_key + "_" + currency
                summary[key] = (summary.get(key) or 0) + sum(values)
    included_receivable = sum(r["market_value_base"] for r in included if r["record_type"] == "receivable")
    summary.update(recorded_market_value_base=sum(r["market_value_base"] for r in included),
                   recorded_valued_count=len(included), receivable_in_market_value_base=included_receivable,
                   recorded_valuation_dates=sorted({str(r["as_of"]) for r in included}))
    principal = account.get("principal", account.get("principal_cny"))
    principal_currency = account.get("principal_currency", "CNY") if "principal" in account else "CNY"
    cash_currency = account.get("cash_currency", "CNY")
    principal_base = convert(principal, principal_currency)
    records = account.get("dividends", [])
    dividends = summarize(records, convert)
    trades = summarize_trades(account.get("trades", []), convert, dividends=records)
    receivable_balances = account.get("receivable_balances", {})
    receivable_details = [{"currency": c, "amount": v, "amount_base": convert(v, c)} for c, v in receivable_balances.items()]
    receivable = sum(r["amount_base"] for r in receivable_details) if all(r["amount_base"] is not None for r in receivable_details) else None
    payable_balances = account.get("payable_balances", {})
    payable_details = [{"currency": c, "amount": v, "amount_base": convert(v, c)} for c, v in payable_balances.items()]
    payable = sum(r["amount_base"] for r in payable_details) if all(r["amount_base"] is not None for r in payable_details) else None
    cash_mode = portfolio_cash.mode(account)
    cash_balances = portfolio_cash.balances(account)
    cash_details = [{"currency": currency, "amount": value, "amount_base": convert(value, currency)}
                    for currency, value in cash_balances.items()] if cash_mode == "manual" else []
    cash = sum(row["amount_base"] for row in cash_details) if cash_details and all(
        row["amount_base"] is not None for row in cash_details) else None
    if cash_mode == "auto":
        realized = trades["summary"]["realized_net_base"]
        received = dividends["received_net_base"] if dividends["received_count"] else 0
        costs_complete = all(row["cost_value_base"] is not None for row in result["positions"])
        if principal_base is not None and costs_complete and realized is not None and received is not None:
            allocated = trades["summary"].get("dividend_cost_allocated_base", 0)
            accounting_costs = []
            for stored in account.get("positions") or result["positions"]:
                currency = stored.get("currency") or "CNY"
                basis = amount(stored.get("cost_basis_total"))
                if basis is None:
                    quantity, unit = amount(stored.get("quantity")), amount(stored.get("average_cost"))
                    basis = quantity * unit if quantity is not None and unit is not None else None
                accounting_costs.append(convert(basis, currency))
            if allocated is not None and all(v is not None for v in accounting_costs):
                # Auto cash follows allocated remaining cost; displayed 成本价 may be net investment.
                # Received dividends are added once; they are not also removed from accounting cost.
                cash = principal_base - sum(accounting_costs) + realized - allocated + received
    cash_status = "unavailable" if cash is None else "estimated" if cash_mode == "auto" else "manual"
    total = summary["total_market_value_base"]
    unresolved = account.get("unresolved_positions") or []
    unresolved_valued = sum(r["record_type"] == "unresolved" for r in included)
    positions_complete = len(unresolved) == unresolved_valued and all(r["market_value_base"] is not None for r in result["positions"])
    complete = positions_complete and total is not None and cash is not None and receivable is not None and payable is not None
    current = complete and not included and source_current and all(row["valuation_current"] for row in result["positions"])
    current = bool(current and (cash_mode == "auto" or all(
        not value or conversion_current(snapshot, currency, base, now) for currency, value in cash_balances.items())))
    current = bool(current and all(not v or conversion_current(snapshot, c, base, now) for c, v in receivable_balances.items()))
    current = bool(current and all(not v or conversion_current(snapshot, c, base, now) for c, v in payable_balances.items()))
    other_receivable = receivable - included_receivable if receivable is not None else None
    net_assets = total + cash + other_receivable - payable if complete else None
    summary.update(payable_base=payable, payable_details=payable_details)
    summary.update(receivable_base=receivable, receivable_details=receivable_details, receivable_outside_market_value_base=other_receivable)
    summary.update(principal_base=principal_base, cash_base=cash, cash_status=cash_status, cash_details=cash_details, net_assets_base=net_assets,
                   valuation_current=current, positions_valuation_complete=positions_complete,
                   base_valuation_complete=positions_complete, base_valued_count=sum(r["market_value_base"] is not None for r in result["positions"]))
    summary["stale_valued_count"] = sum(r["market_value_base"] is not None and not r["valuation_current"] for r in result["positions"])
    summary["valuation_complete"] = positions_complete
    summary["unresolved_position_count"] = len(unresolved)
    summary["valued_count"] = summary["base_valued_count"]
    daily_rows = [r for r in contributors if r["daily_pnl_base"] is not None]
    summary["daily_pnl_count"] = len(daily_rows)
    summary["daily_pnl_total_count"] = len(contributors)
    summary["daily_pnl_closed_count"] = len(closed)
    summary["daily_pnl_complete"] = not unresolved and len(daily_rows) == len(contributors)
    daily_basis = [r["daily_previous_value_base"] for r in daily_rows if r["daily_previous_value_base"] is not None]
    previous_value = sum(daily_basis) if len(daily_basis) == len(daily_rows) and all(v > 0 for v in daily_basis) else 0
    exits_valued = all(row["daily_pnl_base"] is not None for row in closed)
    summary["daily_pnl_pct"] = (summary["daily_pnl_base"] / previous_value * 100
                                if previous_value > 0 and exits_valued else None)
    summary["daily_pnl_delayed_count"] = delayed_count
    summary["daily_pnl_prior_session_count"] = prior_session_count
    summary["daily_pnl_quote_time"] = min(daily_times).isoformat() if daily_times else None
    summary["daily_pnl_periods"] = list(daily_periods.values())
    summary["daily_pnl_fx_reference_count"] = fx_reference_count
    ext_rows = [r for r in us_rows if r.get("extended_pnl_base") is not None]
    ext_traded_rows = [r for r in ext_rows if r.get("extended_pnl_traded")]
    ext_active = us_market_session is not None and not in_us_regular
    ext_pnl_base = sum(r["extended_pnl_base"] for r in ext_rows) if ext_active and ext_traded_rows else None
    ext_cny_values = [r["extended_pnl_cny"] for r in ext_rows if r.get("extended_pnl_cny") is not None]
    ext_pnl_cny = (sum(ext_cny_values) if ext_active and ext_traded_rows and len(ext_cny_values) == len(ext_rows) else None)
    ext_basis_values = [r["extended_previous_value_base"] for r in ext_rows if r.get("extended_previous_value_base") is not None]
    ext_basis_total = sum(ext_basis_values) if len(ext_basis_values) == len(ext_rows) and all(v > 0 for v in ext_basis_values) else 0
    summary["extended_pnl_active"] = ext_active
    summary["extended_pnl_session"] = us_market_session
    summary["extended_pnl_us_count"] = len(us_rows)
    summary["extended_pnl_count"] = len(ext_rows)
    summary["extended_pnl_traded_count"] = len(ext_traded_rows)
    summary["extended_pnl_complete"] = bool(us_rows) and len(ext_rows) == len(us_rows)
    summary["extended_pnl_base"] = ext_pnl_base
    summary["extended_pnl_cny"] = ext_pnl_cny
    summary["extended_pnl_pct"] = (ext_pnl_base / ext_basis_total * 100
                                   if ext_pnl_base is not None and ext_basis_total > 0 else None)
    summary["extended_pnl_sessions"] = sorted({r.get("quote_session") for r in ext_traded_rows
                                               if r.get("quote_session") in EXTENDED_SESSIONS})
    summary["extended_pnl_quote_time"] = max(ext_times).isoformat() if ext_times else None
    summary["extended_pnl_regular_close"] = us_last_session.close.isoformat() if us_last_session else None
    summary["extended_pnl_fx_reference_count"] = ext_fx_reference_count
    priced_cost = sum(r["cost_value_base"] for r in result["positions"] if r["pnl_base"] is not None and r["cost_value_base"] is not None)
    priced_cost += sum(r["cost_value_base"] for r in included if r["pnl_base"] is not None and r["cost_value_base"] is not None)
    summary["total_pnl_pct"] = summary["total_pnl_base"] / priced_cost * 100 if priced_cost > 0 and summary["total_pnl_base"] is not None else None
    if principal is not None or cash_balances:
        principal_positive = bool(principal_base and round(principal_base, 2) > 0)
        valid = (current and principal_positive
                 and conversion_current(snapshot, principal_currency, base, now))
        rate = (net_assets / principal_base - 1) * 100 if valid else None
        summary.update(principal_return_pct=rate, principal_loss_pct=max(0, -rate) if rate is not None else None,
                       principal_pnl_cny=(net_assets - principal_base) * denominator if valid and denominator else None,
                       principal_status="available" if valid else "incomplete" if not complete else "unset" if not principal_positive else "unavailable")
    elif summary.get("principal_status") == "available" and (
            not current or not conversion_current(snapshot, principal_currency, base, now)):
        summary.update(principal_return_pct=None, principal_loss_pct=None,
                       principal_pnl_cny=None, principal_status="unavailable")
    result.update(base_currency=base, fx_rates=rates, fx_details=snapshot.get("fx_details") or {}, account={
        "base_currency": base, "principal": principal, "principal_currency": principal_currency,
        "cash": account.get("cash"), "cash_currency": cash_currency, "cash_mode": cash_mode,
        "cash_balances": cash_balances, "receivable_balances": receivable_balances, "payable_balances": payable_balances,
        "position_limit": account.get("position_limit", 35), "sector_limit": account.get("sector_limit", 50),
        "top5_limit": account.get("top5_limit", 80), "owner": account.get("owner", ""),
        "strategy": account.get("strategy", ""), "benchmark": account.get("benchmark", ""),
    })
    result["dividends"] = {"records": records, **dividends}
    for row in result["positions"]:
        row["dividends"] = summarize([r for r in records if
            (r["market"], r["symbol"]) == (row["market"], row["symbol"])], convert)
    result["trades"] = trades
    result["trades"]["initial_positions"] = account.get("position_imports", [])
    return result
