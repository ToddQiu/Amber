"""Shared, public-price-only market mood; no account data or model API calls."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import math
import hashlib
import json
import logging
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo

from .index_catalog import INDEX_CATALOG
from .index_monitor import _fetch_index_quote
from .index_references import fetch_index_reference, evaluate_reference
from .market_sessions import MARKETS, SessionCalendar, CalendarUnavailable
from .public_quotes import fetch_tencent_quote
from .market_mood_offhours import closed_since, crypto_quote, fetch_news, calculate_offhours, price_signal
from .mood_cnn import combine


BENCHMARKS = (("CN", "000300.SS", "沪深300"), ("HK", "^HSI", "恒生指数"),
              ("US", "^IXIC", "纳斯达克综合指数"), ("KR", "^KS11", "韩国综合指数"))
CALENDAR = SessionCalendar()
METHOD = ("价格情绪 v1：A股、港股、美股、韩股各占25%。单市场信号 = "
          "70% × tanh(涨跌幅百分数 ÷ 2) + 30% × 日内位置；日内位置 = "
          "2 × (现价−日低) ÷ (日高−日低) − 1。没有有效日内区间时只用涨跌幅。"
          "总分 = 50 + 50 × 有效市场信号均值。0–20明显偏空、20–40偏空、40–60中性、"
          "60–80偏多、80–100明显偏多。缺失市场剔除后重新等权，少于两个市场不出总分。"
          "盘中仅接纳来源标明实时且不超过120秒的行情；休市采用最近交易日收盘参考。"
          "美股常规盘外优先使用实时纳指CFD，并标明替代品种。"
          "这是固定参数的价格强弱指标，不是涨跌概率。2026-11-21价格子模型历史检验："
          "最终245个日常样本与四市场次日盘中收益IC为−0.1534，未发现稳定正向预测能力，保留原参数；"
          "未覆盖新闻、社交和历史盘中CFD，不等同于完整实时指标验证。")


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def _label(score):
    return "数据不足" if score is None else "明显偏空" if score < 20 else "偏空" if score < 40 else "中性" if score < 60 else "偏多" if score < 80 else "明显偏多"


def _quote(market, symbol):
    if market in {"CN", "HK"}:
        row = fetch_tencent_quote(market, symbol, 5)
        return {**row, "delay_seconds": 0 if row["status"] == "live" else None}
    definition = next(d for d in INDEX_CATALOG if d["symbol"] == symbol)
    if market == "US":
        now = datetime.now(timezone.utc)
        session = CALENDAR.session("US", now.astimezone(ZoneInfo("America/New_York")).date())
        if not session or not session.open <= now < session.close:
            try:
                reference = fetch_index_reference("NQ.CFD", 5, now)
                checked = evaluate_reference({"session_state": "closed"}, reference, datetime.now(timezone.utc))
                if checked.get("active"):
                    return {**reference, "name": "纳指CFD", "proxy": True}
            except (OSError, ValueError, KeyError, TypeError):
                pass
    return _fetch_index_quote(definition, 5)


def _usable(market, row, now, calendar):
    if row.get("error"):
        return "来源暂不可用"
    try:
        stamp = datetime.fromisoformat(str(row.get("quote_time")).replace("Z", "+00:00"))
        if stamp.tzinfo is None or stamp > now + timedelta(seconds=2):
            return "时间无效"
        if row.get("proxy"):
            checked = evaluate_reference({"session_state": "closed"}, row, now)
            return "实时参考" if checked.get("active") else "参考行情过期"
        local = now.astimezone(ZoneInfo(MARKETS[market]["timezone"]))
        session = calendar.session(market, local.date())
        lunch_start = 1130 if market == "CN" else 1200
        lunch = market in {"CN", "HK"} and lunch_start <= local.hour * 100 + local.minute < 1300
        if session and session.open <= now < session.close:
            if lunch:
                start = local.replace(hour=lunch_start // 100, minute=lunch_start % 100, second=0, microsecond=0)
                return "午休参考" if start - timedelta(minutes=2) <= stamp <= now else "午休行情过期"
            if row.get("delay_seconds") != 0:
                return "非实时行情"
            return "实时" if stamp >= session.open and (now - stamp).total_seconds() <= 120 else "行情过期"
        closed = calendar.last_completed(market, now)
        day = stamp.astimezone(ZoneInfo(MARKETS[market]["timezone"])).date()
        return "收盘参考" if day == closed.date and stamp >= closed.close - timedelta(minutes=2) else "收盘行情过期"
    except (ValueError, TypeError, CalendarUnavailable, OverflowError):
        return "时间或日历不可用"


def calculate(quotes, now=None, calendar=CALENDAR):
    now = now or datetime.now(timezone.utc)
    components = []
    for market, symbol, name in BENCHMARKS:
        row = quotes.get(market) or {}
        item = {"market": market, "market_name": MARKETS[market]["name"], "symbol": row.get("symbol", symbol),
                "name": "纳指CFD" if row.get("proxy") else name, "source": row.get("source"),
                "quote_time": row.get("quote_time"), "score": None, "weight": 0,
                "status": _usable(market, row, now, calendar) if row else "暂无行情"}
        price, previous = _number(row.get("price")), _number(row.get("previous_close"))
        if item["status"] in {"实时", "实时参考", "午休参考", "收盘参考"}:
            if price is None or previous is None or min(price, previous) <= 0:
                item["status"] = "价格或前收缺失"
            else:
                change = (price / previous - 1) * 100
                high, low = _number(row.get("day_high")), _number(row.get("day_low"))
                has_range = high is not None and low is not None and 0 < low < high and low <= price <= high
                signal = price_signal(price, previous, high, low)
                item.update(score=50 + 50 * signal, change_pct=round(change, 4),
                            factors="涨跌幅70% + 日内位置30%" if has_range else "涨跌幅100%")
        components.append(item)
    valid = [item for item in components if item["score"] is not None]
    score = round(sum(item["score"] for item in valid) / len(valid), 1) if len(valid) >= 2 else None
    for item in valid:
        item.update(score=round(item["score"], 1), weight=round(100 / len(valid), 2) if score is not None else 0)
    return {"score": score, "label": _label(score), "coverage": len(valid), "total": 4, "components": components,
            "as_of": now.isoformat(), "method": METHOD, "version": 1,
            "basis": "收盘参考" if valid and all(i["status"] == "收盘参考" for i in valid) else "含收盘参考" if any(i["status"] == "收盘参考" for i in valid) else "盘中行情" if valid else "暂无行情"}


def archive_snapshot(path, now, quotes, crypto, news, result):
    """Keep first-observed article versions and five-minute public snapshots, never backdate."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    encode = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS observations (
                fingerprint TEXT PRIMARY KEY, observed_at TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS snapshots (
                bucket INTEGER PRIMARY KEY, observed_at TEXT NOT NULL, payload TEXT NOT NULL);
        """)
        fingerprints = []
        for row in news.get("articles", []):
            payload = encode(row)
            key = hashlib.sha256(payload.encode()).hexdigest()
            fingerprints.append(key)
            db.execute("INSERT OR IGNORE INTO observations VALUES (?,?,?)", (key, now.isoformat(), payload))
        payload = {"quotes": quotes, "crypto": crypto, "news": {k:v for k,v in news.items() if k != "articles"},
                   "news_versions": fingerprints, "result": result}
        db.execute("INSERT OR IGNORE INTO snapshots VALUES (?,?,?)", (int(now.timestamp())//300, now.isoformat(), encode(payload)))


class MarketMood:
    """One bounded refresh for all accounts, triggered only while the UI is used."""
    def __init__(self):
        self.lock = threading.Lock()
        self.quotes = {}
        self.pending = False
        self.last_started = -math.inf
        self.crypto = {}
        self.news = {}
        self.news_started = -math.inf
        self.calendar_ready = False
        self.archive_path = None
        self.last_archived = -math.inf
        self.archive_status = "not_started"
        self.daily_sentiment = None

    def snapshot(self, archive_path=None, daily_sentiment=None):
        with self.lock:
            if archive_path is not None and self.archive_path is None:
                self.archive_path = Path(archive_path)
            if daily_sentiment is not None:
                self.daily_sentiment = daily_sentiment
            if not self.pending and time.monotonic() - self.last_started >= 30:
                self.pending = True
                self.last_started = time.monotonic()
                threading.Thread(target=self.refresh, daemon=True).start()
            quotes, pending = dict(self.quotes), self.pending
            crypto, news, ready = dict(self.crypto), dict(self.news), self.calendar_ready
            daily = self.daily_sentiment
        now = datetime.now(timezone.utc)
        since = closed_since(now, CALENDAR) if ready else None
        result = calculate(quotes, now)
        if since is not None:
            closed = calculate_offhours(crypto, news, since, now)
            result = {**closed, "label": _label(closed["score"]), "stock_reference": result}
        if daily is not None:
            result = combine(result, daily, now)
        return {**result, "refreshing": pending, "archive_status": self.archive_status}

    def refresh(self):
        quotes = {}
        crypto, news = {}, self.news
        try:
            since = closed_since(datetime.now(timezone.utc), CALENDAR)
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [(market, pool.submit(_quote, market, symbol)) for market, symbol, _ in BENCHMARKS]
                crypto_jobs = [(coin, pool.submit(crypto_quote, coin)) for coin in ("BTC", "ETH")] if since is not None else []
                news_job = None
                if since is not None and time.monotonic() - self.news_started >= 300:
                    self.news_started = time.monotonic()
                    news_job = pool.submit(fetch_news)
                for market, future in futures:
                    try:
                        quotes[market] = future.result()
                    except Exception:
                        quotes[market] = {"error": True}
                for coin, future in crypto_jobs:
                    try:
                        crypto[coin] = future.result()
                    except Exception:
                        crypto[coin] = {}
                if news_job is not None:
                    try:
                        news = news_job.result()
                    except Exception:
                        news = {}
        finally:
            now = datetime.now(timezone.utc)
            if self.archive_path is not None and time.monotonic() - self.last_archived >= 300:
                try:
                    result = calculate(quotes, now)
                    since = closed_since(now, CALENDAR)
                    if since is not None:
                        closed = calculate_offhours(crypto, news, since, now)
                        result = {**closed, "label": _label(closed["score"]), "stock_reference": result}
                    with self.lock:
                        daily = self.daily_sentiment
                    if daily is not None:
                        result = combine(result, daily, now)
                        result['daily_sentiment'] = daily
                    archive_snapshot(self.archive_path, now, quotes, crypto, news, result)
                    self.last_archived = time.monotonic()
                    self.archive_status = "recording"
                except (OSError, sqlite3.Error, ValueError, TypeError):
                    self.archive_status = "error"
                    logging.getLogger(__name__).exception("Market mood archive failed")
            with self.lock:
                self.quotes = quotes
                self.crypto, self.news, self.calendar_ready = crypto, news, True
                self.pending = False


MONITOR = MarketMood()


def public_snapshot(collector, archive_path):
    daily = collector.snapshot()
    result = MONITOR.snapshot(archive_path, daily_sentiment=daily)
    result["daily_sentiment"] = daily
    return result
