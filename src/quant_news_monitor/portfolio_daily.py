"""Daily securities P&L from the selected book, independent of weight simulations."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from math import isclose, isfinite
from zoneinfo import ZoneInfo

from .market_sessions import CalendarUnavailable, MARKETS, SessionCalendar
from .security_master import CURRENCIES, normalize


_CALENDAR = SessionCalendar()
_BENCHMARKS = {"CN": "CN:000001.SS", "FUND": "CN:000001.SS", "HK": "HK:2800.HK",
               "US": "US:SPY", "KR": "KR:069500.KS"}


def _key(row):
    return ":".join(normalize(row["market"], row["symbol"]))


def _exchange_dated(row):
    # Older adjustment dialogs defaulted to the device date. During the US
    # session a Beijing date one day ahead cannot be an executed US date.
    if row["market"] != "US" or row.get("origin") != "adjust" or not row.get("recorded_at"):
        return row
    try:
        stamp = datetime.fromisoformat(row["recorded_at"])
        if not stamp.tzinfo:
            return row
        day = stamp.astimezone(ZoneInfo("America/New_York")).date()
        if row["trade_date"] != (day + timedelta(days=1)).isoformat():
            return row
        session = _CALENDAR.session("US", day)
        if session and session.open <= stamp <= session.close:
            return {**row, "trade_date": day.isoformat()}
    except (ValueError, TypeError):
        pass
    return row


def _trades(book):
    # Stand-alone historical notes do not update the book's positions.
    trades = [row for row in book.get("trades", []) if row.get("origin") in ("opening", "adjust")]
    # Deleting then re-entering a holding leaves the old opening in the audit log.
    # Use the active cycle and completed cycles, never deduplicate by date or amount.
    active = {_key(row): row["cycle_id"] for row in book.get("positions", []) if row.get("cycle_id")}
    closed = {row["cycle_id"] for row in trades if row.get("closed") and row.get("cycle_id")}
    return [_exchange_dated(row) for row in trades if not row.get("cycle_id") or _key(row) not in active
            or row["cycle_id"] in closed or row["cycle_id"] == active[_key(row)]]


def extra_targets(book, year):
    positions = book.get("positions", [])
    symbols = {_key(row) for row in positions}
    sold = {_key(row) for row in _trades(book) if row["action"] == "sell"
            and row["trade_date"][:4] >= str(year)}
    markets = Counter(key.split(":")[0] for key in sorted(symbols | sold))
    benchmark = None
    if markets:
        try:
            benchmark = ":".join(normalize(*book.get("benchmark", "").split(":", 1)))
        except (AttributeError, ValueError, TypeError):
            benchmark = _BENCHMARKS[markets.most_common(1)[0][0]]
    return benchmark, sorted((sold | ({benchmark} if benchmark else set())) - symbols)


@lru_cache(maxsize=48)
def _sessions(market, year):
    """Map each date to the previous close date and the day's scheduled close."""
    first = date(year, 1, 1)
    previous = _CALENDAR.previous(market, first).date.isoformat()
    days = {}
    day = first
    while day.year == year:
        session = _CALENDAR.session(market, day)
        days[day.isoformat()] = (previous, session.close if session else None)
        if session:
            previous = day.isoformat()
        day += timedelta(days=1)
    return days


def _positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _fmt_qty(value):
    return f"{value:,.4f}".rstrip("0").rstrip(".") or "0"


_EXCLUDED_REASONS = {
    "no_opening_record": "缺期初记录",
    "quantity_mismatch": "数量不符",
    "invalid_flow": "流水异常",
    "calendar_unavailable": "日历不可用",
}


def _prices(history, market):
    if history.get("currency") != CURRENCIES[market]:
        return {}
    return {str(bar.get("time"))[:10]: bar["close"] for bar in history.get("points", [])
            if _positive(bar.get("close"))}


def _import_day(row):
    stamp = datetime.fromisoformat(row["recorded_at"])
    zone = MARKETS["CN" if row["market"] == "FUND" else row["market"]]["timezone"]
    return stamp.astimezone(ZoneInfo(zone)).date().isoformat()


def read_settlement(directory, portfolio_id, year):
    """Read only the selected owner's private, closed-cycle statement."""
    path = directory / "daily-settlements" / f"{portfolio_id}.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["portfolio_id"] != portfolio_id:
        raise ValueError("结算记录与组合不符")
    if (data["rows"][0]["date"][:4] <= str(year) <= data["rows"][-1]["date"][:4]
            or any(day.startswith(str(year)) for day in data.get("brokers", {}).get("days", {}))):
        return data


def _settlement_days(statement, year, titles):
    # A transfer voucher has signed units. Rights entries are not stock trades
    # or proof of a net cash payment. A split takes effect after that day's close.
    events = defaultdict(lambda: defaultdict(list))
    names = {}
    estimates = 0
    ranges = statement.get("sz_ranges", {})
    for row in statement["rows"]:
        if row["side"] or row["kind"] == "份额分拆":
            symbol = row["symbol"]
            # Use only the exact trading day's unadjusted range. Keep voucher rows intact.
            if (row["side"] and row["price"] is None and symbol.endswith(".SZ")
                    and row["date"][:4] == str(year)):
                bar = ranges.get(row["date"], {}).get(symbol, {})
                low, high = bar.get("low"), bar.get("high")
                if _positive(low) and _positive(high) and low <= high:
                    row = {**row, "price": (low + high) / 2}
                    estimates += 1
            events[row["date"]][symbol].append(row)
            names[symbol] = row["name"]
    if not events:
        return {}, 0
    days, units, previous = {}, Counter(), {}
    start, end = min(events), max(events)
    for y in range(int(start[:4]), min(year, int(end[:4])) + 1):
        for stamp, (_, close) in _sessions("CN", y).items():
            if not start <= stamp <= end:
                continue
            if not close and not units:
                continue
            parts, gaps, basis = {}, [], sum(previous.values())
            if close:
                for symbol in sorted(units.keys() | events[stamp].keys()):
                    key = "CN:" + symbol
                    rows = events[stamp][symbol]
                    trades = [row for row in rows if row["side"]]
                    qty = units[symbol] + sum(row["units"] for row in trades)
                    before = previous.pop(symbol, 0)
                    after = qty * statement["closes"][stamp][symbol] if qty else 0
                    if qty:
                        previous[symbol] = after
                    units[symbol] = qty + sum(r["units"] for r in rows if r["kind"] == "份额分拆")
                    if not units[symbol]:
                        del units[symbol]
                    if y != year:
                        continue
                    titles.setdefault(key, names[symbol])
                    if any(not _positive(r["price"]) for r in trades):
                        gaps.append(names[symbol] + "（凭证无成交价）")
                        continue
                    basis += sum(r["units"] * r["price"] for r in trades if r["units"] > 0)
                    parts[key] = after - before - sum(r["units"] * r["price"] for r in trades)
            if y == year and (parts or gaps or basis):
                days[stamp] = (parts, gaps, basis)
    return days, estimates


def daily_pnl(book, histories, year, fx, *, now=None, simulate=False, statement=None):
    """Replay quantities and net trade flows. Never distribute a missing close across days."""
    now = now or datetime.now(timezone.utc)
    base = book.get("base_currency", "CNY")
    rates = {**fx, "CNY": 1}
    positions = {_key(row): row for row in book.get("positions", [])}
    flows = defaultdict(lambda: defaultdict(list))
    titles = {}
    trades = [] if simulate else _trades(book)
    brokers = statement.get("brokers", {}) if statement and not simulate else {}
    covered = set(brokers.get("superseded", []))
    carried = Counter()
    entries = [] if simulate else [*book.get("position_imports", []), *trades]
    for row in entries:
        key = _key(row)
        titles[key] = row.get("name") or row["symbol"]
        # Substitute only the reconciled ledger IDs. Re-establish their net
        # book quantity after the import cutoff, with no second cash flow.
        if row.get("id") in covered and row["action"] in ("buy", "sell"):
            carried[key] += row["quantity"] * (-1 if row["action"] == "sell" else 1)
            continue
        stamp = _import_day(row) if row["action"] == "initial" else row["trade_date"]
        flows[key][stamp].append(row)
    # A reconciled closing quantity already includes all activity through
    # the cutoff. A later exit can make old duplicate openings visible again.
    reconciliation = brokers.get("stock_month_reconciliation", {})
    if reconciliation and reconciliation.get("through") == brokers.get("through"):
        for key, balance in reconciliation["closing"].items():
            if key in carried:
                independent = sum(
                    row["quantity"] * (-1 if row["action"] == "sell" else 1)
                    for stamp, rows in flows[key].items() if stamp <= brokers["through"]
                    for row in rows
                )
                carried[key] = balance - independent
    for key, quantity in carried.items():
        if quantity:
            flows[key][brokers["through"]].append({"action": "initial", "quantity": quantity})
    for key, row in positions.items():
        titles[key] = row.get("name") or row["symbol"]
    dividends = defaultdict(list)
    if not simulate:
        for row in book.get("dividends", []):
            if row.get("status") == "received" and row.get("payment_date"):
                dividends[row["payment_date"]].append(row)

    missing, notes = [], []
    excluded = []
    if not simulate and any(row.get("origin") == "manual" for row in book.get("trades", [])):
        notes.append("仅补录、未变更持仓的历史流水不参与还原")
    if not simulate and len(trades) < sum(row.get("origin") in ("opening","adjust") for row in book.get("trades", [])):
        notes.append("同一标的有多轮建仓，仅计入已清仓和当前持仓对应的批次")
    instruments = {}
    first = f"{year}-01-01"
    for key, name in titles.items():
        market, symbol = key.split(":")
        currency = CURRENCIES[market]
        current = positions.get(key, {}).get("quantity", 0)
        qty = current if simulate else 0
        opening = qty
        negative = currency_mismatch = False
        pre_year_flows = False
        for stamp, rows in sorted(flows[key].items()):
            qty += sum(row["quantity"] * (-1 if row["action"] == "sell" else 1) for row in rows)
            # A statement balance supplies units only. Its cost can be in a different currency.
            if qty < -1e-6:
                negative = True
            if any(row["action"] != "initial" and row["currency"] != currency for row in rows):
                currency_mismatch = True
            if stamp < first:
                pre_year_flows = True
                opening = qty
        rate = 1 if currency == base else (rates[currency] / rates[base]
                if _positive(rates.get(currency)) and _positive(rates.get(base)) else None)
        history = histories.get(key, {})
        prices = _prices(history, market)
        latest = prices[max(prices)] if prices else None
        # Excluded holdings are never silently dropped: record the exact
        # reason and the amounts involved, so the page can say why a holding
        # is missing instead of lumping every cause into one generic note.
        # latest * current is only a scale reference for the excluded
        # holding's present value, never a substitute for its P&L.
        magnitude = (f"；当前市值约 {current * latest * rate:,.2f} {base}"
                     if latest and rate and current else "")
        reason = detail = None
        if negative or currency_mismatch:
            reason = "invalid_flow"
            detail = ("还原数量为负" if negative else "") + \
                ("；流水币种与市场币种不符" if currency_mismatch else "")
            detail = detail.lstrip("；") + f"；当前持仓 {_fmt_qty(current)} 股"
        elif not isclose(qty, current, abs_tol=1e-6):
            if not pre_year_flows:
                reason = "no_opening_record"
                detail = (f"期初数量 0 股，本年还原 {_fmt_qty(qty)} 股，"
                          f"当前持仓 {_fmt_qty(current)} 股")
            else:
                reason = "quantity_mismatch"
                detail = (f"期初 {_fmt_qty(opening)} 股，还原 {_fmt_qty(qty)} 股，"
                          f"当前持仓 {_fmt_qty(current)} 股")
        if reason:
            excluded.append({"key": key, "name": name, "reason": reason,
                             "detail": detail + magnitude})
            missing.append(name)
            continue
        if not opening and not any(day.startswith(str(year)) for day in flows[key]):
            continue
        try:
            sessions = _sessions("CN" if market == "FUND" else market, year)
        except CalendarUnavailable:
            excluded.append({"key": key, "name": name, "reason": "calendar_unavailable",
                             "detail": "交易日历不可用" + magnitude})
            missing.append(name)
            continue
        history = histories.get(key, {})
        instruments[key] = {"name": name, "qty": opening, "rate": rate, "sessions": sessions,
                            "prices": _prices(history, market), "repo": key == "CN:204007.SS",
                            "split": max(history.get("splits", []), default="")}

    benchmark, _ = extra_targets(book, year)
    bench_prices, bench_sessions = {}, {}
    if benchmark:
        market = benchmark.split(":")[0]
        bench_prices = _prices(histories.get(benchmark, {}), market)
        try:
            bench_sessions = _sessions("CN" if market == "FUND" else market, year)
        except CalendarUnavailable:
            pass
    for item in excluded:
        notes.append(f"{_EXCLUDED_REASONS[item['reason']]}，未计入 {item['name']}（{item['detail']}）")
    if any(row.get("include_in_market_value") for kind in ("unresolved_positions", "receivable_positions")
           for row in book.get(kind, [])):
        notes.append("登记估值没有可比收盘价，未计入")
        missing.append("登记估值")

    settled = {}
    if statement and not simulate:
        settled, estimates = _settlement_days(statement, year, titles)
        if settled:
            notes.append("中国结算记录按过户日估算，收盘价来自 Yahoo Finance 和新浪。"
                         "未扣税费，红利仅计已确认到账部分。")
            if estimates:
                notes.append(f"{year} 年有 {estimates} 笔深市成交价按新浪当日最高价与最低价的均值估算。"
                             "同一标的当日买卖使用同一估价，无法反映日内价差。")
    broker_days = brokers.get("days", {})
    if any(day.startswith(str(year)) for day in broker_days):
        titles.update(brokers["names"])
        notes.append(f"境外券商记录截至 {brokers['through']}，重叠交易以券商为准。"
                     "复星、盈立、致富按订单价及表内费用估算。未成交订单不计入。")
        notes.append("数量不符时仅计可核对部分，未配平的买入只计当日。"
                     "缺价、代码存疑或日期待确认的记录暂不计入。")
        if brokers.get("intraday_estimates"):
            notes.append("部分订单价格与行情不符，仅按同日配对金额及费用估算差额，未推算隔夜市值。")
        notes.extend(brokers.get("estimate_notes", []))
    days = []
    day = date(year, 1, 1)
    until = now.astimezone(ZoneInfo("Asia/Shanghai")).date()
    while day.year == year and day <= until:
        stamp = day.isoformat()
        day += timedelta(days=1)
        total, basis, parts, gaps = 0., 0., {}, []
        traded = waiting = held = False
        if stamp in settled:
            changes, gaps, capital = settled[stamp]
            held, traded = True, bool(changes or gaps)
            if _positive(rates.get(base)):
                basis = capital / rates[base]
                parts = {k: v / rates[base] for k, v in changes.items()}
                total = sum(parts.values())
            else:
                gaps.append("中国结算人民币折算汇率")
        if stamp in broker_days:
            daily = broker_days[stamp]
            held, traded = True, traded or daily["traded"]
            gaps.extend(daily["gaps"])
            # The private archive stores per-market contributions before FX,
            # so a base-currency change uses the same rates as live holdings.
            for currency, capital in daily["basis"].items():
                rate = 1 if currency == base else (rates[currency] / rates[base]
                        if _positive(rates.get(currency)) and _positive(rates.get(base)) else None)
                if not rate:
                    gaps.append(currency + " 折算汇率")
                    continue
                basis += capital * rate
                for key, value in daily["parts"].items():
                    if CURRENCIES[key.split(":")[0]] == currency:
                        parts[key] = value * rate
                        total += parts[key]
        for key, item in instruments.items():
            prev, close_at = item["sessions"][stamp]
            qty = item["qty"]
            trades = flows[key].get(stamp, [])
            # Imports establish an end-of-day balance, not a purchase at historical cost.
            imported = sum(r["quantity"] for r in trades if r["action"] == "initial")
            trades = [r for r in trades if r["action"] != "initial"]
            buys = sum(r["gross_amount"] for r in trades if r["action"] == "buy")
            sells = sum(r["gross_amount"] for r in trades if r["action"] == "sell")
            end = qty + sum(r["quantity"] * (-1 if r["action"] == "sell" else 1) for r in trades)
            item["qty"] = max(0, end + imported)
            if not qty and not trades:
                continue
            held = True
            if close_at and close_at > now:
                waiting = True
                continue
            if close_at or trades:
                traded = True
            before = 100 if item["repo"] else item["prices"].get(prev)
            after = 100 if item["repo"] else item["prices"].get(stamp) if close_at else before
            if (not item["rate"] or (qty and not before) or (end and not after)
                    or stamp <= item["split"] or (trades and not close_at)
                    or any(r.get("fee") is None for r in trades)):
                gaps.append(item["name"])
                continue
            start_value = qty * (before or 0)
            basis += (start_value + buys) * item["rate"]
            if not close_at:
                continue
            fees = sum(r["fee"] + r.get("extra_buy_fee", 0) for r in trades)
            amount = (end * (after or 0) - start_value - buys + sells - fees) * item["rate"]
            parts[key] = parts.get(key, 0) + amount
            total += amount
        for row in dividends.get(stamp, []):
            key, currency = _key(row), row["currency"]
            traded = True
            if row.get("net_amount") is None or (currency != base and
                    not (_positive(rates.get(currency)) and _positive(rates.get(base)))):
                gaps.append(row["symbol"])
                continue
            value = row["net_amount"] * (1 if currency == base else rates[currency] / rates[base])
            titles.setdefault(key, row.get("name") or row["symbol"])
            parts[key] = parts.get(key, 0) + value
            total += value
        if not held and not traded:
            continue
        if not traded or waiting:
            days.append({"date": stamp, "state": "pending" if waiting else "closed"})
            continue
        prev, close_at = bench_sessions.get(stamp, (None, None))
        benchmark_rate = None
        if prev and close_at and close_at <= now and stamp in bench_prices and prev in bench_prices:
            benchmark_rate = (bench_prices[stamp] / bench_prices[prev] - 1) * 100
        elif prev and not close_at:
            benchmark_rate = 0
        days.append({"date": stamp, "state": "partial" if gaps or missing else "ok",
                     "amount": round(total, 8) if parts else None,
                     "rate": total / basis * 100 if basis > 0 and parts and not gaps and not missing else None,
                     "benchmark": benchmark_rate, "gaps": gaps,
                     "parts": {k: round(v, 8) for k, v in parts.items()}})
    return {"year": year, "base": base, "days": days, "names": titles, "notes": notes,
            "excluded": excluded, "benchmark": benchmark, "simulated": simulate,
            "today": until.isoformat()}
