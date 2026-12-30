"""Dated public issuer disclosures, with derivative exposure kept explicit."""

import csv
import hashlib
import json
import math
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html import unescape
from urllib.parse import urlsplit

from .etf_research import holding_key, holding_type, parse_import
from .news_transport import NewsHttpClient, retry_delay


SUPPORTED = {"SOXL", "INTW", "GDXU", "BUG", "AIPO", "ARKK"}
_INTW_LOCK = threading.Lock()
_INTW_CACHE = {}


_http = NewsHttpClient()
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


def _day(value):
    match = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", str(value))
    if match:
        month, day, year = map(int, match.groups())
        return date(year, month, day).isoformat()
    return date.fromisoformat(str(value)[:10]).isoformat()


def _dated(value, today):
    day = _day(value)
    if day > today:
        raise ValueError(f"发行商披露日期 {day} 尚未到达，保留已有快照")
    return day


def _plain(value):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", value)).split())


def _row(symbol, name, weight, kind=None):
    symbol, name = str(symbol or "").strip(), str(name or "").strip()
    weight = float(str(weight).replace("%", "").replace(",", ""))
    if not name or not math.isfinite(weight):
        raise ValueError("发行商持仓名称或权重无效")
    kind = kind or holding_type(name, symbol)
    return {"symbol": symbol, "name": name, "weight": weight, "type": kind,
            "key": holding_key(symbol, kind)}


def _fund(symbol, day, holdings, url, raw, *, basis="net_assets", note="发行商公开持仓；使用原始权重，未归一化"):
    if not holdings or len(holdings) > 2000:
        raise ValueError("未取得有效发行商持仓")
    return {"symbol": symbol, "market": "US", "as_of": day, "holdings": holdings,
            "source": "发行商公开披露", "source_url": url, "source_urls": [url],
            "source_sha256": hashlib.sha256(raw).hexdigest(), "provenance": note,
            "weight_basis": basis, "coverage": "full", "partial": False,
            "coverage_pct": sum(row["weight"] for row in holdings) if basis == "net_assets" else None,
            "weight_total_pct": sum(row["weight"] for row in holdings)}


def _soxl(http, today):
    url = "https://www.direxion.com/holdings/SOXL.csv"
    raw = http.fetch(url, timeout=10, ttl=21600, max_bytes=1_000_000)
    lines = raw.decode("utf-8-sig").splitlines()
    if lines[:2] != ["Direxion Daily Semiconductor Bull 3X ETF", "SOXL"]:
        raise ValueError("SOXL 发行商文件身份不匹配")
    start = next(i for i, line in enumerate(lines) if line.startswith('"TradeDate"'))
    rows = list(csv.DictReader(lines[start:]))
    if not rows or any(row.get("AccountTicker") != "SOXL" for row in rows):
        raise ValueError("SOXL 持仓代码不匹配")
    days = {_dated(row["TradeDate"], today) for row in rows}
    if len(days) != 1:
        raise ValueError("SOXL 持仓日期不一致")
    holdings = []
    for row in rows:
        name, ticker = row["SecurityDescription"].strip(), row["StockTicker"].strip()
        kind = "swap" if "SWAP" in name.upper() else "cash" if not ticker and re.search(r"DREYFUS|GOLDMAN|CASH|JP MORGAN 100 US TRSY CAPITAL", name, re.I) else holding_type(name, ticker)
        holdings.append(_row(ticker or row["Cusip"], name, row["HoldingsPercent"], kind))
    return _fund("SOXL", days.pop(), holdings, url, raw, basis="notional_exposure",
                 note="SOXL 每日 3 倍杠杆 ETF；披露包括股票、互换名义敞口及现金，合计可能超过 100%；不按普通资产权重穿透")


def _intw_post(url, day):
    # The issuer's own product page publishes this read-only holdings request.
    # Share it between portfolio and company research; respect provider backoff.
    with _INTW_LOCK:
        now = time.monotonic()
        if _INTW_CACHE.get("next", 0) > now:
            raise OSError("GraniteShares 持仓来源请求退避中")
        if _INTW_CACHE.get("day") == day and _INTW_CACHE.get("expires", 0) > now:
            return _INTW_CACHE["raw"]
        request = urllib.request.Request(url, data=json.dumps({"ticker": "INTW", "dataDate": day}).encode(),
                                         headers={"Content-Type": "application/json", "User-Agent": "QuantNewsMonitor/0.1"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                raise ValueError("发行商持仓响应过大")
            _INTW_CACHE.update(day=day, raw=raw, expires=now + 21600, next=0)
            return raw
        except (OSError, ValueError) as exc:
            delay = retry_delay(exc.headers, fallback=900) if isinstance(exc, urllib.error.HTTPError) else 900
            _INTW_CACHE["next"] = now + delay
            # Do not include the page's signed public request URL in error output.
            raise OSError("GraniteShares 持仓暂未取得，稍后重试") from None


def _intw(http, today):
    url = "https://graniteshares.com/etfs/intw/"
    page = http.fetch(url, timeout=10, ttl=21600, max_bytes=1_000_000).decode("utf-8")
    product = re.search(r"var PRODUCT_ID\s*=\s*(\d+)", page)
    ticker = re.search(r'var TICKER\s*=\s*"([^"]+)"', page)
    request = re.search(r'var HOLDINGS_URL\s*=\s*("[^"]+"\s*\+\s*"[^"]+")\s*;', page)
    if not product or not ticker or ticker[1] != "INTW" or not request:
        raise ValueError("INTW 产品身份或持仓入口未确认")
    endpoint = "".join(json.loads(part) for part in re.findall(r'"[^"]+"', request[1]))
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or parsed.hostname != "knockoutv2.azurewebsites.net" or parsed.path != "/api/ProductHoldings/triggers/When_a_HTTP_request_is_received/invoke":
        raise ValueError("INTW 持仓入口与发行商声明不符")
    snapshot_url = f"https://graniteshares.com/product/{product[1]}/en-us/"
    snapshot = json.loads(http.fetch(snapshot_url, timeout=10, ttl=21600, max_bytes=1_000_000))
    if snapshot.get("Ticker") != "INTW":
        raise ValueError("INTW 每日数据代码不匹配")
    day = _dated(snapshot["NavDate"], today)
    raw = _intw_post(endpoint, day)
    rows = json.loads(raw)
    if not isinstance(rows, list):
        raise ValueError("INTW 持仓响应无效")
    holdings = []
    for row in rows:
        name = row["security"]
        kind = "swap" if "SWAP" in name.upper() else holding_type(name, "")
        holdings.append(_row("", name, float(row["weight"]) * 100, kind))
    return _fund("INTW", day, holdings, url, day.encode() + raw, basis="notional_exposure",
                 note="INTW 每日 2 倍 INTC 敞口 ETF；官方披露为互换及现金，互换不代表实际持有 INTC 股票，不按普通资产权重穿透")


def _gdxu(http, today):
    url = "https://microsectors.com/goldminers/"
    raw = http.fetch(url, timeout=10, ttl=21600, max_bytes=1_000_000)
    page = raw.decode("utf-8")
    if not re.search(r">GDXU<", page) or "3X Leveraged Exposure" not in page or "GDXJ" not in page:
        raise ValueError("GDXU 产品身份未确认")
    table = re.search(r"<ul class=['\"]index-components['\"]>(.*?)</ul>\s*<p>(.*?)</p>", page, re.S)
    if not table:
        raise ValueError("GDXU 未取得基准成分")
    date_match = re.search(r"Components as of SOD\s+(\d{1,2}/\d{1,2}/20\d{2})", table[2])
    if not date_match:
        raise ValueError("GDXU 基准成分日期未确认")
    day = _dated(date_match[1], today)
    names = {"VANECK GOLD MINERS ETF": "GDX", "VANECK JUNIOR GOLD MINERS": "GDXJ"}
    holdings = []
    for weight, name in re.findall(r"<li><strong>([\d.]+)%</strong>\s*(.*?)</li>", table[1], re.S):
        name = _plain(name)
        if name not in names:
            raise ValueError("GDXU 基准成分身份未确认")
        holdings.append(_row(names[name], name, weight, "fund"))
    if {row["symbol"] for row in holdings} != {"GDX", "GDXJ"}:
        raise ValueError("GDXU 基准成分不完整")
    return _fund("GDXU", day, holdings, url, table[0].encode(), basis="index_reference",
                 note="GDXU 为每日 3 倍杠杆 ETN；此表是参考指数中的 GDX/GDXJ 权重，不是 ETN 实际持仓，不用于资产穿透")


def _bug(http, today):
    day = date.fromisoformat(today)
    tried = 0
    while tried < 4:
        if day.weekday() < 5:
            tried += 1
            url = f"https://assets.globalxetfs.com/funds/holdings/bug_full-holdings_{day:%Y%m%d}.csv"
            try:
                raw = http.fetch(url, timeout=10, ttl=21600, max_bytes=1_000_000)
            except OSError as exc:
                # Only a genuinely unpublished day (404) permits the prior-day file.
                cause = exc.__cause__
                if isinstance(cause, urllib.error.HTTPError) and cause.code == 404:
                    day -= timedelta(days=1)
                    continue
                raise
            if raw.decode("utf-8-sig").splitlines()[:1] != ["Global X Cybersecurity ETF"]:
                raise ValueError("BUG 发行商文件身份不匹配")
            fund = parse_import(raw, "BUG.csv", symbol="BUG")["BUG"]
            if _dated(fund["as_of"], today) != day.isoformat():
                raise ValueError("BUG 文件名与披露日期不一致")
            return _fund("BUG", day.isoformat(), fund["holdings"], url, raw)
        day -= timedelta(days=1)
    raise ValueError("BUG 最近四个工作日未发布可用持仓，保留已有快照")


def _aipo(http, today):
    url = "https://www.defianceetfs.com/aipo-full-holdings/"
    raw = http.fetch(url, timeout=10, ttl=21600, max_bytes=1_000_000)
    page = raw.decode("utf-8")
    if not re.search(r'data-slug=["\']aipo["\']', page):
        raise ValueError("AIPO 发行商文件身份不匹配")
    disclosed = re.search(r"Data as of\s+(\d{1,2}/\d{1,2}/20\d{2})", page)
    table = re.search(r'<table\b[^>]*id="table-full-holdings"[^>]*>(.*?)</table>', page, re.S)
    if not disclosed or not table:
        raise ValueError("AIPO 未取得带日期的完整持仓表")
    day = _dated(disclosed[1], today)
    rows = [[_plain(cell) for cell in re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", row, re.S)]
            for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table[1], re.S)]
    if not rows or rows[0] != ["Ticker", "Name", "CUSIP", "ETF Weight", "Shares"]:
        raise ValueError("AIPO 持仓表字段已变更")
    holdings = []
    for row in rows[1:]:
        if len(row) != 5:
            raise ValueError("AIPO 持仓记录不完整")
        holdings.append(_row(row[0], row[1], row[3]))
    return _fund("AIPO", day, holdings, url, (day + table[1]).encode())


SOXX_URL = "https://www.ishares.com/us/products/239705/ishares-phlx-semiconductor-etf/latest-holdings.csv"


def _allocate_semiconductor_swaps(fund, rows, http):
    """Keep the original positions intact and allocate only ICESEMIT swap exposure."""
    swaps = [r for r in rows if r["key"] == "INDEX:ICESEMIT"]
    if not swaps or http is None:
        return rows
    try:
        raw = http.fetch(SOXX_URL, timeout=8, ttl=21600, max_bytes=1_000_000)
        if raw.decode("utf-8-sig").splitlines()[:1] != ["iShares Semiconductor ETF"]:
            return rows
        proxy = parse_import(raw, "SOXX.csv", symbol="SOXX")["SOXX"]
        age = date.fromisoformat(fund["as_of"]) - date.fromisoformat(proxy["as_of"])
        stocks = [r for r in proxy["holdings"] if r["type"] == "stock"]
        keys = {r["key"] for r in stocks}
        total = math.fsum(r["weight"] for r in stocks)
        if (not 0 <= age.days <= 7 or len(stocks) != 30 or len(keys) != 30
                or not 95 <= total <= 105 or any(not r["key"].startswith("US:") or r["weight"] <= 0 for r in stocks)):
            return rows
    except (OSError, ValueError, KeyError, csv.Error, OverflowError):
        return rows
    weight = math.fsum(r["weight"] for r in swaps)
    fund["swap_proxy"] = {"symbol": "SOXX", "as_of": proxy["as_of"], "source_url": SOXX_URL,
                          "stock_weight": total, "swap_weight": weight, "contracts": len(swaps)}
    fund["source_urls"].append(SOXX_URL)
    result = [r for r in rows if r["key"] != "INDEX:ICESEMIT"]
    for stock in stocks:
        share = stock["weight"] / total
        result.append({**_row(stock["symbol"], stock["name"], weight * share, "stock"),
                       "estimated_via": "SOXX", "proxy_share": share})
    return result


def _arkk(http, today):
    url = "https://assets.ark-funds.com/fund-documents/funds-etf-csv/ARK_INNOVATION_ETF_ARKK_HOLDINGS.csv"
    raw = http.fetch(url, timeout=10, ttl=21600, max_bytes=1_000_000)
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
    if not rows or [cell.strip() for cell in rows[0]] != [
            "date", "fund", "company", "ticker", "cusip", "shares",
            "market value ($)", "weight (%)"]:
        raise ValueError("ARKK 发行商文件字段已变更")
    holdings, days = [], set()
    for row in rows[1:]:
        # Data rows carry fund=ARKK; the disclaimer footer after them does not.
        if len(row) != 8 or row[1].strip() != "ARKK":
            continue
        days.add(_dated(row[0].strip(), today))
        name, ticker = row[2].strip(), row[3].strip()
        if re.search(r"TRSY|TREASURY|MONEY MARKET|CASH", name, re.I):
            kind = "cash"
        elif not ticker:
            # Private holdings (e.g. OpenAI, Kalshi) have no ticker; keep
            # them visible as unclassified exposure, never as a stock key.
            kind = "other"
        elif re.search(r"\bETF\b", name, re.I):
            kind = "fund"
        else:
            kind = holding_type(name, ticker)
        holdings.append(_row(ticker or row[4].strip(), name, row[7], kind))
    if len(days) != 1 or len(holdings) < 10:
        raise ValueError("ARKK 持仓日期不一致或记录不完整")
    return _fund("ARKK", days.pop(), holdings, url, raw)


def fetch_issuer_fund(symbol, http, today=None):
    today = today or datetime.now(timezone.utc).date().isoformat()
    try:
        fund = {"SOXL": _soxl, "INTW": _intw, "GDXU": _gdxu, "BUG": _bug, "AIPO": _aipo, "ARKK": _arkk}[symbol](http, today)
        return risk_disclosure(fund, http)
    except (StopIteration, IndexError) as exc:
        raise ValueError("发行商持仓格式已变更，保留已有快照") from exc


def risk_disclosure(fund, http=None):
    """Separate reference exposure from the issuer's actual assets / collateral.

    Only this field is used by the risk view. Account NAV and holdings quantities
    never use it. Unknown derivatives remain visible, not assigned stock weights.
    """
    symbol = fund['symbol']
    rows = []
    if fund['weight_basis'] == 'net_assets':
        # Government money-market fund units are not an operating-company stock.
        for row in fund['holdings']:
            if row['symbol'] == 'FGXXX':
                row.update(type='cash', key='')
        return fund
    if symbol == 'INTW':
        for row in fund['holdings']:
            if row['type'] == 'swap' and re.fullmatch(r'INTC\s+SWAP', row['name'], re.I):
                rows.append({**row, 'key': 'US:INTC', 'symbol': 'INTC', 'name': 'Intel Corp', 'type': 'stock'})
            elif row['type'] != 'cash':
                rows.append(row)
        note = 'INTC 互换名义敞口，已含杠杆，不再乘 2；现金抵押品不重复加入股票敞口。'
    elif symbol == 'SOXL':
        for row in fund['holdings']:
            if row['type'] == 'stock':
                rows.append(row)
            elif row['type'] == 'swap':
                rows.append({**row, 'key': 'INDEX:ICESEMIT' if row['name'] == 'ICESEMI SWAP ASSET LEG' else '',
                             'name': 'NYSE 半导体指数互换' if row['name'] == 'ICESEMI SWAP ASSET LEG' else row['name'], 'type': 'index'})
            elif row['type'] != 'cash':
                rows.append(row)
        rows = _allocate_semiconductor_swaps(fund, rows, http)
        if fund.get('swap_proxy'):
            note = (f"指数互换按 SOXX {fund['swap_proxy']['as_of']} 披露的 30 只股票相对权重估算，"
                    "与实物股票合并。已含杠杆，不再乘 3，现金抵押品不计入。")
        else:
            note = '实物股票及指数互换名义敞口，已含杠杆，不再乘 3；指数互换未分解为股票，现金抵押品不重复计入。'
    elif symbol == 'GDXU':
        rows = [{**row, 'key': 'US:' + row['symbol'], 'weight': row['weight'] * 3} for row in fund['holdings']]
        note = '3 倍日目标 × 官方 GDX/GDXJ 指数权重，仅为参考敞口，不是 ETN 实际持股；尚未展开这两只 ETF 的矿业公司底仓。'
    else:
        return fund
    fund.update(risk_holdings=rows, risk_note=note,
                risk_incomplete=not rows or any(row['type'] != 'stock' or not row['key'] for row in rows))
    # Include calculation semantics in the digest so an old raw snapshot upgrades.
    fund['source_sha256'] = hashlib.sha256(json.dumps(fund, sort_keys=True).encode()).hexdigest()
    return fund
