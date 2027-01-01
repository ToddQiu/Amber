"""Exchange gain/loss of foreign holdings versus the RMB rate on each buy date."""
from __future__ import annotations

import bisect
import threading
import time
from datetime import date, datetime, timedelta, timezone

_TTL = 6 * 3600
_RETRY = 300
_LOCK = threading.Lock()
_SERIES: dict[str, dict] = {}
_PENDING: set[str] = set()


def _fetch(currency, start):
    from .portfolio_chart import _request_json
    begin = int(datetime.combine(start - timedelta(days=10), datetime.min.time(), timezone.utc).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{currency}CNY=X"
           f"?interval=1d&period1={begin}&period2={int(time.time()) + 86400}")
    result = _request_json(url, timeout_seconds=12)["chart"]["result"][0]
    closes = ((result.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    points = {}
    for stamp, close in zip(result.get("timestamp") or [], closes):
        if isinstance(close, (int, float)) and close > 0:
            points[datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()] = float(close)
    if not points:
        raise ValueError("无历史汇率")
    return sorted(points.items())


def _refresh(currency, start):
    try:
        series, error = _fetch(currency, start), None
    except Exception as exc:  # network or payload errors leave the item pending
        series, error = None, str(exc)[:200]
    with _LOCK:
        old = _SERIES.get(currency, {})
        _SERIES[currency] = {"start": start if series else old.get("start"), "series": series or old.get("series"),
                             "at": time.time(), "error": error}
        _PENDING.discard(currency)


def history(currency, start, *, fetcher=None):
    """Cached daily closes; a missing or old range is refreshed in the background."""
    if fetcher is not None:
        return fetcher(currency, start)
    with _LOCK:
        entry = _SERIES.get(currency)
        fresh = entry and entry.get("series") and entry["start"] <= start and time.time() - entry["at"] < _TTL
        retry = entry and entry.get("error") and time.time() - entry["at"] < _RETRY
        if not fresh and not retry and currency not in _PENDING:
            _PENDING.add(currency)
            if fetcher is None:
                threading.Thread(target=_refresh, args=(currency, start), daemon=True).start()
        usable = entry and entry.get("series") and entry["start"] <= start
        return entry["series"] if usable else None


def rate_on(series, day):
    index = bisect.bisect_right([d for d, _ in series], day) - 1
    return series[index][1] if index >= 0 else None


def _key(market, symbol):
    return str(market).upper(), str(symbol).upper()


def basis_rates(trades, positions, lookup):
    """Cost-weighted RMB rate per active foreign holding, or None when a lot's date is unknown."""
    flows = {}
    for row in sorted(trades, key=lambda r: (r.get("trade_date") or "", r.get("recorded_at") or "")):
        flows.setdefault(_key(row["market"], row["symbol"]), []).append(row)
    result = {}
    for position in positions:
        currency = position.get("currency") or "CNY"
        if currency == "CNY":
            continue
        key = _key(position["market"], position["symbol"])
        qty = cost = cny = 0.0
        known = True
        for row in flows.get(key, []):
            amount = float(row.get("gross_amount") or 0)
            if row["action"] == "sell":
                if qty <= 0:
                    known = False
                    break
                keep = max(0.0, 1 - float(row["quantity"]) / qty)
                qty, cost, cny = qty - float(row["quantity"]), cost * keep, cny * keep
                if qty <= 1e-6:
                    qty = cost = cny = 0.0
                    known = True
                continue
            rate = lookup(currency, row.get("trade_date")) if row["action"] == "buy" and row.get("currency") == currency else None
            if rate is None or amount <= 0:
                known = False
            qty, cost, cny = qty + float(row["quantity"]), cost + amount, cny + amount * (rate or 0)
        matched = abs(qty - float(position.get("quantity") or 0)) <= 1e-6
        result[key] = cny / cost if known and matched and cost > 0 else None
    return result


def summarize(result, account, rates, convert, *, now=None, fetcher=None):
    from .portfolio_daily import _trades
    trades = [r for r in _trades(account) if r.get("trade_date")]
    foreign = [r for r in result["positions"] if (r.get("currency") or "CNY") != "CNY"]
    starts = {}
    for row in trades:
        if row.get("currency", "CNY") != "CNY":
            day = date.fromisoformat(row["trade_date"])
            starts[row["currency"]] = min(starts.get(row["currency"], day), day)
    series = {c: history(c, d, fetcher=fetcher) for c, d in starts.items()}
    loading = any(series[c] is None and (_SERIES.get(c) or {}).get("error") is None for c in series)

    def lookup(currency, day):
        points = series.get(currency)
        return rate_on(points, day) if points and day else None

    bases = basis_rates(trades, foreign, lookup)
    total, counted = 0.0, 0
    for row in foreign:
        basis, current = bases.get(_key(row["market"], row["symbol"])), rates.get(row["currency"])
        cost = row.get("acquisition_average_cost", row.get("average_cost"))
        gain = (float(row["quantity"]) * float(cost) * (current - basis)
                if basis and current and cost is not None else None)
        row.update(fx_basis_rate=basis, fx_pnl_cny=gain, fx_pnl_base=convert(gain))
        if row["fx_pnl_base"] is not None:
            total += row["fx_pnl_base"]
            counted += 1
    result["summary"].update(
        fx_pnl_base=total if counted else (0.0 if not foreign else None),
        fx_pnl_count=counted, fx_pnl_total_count=len(foreign),
        fx_pnl_status="loading" if loading and counted < len(foreign) else "ready")
