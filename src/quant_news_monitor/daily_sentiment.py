"""Daily public CNN webpage observations with original source and capture times."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import copy
import json
import logging
import math
from pathlib import Path
import sqlite3
import threading
from zoneinfo import ZoneInfo

from .news_transport import news_http

PAGE = "https://edition.cnn.com/markets/fear-and-greed"
# Public data-data-url used by PAGE's charts; no account, API key or subscription.
DATA = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata"
SMART_PAGE = "https://sentimentrader.com/education/sentiment-indicator/smart-money-confidence"
ZONE = ZoneInfo("Asia/Shanghai")
PARTS = (
    ("market_momentum_sp500", "市场动量", "标普500相对125日均线", "点"),
    ("stock_price_strength", "股价强度", "NYSE 52周新高与新低", "来源原值"),
    ("stock_price_breadth", "市场广度", "McClellan成交量累加指数", "来源原值"),
    ("put_call_options", "期权情绪", "5日平均看跌／看涨期权比", "倍"),
    ("market_volatility_vix", "波动率", "VIX相对50日均线", "点"),
    ("safe_haven_demand", "避险需求", "股票与国债20日回报差", "百分点"),
    ("junk_bond_demand", "信用风险偏好", "高收益债信用利差", "百分点"),
)
RATINGS = {"extreme fear": "极度恐惧", "fear": "恐惧", "neutral": "中性",
           "greed": "贪婪", "extreme greed": "极度贪婪"}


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


def parse_cnn(payload, now):
    main = payload["fear_and_greed"]
    result = {"score": number(main["score"], True), "source_time": stamp(main["timestamp"], now),
              "rating": RATINGS.get(main.get("rating"), "未分类"), "parts": [], "source_url": PAGE}
    for key in ("previous_close", "previous_1_week", "previous_1_month", "previous_1_year"):
        try:
            result[key] = number(main.get(key), True)
        except ValueError:
            result[key] = None
    for key, name, description, unit in PARTS:
        part = {"id": key, "name": name, "description": description, "unit": unit, "score": None}
        try:
            item = payload[key]
            part.update(score=number(item["score"], True), source_time=stamp(item["timestamp"], now),
                        rating=RATINGS.get(item.get("rating"), "未分类"))
            points = []
            for point in item.get("data", []):
                try:
                    points.append((stamp(point["x"], now), number(point["y"])))
                except (ValueError, TypeError, KeyError, OverflowError, OSError):
                    continue
            if points:
                when, value = max(points)
                part.update(raw_value=value, raw_time=when)
        except (ValueError, TypeError, KeyError, OverflowError, OSError):
            part.update(score=None, rating="缺失")
        result["parts"].append(part)
    history = {}
    for point in payload.get("fear_and_greed_historical", {}).get("data", []):
        try:
            when = stamp(point["x"], now)
            history[when[:10]] = {"date": when[:10], "score": number(point["y"], True)}
        except (ValueError, TypeError, KeyError, OverflowError, OSError):
            continue
    result["history"] = [history[key] for key in sorted(history)][-370:]
    return result


def fetch_cnn(now):
    payload = news_http.fetch(DATA, timeout=15, ttl=0, max_bytes=2_000_000,
                              headers={"Accept": "application/json", "Referer": PAGE})
    return parse_cnn(json.loads(payload), now)


def daily_slot(now):
    """07:15 Beijing daily, after both winter and summer US closes."""
    local = now.astimezone(ZONE)
    cutoff = local.replace(hour=7, minute=15, second=0, microsecond=0)
    if local < cutoff:
        cutoff -= timedelta(days=1)
    return cutoff.date().isoformat(), (cutoff + timedelta(days=1)).astimezone(timezone.utc)


class DailySentiment:
    def __init__(self, path, *, enabled=True, source="cnn"):
        self.path = Path(path)
        self.enabled = enabled
        self.source = source
        self.smart = DailySentiment(self.path.with_name("smart_money.db"), enabled=enabled, source="smart_money") if source == "cnn" else None
        self.lock = threading.RLock()
        self.pending = False
        self.loaded = False
        self.state = {}
        self.cnn = None
        self.history = []
        self.next_check = datetime.min.replace(tzinfo=timezone.utc)

    def _load(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS daily_snapshots (
                    slot TEXT PRIMARY KEY, captured_at TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS collector_state (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
            """)
            rows = db.execute("SELECT captured_at,payload FROM daily_snapshots ORDER BY slot DESC LIMIT 30").fetchall()
            self.history = [{"captured_at": time, **json.loads(data)} for time, data in rows]
            self.cnn = self.history[0] if self.history else None
            row = db.execute("SELECT payload FROM collector_state WHERE id=1").fetchone()
            self.state = json.loads(row[0]) if row else {}
        self.loaded = True

    def schedule(self, now=None):
        now = now or datetime.now(timezone.utc)
        if self.smart:
            self.smart.schedule(now)
        with self.lock:
            if not self.enabled or self.pending or now < self.next_check:
                return
            try:
                if not self.loaded:
                    self._load()
                slot, next_day = daily_slot(now)
                same = self.state.get("slot") == slot
                if same and (self.state.get("success") or self.state.get("attempts", 0) >= 3):
                    self.next_check = next_day
                    return
                if same and self.state.get("retry_at") and now < datetime.fromisoformat(self.state["retry_at"]):
                    self.next_check = datetime.fromisoformat(self.state["retry_at"])
                    return
                self.pending = True
                threading.Thread(target=self.collect, args=(now,), name="daily-public-sentiment", daemon=True).start()
            except (OSError, sqlite3.Error, ValueError, TypeError):
                self.state["error"] = "每日情绪档案暂不可用"
                self.next_check = now + timedelta(hours=1)
                logging.getLogger(__name__).exception("Daily sentiment schedule failed")

    def collect(self, now):
        slot, next_day = daily_slot(now)
        try:
            if self.source == "smart_money":
                from .public_sentiment import fetch_smart_money
                cnn, error = fetch_smart_money(now), None
            else:
                cnn, error = fetch_cnn(now), None
        except Exception:
            cnn, error = None, f"{'SentimenTrader' if self.source == 'smart_money' else 'CNN'} 网页数据暂不可用，保留上次采集值"
            logging.getLogger(__name__).warning("%s daily webpage collection failed", self.source, exc_info=True)
        with self.lock:
            attempts = self.state.get("attempts", 0) + 1 if self.state.get("slot") == slot else 1
            state = {"slot": slot, "attempts": attempts, "success": cnn is not None,
                     "checked_at": now.isoformat(), "error": error,
                     "retry_at": (next_day if cnn is not None or attempts >= 3 else now + timedelta(hours=1)).isoformat()}
            try:
                with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
                    if cnn is not None:
                        db.execute("INSERT OR IGNORE INTO daily_snapshots VALUES (?,?,?)",
                                   (slot, now.isoformat(), json.dumps(cnn, ensure_ascii=False, allow_nan=False)))
                    db.execute("INSERT OR REPLACE INTO collector_state VALUES (1,?)", (json.dumps(state, ensure_ascii=False),))
                self.state = state
                self.next_check = datetime.fromisoformat(state["retry_at"])
                if cnn is not None:
                    self._load()
            except (OSError, sqlite3.Error, ValueError):
                self.state["error"] = "每日情绪档案保存失败"
                self.next_check = now + timedelta(hours=1)
                logging.getLogger(__name__).exception("Daily sentiment archive failed")
            finally:
                self.pending = False

    def snapshot(self, now=None, *, curves=False):
        now = now or datetime.now(timezone.utc)
        self.schedule(now)
        with self.lock:
            cnn = copy.deepcopy(self.cnn)
            if cnn:
                cnn["stale"] = now - datetime.fromisoformat(cnn["source_time"]) > timedelta(days=4)
            if self.source == "smart_money":
                if cnn and not curves:
                    cnn.pop("history", None)
                return {"status": "ready" if cnn else "unavailable", "data": cnn,
                        "refreshing": self.pending, "error": self.state.get("error"),
                        "checked_at": self.state.get("checked_at"), "next_check": self.state.get("retry_at"),
                        "source_url": "https://sentimentrader.com/",
                        "message": "首页公开日频图表" if cnn else "等待首次采集首页公开日频图表。"}
            if cnn:
                if curves and not cnn.get("history"):
                    cnn["history"] = sorted({row["source_time"][:10]: {"date": row["source_time"][:10], "score": row["score"]} for row in self.history}.values(), key=lambda row: row["date"])
                elif not curves:
                    cnn.pop("history", None)
            return {"cnn": cnn, "refreshing": self.pending, "error": self.state.get("error"),
                    "checked_at": self.state.get("checked_at"), "next_check": self.state.get("retry_at"),
                    "history": [{"source_time": row["source_time"], "captured_at": row["captured_at"],
                                 "score": row["score"]} for row in self.history],
                    "schedule": "每日北京时间07:15采集；首次启动补采，失败每小时重试、每天最多3次。",
                    "method": "CNN总分仅作为一个输入；七分项用于解释，不额外计权。",
                    "smart_money": self.smart.snapshot(now, curves=curves)}
