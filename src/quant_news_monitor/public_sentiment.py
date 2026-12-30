"""Validate public sentiment observations and fetch the SentimenTrader daily series."""
from datetime import datetime, timedelta, timezone
import json
import math
import re
from urllib.request import Request, urlopen

from .news_transport import news_http

PAGE = "https://sentimentrader.com/"


def number(value, score=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("数值无效")
    if score and not 0 <= value <= 100:
        raise ValueError("分数超出0–100")
    return value


def stamp(value, now):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        result = datetime.fromtimestamp(number(value) / 1000, timezone.utc)
    elif isinstance(value, str):
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise ValueError("来源时间缺失")
    if result.tzinfo is None or result > now + timedelta(minutes=2) or result.year < 2000:
        raise ValueError("来源时间无效")
    return result.astimezone(timezone.utc).isoformat()


def homepage_action(html, fetch_script):
    paths = dict.fromkeys(re.findall(r'static/chunks/[^"<>\s\\]+?[.]js', html))
    for path in list(paths)[:24]:
        if any(name in path for name in ("webpack-", "polyfills-", "main-app-")):
            continue
        script = fetch_script(PAGE + "_next/" + path).decode("utf-8")
        if '["model_dumb_money","model_smart_money"]' not in script:
            continue
        # shortcut: this public chart uses a Next server action; fail closed if its bundle contract changes.
        match = re.search(r'cg:function\(\)\{return (\w+)\}\}.{0,300}?let \1=\(0,\w+\.Z\)\("([a-f0-9]{40,64})"\)', script)
        if match:
            return match[2]
    raise ValueError("公开图表入口已变化")


def parse_smart_money(raw, now):
    payload = None
    for line in raw.splitlines():
        if re.match(r"[0-9a-f]+:\[\{", line):
            candidate = json.loads(line.split(":", 1)[1])
            if candidate and isinstance(candidate[0], dict) and "DT" in candidate[0]:
                payload = candidate
                break
    if not isinstance(payload, list) or len(payload) > 400:
        raise ValueError("公开图表没有有效日频序列")
    rows = {}
    for item in payload:
        try:
            date = stamp(item["DT"], now)[:10]
            smart, dumb, spx = (number(item[key]) for key in ("indicator2_Close", "indicator_Close", "Close"))
            if not (0 <= smart <= 1 and 0 <= dumb <= 1 and spx > 0):
                continue
            row = {"date": date, "smart": round(smart * 100, 4), "dumb": round(dumb * 100, 4),
                   "spread": round((smart - dumb) * 100, 4), "spx": spx}
        except (ValueError, TypeError, KeyError, OverflowError, OSError):
            continue
        if date in rows and rows[date] != row:
            raise ValueError("同一日期存在冲突读数")
        rows[date] = row
    history = [rows[key] for key in sorted(rows)]
    if not history:
        raise ValueError("公开图表没有有效读数")
    return {**history[-1], "source_time": history[-1]["date"] + "T00:00:00+00:00",
            "source_url": PAGE, "history": history}


def fetch_smart_money(now):
    fetch_script = lambda url: news_http.fetch(url, timeout=12, ttl=86400, max_bytes=2_000_000)
    html = news_http.fetch(PAGE, timeout=15, ttl=3600, max_bytes=2_000_000).decode("utf-8")
    action = homepage_action(html, fetch_script)
    start = (now - timedelta(days=365)).date().isoformat()
    # Exactly the homepage's one-year SPX + Smart/Dumb Money request, without credentials.
    request = Request(PAGE, data=json.dumps(["SPX", "daily", start, None,
                      ["model_dumb_money", "model_smart_money"]]).encode(),
                      headers={"Next-Action": action, "Accept": "text/x-component",
                               "User-Agent": "Mozilla/5.0 (compatible; STock/1.0; public daily charts)",
                               "Content-Type": "text/plain;charset=UTF-8", "Referer": PAGE,
                               "Origin": PAGE.rstrip("/")})
    with urlopen(request, timeout=20) as response:
        raw = response.read(1_000_001)
        if response.geturl() != PAGE or "text/x-component" not in response.headers.get("Content-Type", "") or len(raw) > 1_000_000:
            raise ValueError("公开图表响应无效")
    return parse_smart_money(raw.decode("utf-8"), now)
