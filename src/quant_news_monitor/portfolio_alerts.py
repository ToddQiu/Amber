from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from .fund_data import fund_nav_is_current
from .models import iso_utc


RULES = {"take_profit_pct": "止盈线", "stop_loss_pct": "止损线", "take_profit_price": "止盈线", "stop_price": "止损线",
         "take_profit_amount": "止盈线", "stop_loss_amount": "止损线",
         "weight_min_pct": "仓位下限", "weight_max_pct": "仓位上限"}
FIXED_PRICE_RULES = {"take_profit_price", "stop_price"}
AMOUNT_RULES = {"take_profit_amount", "stop_loss_amount"}


def normalize_risk_settings(values: Any) -> dict[str, Any]:
    if not isinstance(values, dict):
        raise ValueError("警戒线设置必须是对象")
    result = {}
    for key in ("enabled", "desktop_notify"):
        value = values.get(key, True)
        if not isinstance(value, bool):
            raise ValueError("提醒开关必须为布尔值")
        result[key] = value
    for key, label in RULES.items():
        value = values.get(key)
        if value is None or value == "":
            result[key] = None
            continue
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{label}必须为有效数字") from exc
        if isinstance(value, bool) or not math.isfinite(number):
            raise ValueError(f"{label}必须为有限数字")
        if key in FIXED_PRICE_RULES:
            if not 0.000001 <= number <= 1e12:
                raise ValueError(f"{label}价格须在 0.000001 到 1 万亿之间")
        elif key in AMOUNT_RULES:
            if not .01 <= number <= 1e12:
                raise ValueError(f"{label}金额须在 0.01 到 1 万亿之间")
        elif key in {"take_profit_pct", "stop_loss_pct"}:
            if number < 0.000001:
                raise ValueError(f"{label}比例须为正数，最小 0.000001%")
            if key == "stop_loss_pct" and number > 100:
                raise ValueError("止损比例不能超过 100%")
        elif not 0 <= number <= 100:
            raise ValueError("仓位比例须在 0 到 100% 之间")
        result[key] = number
    for label, rules in (("止盈", ("take_profit_price", "take_profit_pct", "take_profit_amount")),
                         ("止损", ("stop_price", "stop_loss_pct", "stop_loss_amount"))):
        if sum(result[key] is not None for key in rules) > 1:
            raise ValueError(f"{label}价格、百分比和金额只能选一种")
    low, high = result["weight_min_pct"], result["weight_max_pct"]
    if low is not None and high is not None and low >= high:
        raise ValueError("仓位下限必须小于上限")
    return result


def _time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except (ValueError, TypeError):
        return None


def quote_usable(quote: dict, now: datetime, *, fund: bool = False, market: str = "", allow_delayed: bool = False) -> bool:
    price = quote.get("price")
    if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price) or price <= 0:
        return False
    status = quote.get("status", "live")
    if fund or market == "FUND" or quote.get("nav_date") or status == "nav":
        # A confirmed NAV is judged by its nav_date against the trading
        # calendar (see fund_data), never by a fabricated quote_time and
        # never as a live quote. Legacy snapshots may still carry "live"
        # or "closed" on a fund quote; those pass only while the NAV is
        # the expected latest one. Expired NAVs do not support valuation
        # or return figures.
        return (
            status in {"nav", "live", "closed"}
            and not quote.get("error")
            and fund_nav_is_current(quote.get("nav_date"), now)
        )
    if (status not in {"live", "closed"} and not (allow_delayed and status == "delayed")) or quote.get("error"):
        return False
    stamp = _time(quote.get("quote_time"))
    if not stamp:
        return False
    # Verified closing prices are usable, unlike restored/error fallbacks.
    closed = status == "closed"
    if market in {"CN", "HK", "KR"} and not closed:
        from .portfolio_chart import chart_session_status
        closed = chart_session_status(market, str(quote.get("symbol", "")),
                                      {"stats": {"latest_timestamp": stamp.timestamp()}}, now=now) == "closed"
    # Alerting on a reference quote does not make it a verified close or a live valuation.
    limit = 7 * 86400 if closed and status != "delayed" else 20 * 60
    return -300 <= (now - stamp).total_seconds() <= limit


def conversion_current(snapshot: dict, currency: str, base: str, now: datetime, *, reference_since: datetime | None = None) -> bool:
    if currency == base:
        return True
    rates = {**(snapshot.get("fx_rates") or {}), "CNY": 1}
    if any(isinstance(rates.get(code), bool) or not isinstance(rates.get(code), (int, float))
           or not math.isfinite(rates[code]) or rates[code] <= 0 for code in (currency, base)):
        return False
    legs = {"CNY": set(), "USD": {"USD_CNY"}, "HKD": {"USD_CNY", "USD_HKD"},
            "KRW": {"USD_CNY", "USD_KRW"}}
    if currency not in legs or base not in legs:
        return False
    details = snapshot.get("fx_details") or {}
    if details:
        # Stored rates are CNY crosses; validate only the legs used by this conversion.
        def usable(quote):
            if quote_usable(quote, now):
                return True
            stamp = _time(quote.get("quote_time"))
            price = quote.get("price")
            return bool(reference_since and quote.get("status") == "delayed" and not quote.get("error")
                        and isinstance(price, (int, float)) and not isinstance(price, bool) and math.isfinite(price) and price > 0
                        and stamp and reference_since <= stamp <= now + timedelta(minutes=1))
        return all(usable(details.get(key, {})) for key in legs[currency] | legs[base])
    return bool(snapshot.get("fx_valid", not snapshot.get("errors")))


def evaluate_risk(analysis: dict, snapshot: dict, previous: dict, now: datetime) -> tuple[dict, list[dict]]:
    rows = analysis.get("positions", [])
    quotes = {str(q.get("symbol", "")).upper(): q for q in snapshot.get("quotes", [])}
    source_ok = snapshot.get("status") not in {"waiting", "error", "stale"} and not snapshot.get("restored_from_cache")
    base = analysis.get("base_currency", "CNY")
    rates = {**(snapshot.get("fx_rates") or {}), "CNY": 1}
    usable = {f"{r['market']}:{r['symbol']}": source_ok and quote_usable(
        quotes.get(str(r["symbol"]).upper(), {}), now, fund=r["market"] == "FUND", market=r["market"],
        allow_delayed=True) for r in rows}
    weight_ok = (bool(rows) and all(usable.values()) and analysis["summary"].get("positions_valuation_complete")
                 and all(conversion_current(snapshot, r.get("currency", "CNY"), base, now)
                         and isinstance(r.get("market_value_base"), (int, float))
                         and math.isfinite(r["market_value_base"]) and r["market_value_base"] > 0 for r in rows))
    states, new_events = {}, []
    for row in rows:
        settings = row.get("risk_settings") or {}
        if not settings.get("enabled"):
            continue
        for kind, label in RULES.items():
            threshold = settings.get(kind)
            if threshold is None:
                continue
            key = f"{row['market']}:{row['symbol']}:{kind}"
            percent_rule = kind in {"take_profit_pct", "stop_loss_pct"}
            fixed_price_rule = kind in FIXED_PRICE_RULES
            amount_rule = kind in AMOUNT_RULES
            price_rule = percent_rule or fixed_price_rule
            cost = row.get("average_cost")
            cost_ok = (not isinstance(cost, bool) and isinstance(cost, (int, float))
                       and math.isfinite(cost) and cost > 0)
            signature = [row.get("created_at"), threshold, row.get("risk_revision")]
            if percent_rule:
                signature.append(cost)
            if amount_rule:
                amount_currency = settings.get("amount_currency") or base
                signature.extend((cost, amount_currency))
            old = (previous.get("states") or {}).get(key) or {}
            if old.get("signature") != signature:
                old = {}
            value = row.get("price") if price_rule else row.get("weight_pct")
            valid = usable[f"{row['market']}:{row['symbol']}"] if price_rule else weight_ok
            reason = "等待有效报价" if price_rule else "等待全部持仓行情及有效汇率"
            if percent_rule:
                value = (value - cost) / cost * 100 if cost_ok and value is not None else None
                if not cost_ok:
                    reason = "请先设置有效平均成本"
            if amount_rule:
                currency = row.get("currency", "CNY")
                value = None
                valid = False
                if row.get("price_kind") == "repo_principal":
                    reason = "国债逆回购不适用浮动盈亏提醒"
                elif not cost_ok or not row.get("quantity", 0) > 0:
                    reason = "请先设置持仓数量与有效平均成本"
                elif not usable[f"{row['market']}:{row['symbol']}"] or row.get("pnl") is None:
                    reason = "等待有效报价"
                elif not conversion_current(snapshot, currency, amount_currency, now):
                    reason = f"等待有效汇率（{currency} → {amount_currency}）"
                else:
                    value = row["pnl"] if currency == amount_currency else row["pnl"] * rates[currency] / rates[amount_currency]
                    valid = True
                    reason = "等待有效浮动盈亏"
            state = {**old, "signature": signature, "kind": kind, "threshold": threshold,
                     "market": row["market"], "symbol": row["symbol"], "value": value,
                     "checked_at": iso_utc(now), "quote_time": row.get("quote_time")}
            if not valid or value is None or not math.isfinite(value):
                state.update(status="paused", reason=reason)
                states[key] = state
                continue
            boundary = -threshold if kind in {"stop_loss_pct", "stop_loss_amount"} else threshold
            upper = kind in {"take_profit_pct", "take_profit_price", "take_profit_amount", "weight_max_pct"}
            breach = value >= boundary if upper else value <= boundary
            # Decimal inputs can land a few floating-point bits from the exact boundary.
            if (percent_rule or amount_rule) and math.isclose(value, boundary, rel_tol=1e-12, abs_tol=1e-12):
                breach = True
            # Hysteresis prevents repeated crossing alerts from tiny price/weight fluctuations.
            margin = threshold * .002 if fixed_price_rule or amount_rule else .2
            recovered = value < boundary - margin if upper else value > boundary + margin
            active = bool(old.get("active"))
            last_alert = _time(old.get("last_alert_at"))
            pending = breach and (not active or old.get("pending_alert", False))
            if pending and (last_alert is None or (now - last_alert).total_seconds() >= 300):
                unit = row.get("currency", "CNY") if fixed_price_rule else "%"
                compare = "≥" if upper else "≤"
                metric = "较平均成本收益" if percent_rule else "价格" if fixed_price_rule else "持仓占比"
                reason = (f"浮动盈亏 {value:,.2f} {amount_currency} {compare} {boundary:,.2f} {amount_currency}"
                          if amount_rule else f"{metric} {value:.4f} {unit} {compare} {boundary:g} {unit}")
                quote = quotes.get(str(row['symbol']).upper(), {})
                if quote.get('status') == 'delayed':
                    stamp = _time(quote.get('quote_time')).astimezone(timezone(timedelta(hours=8)))
                    reason += f"；参考报价（可能延迟），{stamp:%m/%d %H:%M:%S} UTC+8"
                event = {"id": f"{key}:{iso_utc(now)}", "market": row["market"], "symbol": row["symbol"],
                         "name": row["name"], "kind": kind, "title": f"{row['name']} · 触及{label}",
                         "reason_summary": reason, "created_at": iso_utc(now), "quote_time": row.get("quote_time"),
                         "price_label": row.get("price_label"), "value": value, "threshold": threshold,
                         "desktop_notify": settings.get("desktop_notify", True), "notification": "off"}
                if amount_rule:
                    event["currency"] = amount_currency
                new_events.append(event)
                state["last_alert_at"] = iso_utc(now)
                pending = False
            state.update(active=breach or (active and not recovered),
                         pending_alert=pending,
                         status="triggered" if breach else "recovering" if active and not recovered else "watching", reason="")
            states[key] = state
    events = list(reversed(new_events)) + list(previous.get("events") or [])
    return {"states": states, "events": events[:100], "checked_at": iso_utc(now)}, new_events
