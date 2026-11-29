"""Public distribution disclosures, used only to prefill unconfirmed receipts."""
import json
import math
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

_cache = {}


def parse_announcements(data, symbol):
    rows = []
    # Eastmoney uses SH for Shanghai; the portfolio uses Yahoo's SS suffix.
    provider_symbol = symbol[:-3] + ".SH" if symbol.endswith(".SS") else symbol
    for item in (data.get("result") or {}).get("data") or []:
        if item.get("SECUCODE") != provider_symbol:
            continue
        amount = item.get("PRETAX_BONUS_RMB")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount) or amount <= 0:
            continue
        # This provider states the cash distribution per ten shares, in CNY.
        if "10派" not in str(item.get("IMPL_PLAN_PROFILE") or ""):
            continue
        rows.append({"symbol": symbol, "currency": "CNY", "per_share": amount / 10,
                     "notice_date": str(item.get("NOTICE_DATE") or "")[:10],
                     "record_date": str(item.get("EQUITY_RECORD_DATE") or "")[:10],
                     "ex_date": str(item.get("EX_DIVIDEND_DATE") or "")[:10],
                     "payment_date": "", "description": item.get("IMPL_PLAN_PROFILE"),
                     "progress": item.get("ASSIGN_PROGRESS"), "source": "东方财富分红披露",
                     "source_url": "https://data.eastmoney.com/yjfp/detail/" + symbol.split('.')[0] + ".html"})
    return rows


def lookup(market, symbol):
    if market != "CN" or not symbol.endswith((".SS", ".SZ")):
        return {"items": [], "note": "此市场暂未取得可核对的派息公告，可按公司公告填写每股股息；到账仍需确认。"}
    key = (market, symbol)
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < 3600:
        return cached[1]
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get?" + urlencode({
        "reportName": "RPT_SHAREBONUS_DET", "columns": "ALL",
        "filter": '(SECURITY_CODE="' + symbol.split('.')[0] + '")',
        "pageNumber": 1, "pageSize": 5, "sortColumns": "NOTICE_DATE", "sortTypes": "-1",
        "source": "WEB", "client": "WEB"})
    try:
        with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as response:
            data = json.loads(response.read(2_000_000))
        if not data.get("success"):
            raise ValueError("公告来源暂不可用")
        result = {"items": parse_announcements(data, symbol),
                  "note": "按公告税前金额预填；登记日持股数量及实际到账日须核对，除息日不等于到账日。"}
        if len(_cache) >= 200:
            _cache.clear()
        _cache[key] = (time.monotonic(), result)
        return result
    except (OSError, ValueError):
        return {"items": [], "note": "公告读取失败，可稍后重试或按公告填写；不会自动扣减成本。"}
