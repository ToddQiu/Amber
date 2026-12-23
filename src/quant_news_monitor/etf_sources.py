"""Public ETF reads. Never turn missing holdings into an empty portfolio."""

import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote

from .etf_research import disclosure_status, etf_symbol, latest_holdings, parse_import, save_holdings, _SAVE_LOCK
from .etf_issuers import SUPPORTED as ISSUER_FUNDS, fetch_issuer_fund
from .news_transport import NewsHttpClient


_http = NewsHttpClient()
_CHECK_LOCK = threading.RLock()
_LOAD_POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix="etf-disclosures")
ISHARES = {
    "SOXX": "239705/ishares-phlx-semiconductor-etf",
    "IGV": "239771/ishares-expanded-tech-software-sector-etf",
    "IVV": "239726/ishares-core-sp-500-etf",
    "IWM": "239710/ishares-russell-2000-etf",
}
SPDR = {"SPY", "XSW", "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLY", "XLU", "XLB", "XLRE", "XLC", "XBI", "XSD", "KRE"}


def holdings_source(symbol):
    if symbol in ISHARES:
        return f"https://www.ishares.com/us/products/{ISHARES[symbol]}/latest-holdings.csv", ".csv"
    if symbol in SPDR:
        return f"https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{symbol.lower()}.xlsx", ".xlsx"
    return None


def _annotate_disclosure(result, today=None):
    """Attach fresh staleness marking to the returned copy; the stored
    snapshot itself is never rewritten just because time passed."""
    fund = result.get("fund")
    if not fund:
        result["disclosure"] = None
        return result
    status = disclosure_status(fund.get("as_of"), today)
    result["fund"] = {**fund, "age_days": status["age_days"], "stale": status["stale"],
                      "expired": status["expired"], "disclosure_status": status["status"],
                      "disclosure_label": status["label"], "disclosure": status}
    result["disclosure"] = status
    return result


def _stale_warning(result, today=None):
    fund = result.get("fund")
    if not fund:
        return
    status = disclosure_status(fund.get("as_of"), today)
    if status["stale"]:
        age = "日期无效" if status["age_days"] is None else f"报告日 {status['as_of']}，已 {status['age_days']} 个日历日"
        result["warnings"].append(
            f"保留的快照{status['label']}（{age}，阈值 {status['threshold_days']} 日），不计入完整披露。")


def load_etf(ledger, symbol, today=None):
    symbol = etf_symbol(symbol)
    snapshot = latest_holdings(ledger)
    result = {"symbol": symbol, "fund": snapshot["payload"]["funds"].get(symbol), "input_id": snapshot.get("id"),
              "market": None, "warnings": [], "checked_at": datetime.now(timezone.utc).isoformat()}
    if re.fullmatch(r"\d{6}(?:\.(?:SS|SH|SZ))?", symbol):
        return _load_cn_fund(ledger, symbol, result, today)
    # Only the ticker leaves the device; no holdings quantities or personal research.
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}?interval=1d&range=3mo"
        payload = json.loads(_http.fetch(url, timeout=8, ttl=900))
        charts = (payload.get("chart") or {}).get("result") or []
        market = charts[0] if charts else None
        meta = (market or {}).get("meta") or {}
        if meta.get("symbol", "").upper() != symbol or meta.get("instrumentType") not in ({"ETF", "ETN"} if symbol == "GDXU" else {"ETF"}):
            result["warnings"].append("行情来源未确认该代码为 ETF；不套用股票行情，请核对代码。")
        else:
            result["market"] = market
    except (OSError, ValueError, TypeError, KeyError):
        result["warnings"].append("公开行情暂未取得，请稍后刷新；已有持仓仍可分析。")

    source = holdings_source(symbol)
    if source or symbol in ISSUER_FUNDS:
        try:
            if symbol in ISSUER_FUNDS:
                fund = fetch_issuer_fund(symbol, _http, today)
            else:
                url, extension = source
                raw = _http.fetch(url, timeout=10, ttl=21600, max_bytes=1_000_000)
                fund = parse_import(raw, symbol + extension, symbol=symbol, today=today)[symbol]
                fund.update(source_url=url, source="发行商公开持仓", provenance="发行商公开持仓文件；权重未归一化", coverage="full", partial=False)
            with _SAVE_LOCK:
                old = latest_holdings(ledger)["payload"]["funds"].get(symbol)
                # A delayed issuer response must not roll back a newer manual import.
                if not old or fund["as_of"] >= old["as_of"]:
                    if not old or old.get("source_sha256") != fund["source_sha256"]:
                        save_holdings(ledger, {symbol: fund})
                    result["fund"] = old if old and old.get("source_sha256") == fund["source_sha256"] else fund
                else:
                    result["fund"] = old
                    result["warnings"].append("官网文件日期较旧，保留较新的本地持仓。")
                result["input_id"] = latest_holdings(ledger).get("id")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            detail = str(exc) if symbol in ISSUER_FUNDS and isinstance(exc, ValueError) else "发行商持仓暂未取得"
            result["warnings"].append(detail + "；保留已有快照，可导入官方 Excel / CSV。")
            _stale_warning(result, today)
    else:
        result["warnings"].append("该 ETF 尚未接通自动完整持仓来源；可导入官方 Excel / CSV，随后自动计算对比。")
        _stale_warning(result, today)
    return _annotate_disclosure(result, today)


def _load_cn_fund(ledger, symbol, result, today=None):
    # The existing fund adapter validates the product identity and disclosure date.
    from .instrument_fundamentals import fund_evidence
    from .security_master import normalize
    try:
        evidence = fund_evidence(symbol, str(today)[:10] if today else datetime.now(timezone.utc).date().isoformat())
        profile = next((row for row in evidence if row.get("investment_focus")), None)
        if profile:
            result["product"] = {"investment_focus": profile["investment_focus"], "product_source": profile.get("source", ""),
                                 "product_source_url": profile.get("url", ""), "product_as_of": result["checked_at"]}
        report = next((row for row in evidence if row.get("holdings") and row.get("as_of")), None)
        if not report:
            result["warnings"].append("未取得该基金的有效成分披露；保留已有快照，非股票型基金可能没有股票持仓。")
            _stale_warning(result, today)
            return _annotate_disclosure(result, today)
        holdings = []
        for row in report["holdings"]:
            code = row.get("symbol", "")
            market = "CN" if re.fullmatch(r"\d{6}", code) else "HK" if re.fullmatch(r"\d{4,5}", code) else ""
            if market and int(code):
                market, code = normalize(market, code)
            else:
                market = ""
            holdings.append({**row, "symbol": code, "market": market, "type": "stock",
                             "key": f"{market}:{code}" if market else ""})
        digest = hashlib.sha256(json.dumps([report["as_of"], holdings], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        fund = {"symbol": symbol, "market": "CN", "as_of": report["as_of"], "holdings": holdings,
                "source_url": report.get("url", ""), "source_sha256": digest,
                "source": report.get("source", "基金定期披露"), "partial": report.get("coverage") != "full",
                "provenance": report.get("source", "基金定期披露"),
                "coverage": report.get("coverage", "disclosed_top_holdings"),
                "coverage_pct": report.get("coverage_pct", sum(row["weight"] for row in holdings))}
        with _SAVE_LOCK:
            old = latest_holdings(ledger)["payload"]["funds"].get(symbol)
            fuller_same_date = (old and fund["as_of"] == old["as_of"]
                                and fund["coverage"] == "disclosed_top_holdings"
                                and (old.get("coverage") == "full" or len(old.get("holdings", [])) > len(holdings)))
            if fuller_same_date:
                result["fund"] = old
            elif not old or fund["as_of"] >= old["as_of"]:
                if not old or old.get("source_sha256") != digest:
                    save_holdings(ledger, {symbol: fund})
                result["fund"] = old if old and old.get("source_sha256") == digest else fund
            else:
                result["fund"] = old
                result["warnings"].append("新取披露日期较旧，保留已有较新持仓。")
            result["input_id"] = latest_holdings(ledger).get("id")
    except (OSError, ValueError, KeyError, TypeError):
        result["warnings"].append("基金公开披露暂未取得；保留已有快照，稍后自动重试。")
        _stale_warning(result, today)
    return _annotate_disclosure(result, today)


def is_fund_position(position):
    from .security_master import cached_identity
    # Issuer-verified products override legacy imports recorded as plain stock.
    if position.get("market") == "US" and str(position.get("symbol", "")).upper() in ISSUER_FUNDS:
        return True
    try:
        identity = cached_identity(position.get("market", ""), position.get("symbol", "")) or {}
    except ValueError:
        identity = {}
    known_kind = str(identity.get("asset_type", "")).lower()
    if known_kind in {"stock", "reverse_repo", "bond"}:
        return False
    if known_kind in {"etf", "fund", "leveraged_etf", "inverse_etf", "etn"}:
        return True
    kind = str(position.get("asset_type", "")).lower()
    return (bool(position.get("is_etf")) or kind in {"etf", "fund", "leveraged_etf", "inverse_etf", "etn"}
            or position.get("market") == "FUND"
            or position.get("market") == "CN" and bool(re.match(r"^(15|50|51|52|56|58)\d{4}(?:\.|$)", str(position.get("symbol", ""))))
            or bool(re.search(r"\bETF\b|基金", str(position.get("name", "")), re.I)))


def _enrich_industries(fund):
    """Attach sector/industry to disclosure holdings for display.

    Classification comes from the same TradingView public directory used
    for direct positions; results are remembered in memory so repeat
    reads do not refetch. The saved snapshot is never mutated, and a
    holding whose classification cannot be verified stays blank.
    """
    if not isinstance(fund, dict) or not fund.get("holdings"):
        return fund
    from .security_master import cached_identity, remember_profiles
    from .security_profiles import REGIONS, fetch_profiles
    holdings = [dict(row) for row in fund["holdings"]]
    missing = {}
    for row in holdings:
        if row.get("industry") or row.get("type") not in (None, "stock"):
            continue
        market, sep, symbol = str(row.get("key") or "").partition(":")
        if not sep or market not in REGIONS or not symbol:
            continue
        try:
            identity = cached_identity(market, symbol) or {}
        except ValueError:
            identity = {}
        if identity.get("industry"):
            row["sector"] = identity.get("sector")
            row["industry"] = identity["industry"]
        else:
            missing.setdefault(market, set()).add(symbol)
    for market, symbols in missing.items():
        symbols = sorted(symbols)
        for start in range(0, len(symbols), 50):
            try:
                found = fetch_profiles(market, symbols[start:start + 50])
            except Exception:
                continue
            if found:
                remember_profiles(found)
    for row in holdings:
        if row.get("industry"):
            continue
        market, sep, symbol = str(row.get("key") or "").partition(":")
        if not sep or market not in REGIONS:
            continue
        try:
            identity = cached_identity(market, symbol) or {}
        except ValueError:
            continue
        if identity.get("industry"):
            row["sector"] = identity.get("sector")
            row["industry"] = identity["industry"]
    result = {**fund, "holdings": holdings}
    if fund.get("risk_holdings"):
        bare = {key: value for key, value in fund.items() if key != "risk_holdings"}
        result["risk_holdings"] = _enrich_industries(
            {**bare, "holdings": fund["risk_holdings"]})["holdings"]
    return result


def cached_etf(ledger, symbol):
    """Share in-flight disclosure reads across HTTP and analysis workers, per ledger."""
    symbol = etf_symbol(symbol)
    with _CHECK_LOCK:
        checks = getattr(ledger, "_etf_source_checks", None)
        if checks is None:
            checks = ledger._etf_source_checks = {}
        entry = checks.get(symbol)
        if entry and entry[0] > time.monotonic():
            future = entry[1]
        else:
            future = _LOAD_POOL.submit(load_etf, ledger, symbol)
            checks[symbol] = (float("inf"), future)
    try:
        result = future.result()
    except Exception:
        with _CHECK_LOCK:
            if checks.get(symbol, (None, None))[1] is future:
                checks.pop(symbol, None)
        raise
    with _CHECK_LOCK:
        if checks.get(symbol, (None, None))[1] is future and checks[symbol][0] == float("inf"):
            checks[symbol] = (time.monotonic() + (900 if result["warnings"] else 21600), future)
    # Manual imports may have happened while the public read was cached.
    latest = latest_holdings(ledger)
    return _annotate_disclosure(
        {**result, "fund": _enrich_industries(latest["payload"]["funds"].get(symbol, result.get("fund"))), "input_id": latest.get("id")})


def ensure_etf_holdings(ledger, positions):
    """Called by the background portfolio worker; quantities never leave the server."""
    symbols = list(dict.fromkeys(row.get("symbol", "") for row in positions if is_fund_position(row)))
    if not symbols:
        return {}
    # Separate callers from the shared source pool to avoid nested-pool deadlocks.
    with ThreadPoolExecutor(max_workers=min(3, len(symbols))) as callers:
        results = callers.map(lambda symbol: cached_etf(ledger, symbol), symbols)
        return dict(zip(symbols, results))
