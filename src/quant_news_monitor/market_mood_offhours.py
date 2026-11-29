"""Public exchange prices and a small, source-linked off-hours macro news signal."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
import math
import re
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from .analyzers import assertion_status
from .market_sessions import MARKETS, CalendarUnavailable
from .sources import _fetch_rss, _parse_feed_datetime


FEEDS = (("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
         ("中新网财经", "https://www.chinanews.com.cn/rss/finance.xml"),
         ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
         ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
         ("Google News 中文宏观", "https://news.google.com/rss/search?" + urlencode({
             "q": '(美联储 OR 关税 OR 央行 OR 停火 OR 经济刺激 OR 通胀) when:3d',
             "hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"})),
         ("Google News 全球宏观", "https://news.google.com/rss/search?" + urlencode({
             "q": '(Federal Reserve OR tariffs OR ceasefire OR fiscal stimulus OR inflation) when:3d',
             "hl": "en-US", "gl": "US", "ceid": "US:en"})))
# These are preliminary risk-appetite mechanisms, not company recommendation rules.
EVENTS = (
    ("地缘缓和", 1, .9, r"(?:达成|签署|同意).{0,12}(?:停火|和平协议)|(?:agree\w*|sign\w*|reach\w*).{0,25}(?:ceasefire|peace deal)"),
    ("冲突升级", -1, 1, r"(?:战争|冲突).{0,8}(?:爆发|升级)|(?:发动|遭到).{0,8}(?:空袭|军事打击)|war breaks out|conflict escalat\w*|launch\w*.{0,15}(?:airstrike|missile attack)"),
    ("贸易缓和", 1, .8, r"(?:降低|取消|下调).{0,8}关税|(?:cuts?|cutting|lowers?|removes?|lifts?).{0,16}tariffs?"),
    ("贸易收紧", -1, .8, r"(?:加征|提高|上调).{0,8}关税|(?:raises?|hikes?|imposes?|increases?).{0,16}tariffs?"),
    ("流动性宽松", 1, .65, r"(?:央行|美联储|欧央行).{0,18}(?:降息|降准|扩大购债)|(?:fed|central bank|ecb).{0,30}(?:cuts? rates|cuts? interest rates|easing)"),
    ("流动性收紧", -1, .65, r"(?:央行|美联储|欧央行).{0,18}(?:加息|提高利率|缩表)|(?:fed|central bank|ecb).{0,30}(?:raises? rates|hikes? rates|raises? interest rates|tightening)"),
    ("经济下行", -1, .8, r"(?:经济|经济体).{0,12}(?:陷入衰退|衰退加剧)|econom\w*.{0,25}(?:enters? recession|contracts? sharply)"),
    ("财政支持", 1, .65, r"(?:宣布|推出|通过).{0,15}(?:财政刺激|经济刺激计划)|(?:announc\w*|approv\w*|launch\w*).{0,25}(?:fiscal stimulus|stimulus package)"),
    ("系统风险", -1, .9, r"银行挤兑|系统性金融危机|bank run\b|systemic financial crisis"),
)
METHOD = ("休市情绪 v1：四地股市常规交易时段都结束后自动切换；"
          "BTC/USDT占40%、ETH/USDT占20%、休市后重要新闻占40%。"
          "加密分 = 50 + 50 × [70% × tanh(24小时涨跌幅百分数 ÷ 4) + 30% × 24小时区间位置]。"
          "新闻只取本次休市后且72小时以内最多5条不重复的宏观事件，按影响强度、判断依据和12小时半衰期加权；"
          "新闻分 = 50 + 50 × 加权方向和 ÷ max(3, 权重和)。"
          "疑问、否认和历史报道不计方向，条件或观点只按较低权重作初步判断。"
          "行情超过120秒或新闻采集超过15分钟不计入，缺失项重新分配权重，至少两项有效才出总分。"
          "这是风险偏好参考，不代表股票正在交易，也不是开盘涨跌预测；交易所成交行情不等于链上资金流。"
          "2026-11-21加密子模型历史检验：最终52个周末样本与四市场次日盘中收益IC为+0.0652，"
          "95%区间跨零，未证明预测能力；新闻和社交权重尚无足量历史可校准。")


def closed_since(now, calendar):
    try:
        for market, info in MARKETS.items():
            session = calendar.session(market, now.astimezone(ZoneInfo(info["timezone"])).date())
            if session and session.open <= now < session.close:
                return None
        return max(calendar.last_completed(market, now).close for market in MARKETS)
    except CalendarUnavailable:
        return None


def price_signal(price, previous, high=None, low=None, *, scale=2., momentum_weight=.7):
    """Shared live/replay formula; the caller validates quote age and identity."""
    signal = math.tanh((price / previous - 1) * 100 / scale)
    if high is not None and low is not None and 0 < low < high and low <= price <= high:
        signal = momentum_weight * signal + (1-momentum_weight) * (2*(price-low)/(high-low)-1)
    return signal


def _finite(value):
    if isinstance(value, bool):
        raise ValueError("无效行情数值")
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise ValueError("无效行情数值")
    return result


def _request_json(url, *, timeout_seconds):
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}), timeout=timeout_seconds) as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError("行情响应过大")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("行情格式不符")
    return payload


def crypto_quote(coin):
    if coin not in {"BTC", "ETH"}:
        raise ValueError("不支持的情绪参考币种")
    for provider in ("Binance", "OKX"):
        try:
            if provider == "Binance":
                row = _request_json(f"https://data-api.binance.vision/api/v3/ticker/24hr?symbol={coin}USDT", timeout_seconds=5)
                if row["symbol"] != coin + "USDT":
                    raise ValueError("币种不符")
                price, previous, high, low, stamp = (row[k] for k in ("lastPrice", "openPrice", "highPrice", "lowPrice", "closeTime"))
            else:
                response = _request_json(f"https://www.okx.com/api/v5/market/ticker?instId={coin}-USDT", timeout_seconds=5)
                row = response["data"][0]
                if response["code"] != "0" or row["instType"] != "SPOT" or row["instId"] != coin + "-USDT":
                    raise ValueError("币种不符")
                price, previous, high, low, stamp = (row[k] for k in ("last", "open24h", "high24h", "low24h", "ts"))
            price, previous, high, low = map(_finite, (price, previous, high, low))
            clock = datetime.fromtimestamp(_finite(stamp) / 1000, timezone.utc)
            if not -2 <= (datetime.now(timezone.utc) - clock).total_seconds() <= 120 or not low <= price <= high:
                raise ValueError("行情过期或区间不符")
            return {"symbol": coin + "/USDT", "price": price, "previous_close": previous,
                    "day_high": high, "day_low": low, "quote_time": clock.isoformat(), "source": provider}
        except (OSError, ValueError, KeyError, IndexError, TypeError, OverflowError):
            continue
    return {}


def fetch_news():
    rows, sources, health = [], [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [(name, pool.submit(_fetch_rss, url, name, 6, cache_seconds=300)) for name, url in FEEDS]
        for name, job in jobs:
            try:
                batch = job.result()[:60]
                rows.extend(batch)
                sources.append(name)
                health.append({"source": name, "status": "connected", "count": len(batch)})
            except Exception:
                health.append({"source": name, "status": "unavailable", "count": 0})
    return {"articles": rows, "sources": sources, "health": health,
            "fetched_at": datetime.now(timezone.utc).isoformat() if sources else None}


def news_signal(news, since, now):
    fetched = _parse_feed_datetime(news.get("fetched_at"))
    if not news.get("sources") or not 0 <= (now - fetched).total_seconds() <= 900:
        return None, [], "新闻源暂不可用"
    articles = []
    for row in sorted(news.get("articles", []), key=lambda r: _parse_feed_datetime(r.get("published_at")), reverse=True):
        stamp = _parse_feed_datetime(row.get("published_at"))
        if not max(since, now - timedelta(hours=72)) <= stamp <= now:
            continue
        title, summary = str(row.get("title", "")), str(row.get("summary", ""))
        text = title + "。" + summary
        matches = [(label, direction, strength) for label, direction, strength, pattern in EVENTS if re.search(pattern, text, re.I)]
        if not matches:
            continue
        normalized = re.sub(r"\W+", "", title.casefold())
        if any(row.get("url") and row["url"] == a["url"] or SequenceMatcher(None, normalized, a["normalized"]).ratio() >= .8 for a in articles):
            continue
        status = assertion_status(text)
        if re.search(r"[?？]", title):
            status = "question"
        if re.search(r"不预设|未决定|尚未决定|无意|不打算", text):
            status = "negated"
        expectation = bool(re.search(r"预期|押注|有望|预测|概率|\bexpect\w*|\bbets? on|\bprobability\b", text, re.I))
        concrete = bool(re.search(r"宣布|决定|通过|达成|签署|重启|\d+.{0,4}基点|\bannounc\w*|\bapprov\w*|\bsign\w*|\braises?\b|\bcuts?\b|\blaunch\w*|\benters?\b|\bbreaks? out", text, re.I))
        confidence = .55 if status == "asserted" and concrete and not expectation else .2 if status in {"asserted", "conditional", "opinion"} else 0
        direction = sum(d * s for _, d, s in matches) / len(matches)
        weight = confidence * 2 ** (-(now - stamp).total_seconds() / (12 * 3600))
        actor = next((name for name, pattern in (("Fed", r"美联储|\bfed\b|federal reserve"), ("ECB", r"欧央行|欧洲央行|\becb\b"),
                         ("PBOC", r"中国央行|人民银行|\bpboc\b")) if re.search(pattern, text, re.I)), "global")
        articles.append({"title": title, "url": row.get("url", ""), "source": row.get("source", ""),
                         "published_at": stamp.isoformat(), "normalized": normalized,
                         "event_key": (actor, tuple(sorted(label for label, _, _ in matches))),
                         "direction": direction, "weight": weight, "importance": max(s for _, _, s in matches),
                         "judgment": "未计分：疑问、否认或证据无效" if not weight else ("初步偏多" if direction > 0 else "初步偏空" if direction < 0 else "正反线索并存") + (" · 低权重线索" if confidence < .55 else ""),
                         "reason": "、".join(dict.fromkeys(label for label, _, _ in matches))})
    articles.sort(key=lambda a: (a["importance"] * a["weight"], a["published_at"]), reverse=True)
    selected, events = [], set()
    for article in articles:
        if article["event_key"] not in events:
            events.add(article["event_key"])
            selected.append(article)
        if len(selected) == 5:
            break
    valid = [a for a in selected if a["weight"] > 0]
    score = 50 + 50 * sum(a["direction"] * a["weight"] for a in valid) / max(3, sum(a["weight"] for a in valid)) if valid else None
    return score, [{k:v for k,v in a.items() if k not in {"normalized", "event_key"}} for a in selected], "初步判断" if valid else "暂无可判向的重要新闻"


def calculate_offhours(crypto, news, since, now):
    components = []
    for coin, weight in (("BTC", 40), ("ETH", 20)):
        row = crypto.get(coin) or {}
        item = {"market_name": "加密市场", "name": coin, "symbol": coin + "/USDT", "source": row.get("source"),
                "quote_time": row.get("quote_time"), "score": None, "weight": weight, "status": "暂无实时行情"}
        try:
            clock = datetime.fromisoformat(row["quote_time"])
            price, previous, high, low = (row[k] for k in ("price", "previous_close", "day_high", "day_low"))
            if not -2 <= (now - clock).total_seconds() <= 120:
                raise ValueError("过期")
            change = (price / previous - 1) * 100
            signal = price_signal(price, previous, high, low, scale=4.)
            item.update(score=50 + 50 * signal, change_pct=round(change, 4), status="24小时行情", factors="24小时涨跌幅70% + 区间位置30%")
        except (KeyError, ValueError, TypeError, ZeroDivisionError):
            pass
        components.append(item)
    news_score, articles, news_status = news_signal(news, since, now)
    components.append({"market_name": "重要新闻", "name": "休市新闻流", "symbol": f"{len(articles)}条", "source": " / ".join(news.get("sources") or []),
                       "quote_time": news.get("fetched_at"), "score": news_score, "weight": 40, "status": news_status,
                       "factors": "最多5条 · 12小时半衰期 · 本地规则初判"})
    valid = [c for c in components if c["score"] is not None]
    total_weight = sum(c["weight"] for c in valid)
    score = round(sum(c["weight"] * c["score"] for c in valid) / total_weight, 1) if len(valid) >= 2 else None
    for item in components:
        item["weight"] = round(100 * item["weight"] / total_weight, 2) if item in valid and score is not None else 0
        if item["score"] is not None:
            item["score"] = round(item["score"], 1)
    return {"score": score, "coverage": len(valid), "total": 3, "components": components, "articles": articles,
            "news_sources": news.get("health", []),
            "basis": "休市情绪 · 数据不足" if score is None else "休市情绪" if news_score is not None else "休市情绪 · 仅加密参考",
            "mode": "offhours", "since": since.isoformat(), "method": METHOD, "as_of": now.isoformat(), "version": 2}
