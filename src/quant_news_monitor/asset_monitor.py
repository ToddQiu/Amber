from __future__ import annotations

import copy
import json
import math
import re
import statistics
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .analyzers import Analyzer, select_analyzer
from .config import load_config
from .market_scanner import (
    _child_text,
    _direct_news_url,
    _feed_datetime,
    _looks_like_article,
    _source_from_url,
)
from .models import NewsItem, iso_utc, news_event_key, utc_now
from .sources import _fetch_rss, _parse_feed_datetime
from .system_notifier import WindowsSystemNotifier
from .research_ledger import ResearchLedger, RecordingAnalyzer
from .news_transport import news_http
from .startup_cache import SnapshotStore


from .asset_quotes import *  # noqa: F401,F403
from .asset_quotes import _treasury_reference
from .asset_quotes import _NextDataParser, _bar_at_or_before, _clamp, _cnbc_live_asset, _delayed_analysis_unavailable, _delayed_quote_status, _fetch_btc_market_data, _fetch_delayed_market_data, _fetch_gold_market_data, _fetch_oil_market_data, _fetch_treasury_market_data, _market_data_from_bars, _merge_live_price, _oil_perpetual_reference, _parse_iso_datetime, _percent_change, _read_json, _return_for_minutes, _uso_reference, _wti_streaming_quote
from .asset_signals import *  # noqa: F401,F403
from .asset_signals import _aggregate_news, _analysis_unavailable, _article_quality, _asset_alert_candidate, _asset_anomaly_metrics, _asset_event_category, _asset_event_label, _build_probabilities, _canonical_url_key, _clean_article_url, _collect_and_analyze_news, _contains_asset_term, _contains_pattern, _deduplicate_asset_articles, _ema, _fetch_asset_news, _fetch_bing_asset_news, _fetch_direct_feed_news, _fetch_nation_gold_policy_news, _headline_actions, _live_analysis_unavailable, _looks_like_gold_company_news, _momentum_scale, _news_direction, _normalized_story_title, _oil_inventory_text, _oil_news_direction, _oil_news_reason, _oil_rule_evidence, _parse_nation_gold_policy_page, _probability_drivers, _publisher_weight, _realized_volatility, _rsi, _same_news_story, _select_asset_articles, _sensitive_macro_event, _serialize_market_data, _strip_html, _treasury_news_direction, _trend_signal


class CrossAssetMonitor:
    def __init__(
        self,
        config_path: str | Path,
        *,
        price_interval_seconds: int = PRICE_INTERVAL_SECONDS,
        news_interval_seconds: int = NEWS_INTERVAL_SECONDS,
        timeout_seconds: int = 15,
        system_notifications_enabled: bool = True,
        system_notifier: WindowsSystemNotifier | None = None,
        ledger: ResearchLedger | None = None,
        snapshot_store: SnapshotStore | None = None,
    ):
        self.config_path = Path(config_path).resolve()
        self.ledger = ledger
        self.price_interval_seconds = max(1, price_interval_seconds)
        self.news_interval_seconds = max(1, news_interval_seconds)
        self.timeout_seconds = timeout_seconds
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._news_thread: threading.Thread | None = None
        self._slow_threads: dict[str, threading.Thread] = {}
        self._slow_refreshing: set[str] = set()
        self._next_slow_at = {key: 0.0 for key in SLOW_ASSET_INTERVALS}
        self._next_slow_history_at = dict(self._next_slow_at)
        self._slow_errors: dict[str, list[str]] = {key: [] for key in SLOW_ASSET_INTERVALS}
        self._price_refreshing = False
        self._news_refreshing = False
        self._force_prices = True
        self._force_news = True
        self._next_price_at = 0.0
        self._next_news_at = 0.0
        self._next_history_at = 0.0
        self._market_data: dict[str, AssetMarketData] = {}
        self._current_ticks: dict[str, dict] = {}
        self._news: list[dict[str, Any]] = []
        self._probabilities: list[dict[str, Any]] = []
        self._probability_context: dict[str, Any] = {}
        self._last_updated_at: str | None = None
        self._news_updated_at: str | None = None
        self._price_errors: list[str] = []
        self._news_errors: list[str] = []
        self._analyzer_message = "等待首次分析"
        self._system_notifier = system_notifier or WindowsSystemNotifier()
        self._system_notifications_enabled = bool(system_notifications_enabled)
        self._system_notification_cooldowns: dict[str, tuple[float, float]] = {}
        self._last_system_notification_at: str | None = None
        self._system_notification_error: str | None = None
        self._snapshot_store = snapshot_store
        self._next_persist_at = 0.0
        self._restored_keys: set[str] = set()
        self._restore_snapshot()

    def _restore_snapshot(self) -> None:
        saved = self._snapshot_store.load("assets") if self._snapshot_store else None
        if not saved:
            return
        markets = saved.get("markets") or {}
        if not isinstance(markets, dict):
            return
        for key, raw in markets.items():
            if key not in ASSET_DEFINITIONS or not isinstance(raw, dict):
                continue
            try:
                fields = dict(raw)
                fields["price_time"] = datetime.fromisoformat(fields["price_time"])
                fields["bars"] = tuple(PriceBar(**bar) for bar in fields["bars"])
                market = AssetMarketData(**fields)
                numbers = [market.price, market.change_24h, market.high_24h, market.low_24h, market.volume_24h]
                numbers.extend(value for bar in market.bars for value in (bar.timestamp, bar.open, bar.high, bar.low, bar.close, bar.volume))
                if market.key != key or market.price_time.tzinfo is None or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in numbers) or market.price <= 0:
                    continue
                self._market_data[key] = market
                self._restored_keys.add(key)
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
        news = saved.get("news")
        if isinstance(news, list) and all(isinstance(item, dict) for item in news):
            self._news = news[:MAX_NEWS_PER_ASSET * len(ASSET_DEFINITIONS)]
        self._last_updated_at = saved.get("last_updated_at")
        self._news_updated_at = saved.get("news_updated_at")

    def _persist_snapshot(self, *, force: bool = False) -> None:
        if self._snapshot_store is None:
            return
        with self._lock:
            if not force and time.monotonic() < self._next_persist_at:
                return
            self._next_persist_at = time.monotonic() + self._snapshot_store.interval_seconds
            payload = {
                "markets": {key: asdict(data) for key, data in self._market_data.items()},
                "news": copy.deepcopy(self._news),
                "last_updated_at": self._last_updated_at,
                "news_updated_at": self._news_updated_at,
            }
        self._snapshot_store.save("assets", payload, force=force)

    def set_news_interval(self, seconds: int) -> None:
        with self._lock:
            self.news_interval_seconds = max(1,min(300,int(seconds)))
            self._next_news_at = min(self._next_news_at,time.monotonic()+self.news_interval_seconds)
        self._wake_event.set()

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(
                target=self._loop,
                name="cross-asset-monitor",
                daemon=True,
            )
            self._thread.start()

    def shutdown(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        self._persist_snapshot(force=True)

    def trigger_refresh(self, *, include_news: bool = True) -> bool:
        with self._lock:
            self._force_prices = True
            for key in self._next_slow_at:
                self._next_slow_at[key] = 0.0
                self._next_slow_history_at[key] = 0.0
            if include_news:
                self._force_news = True
            already_refreshing = self._price_refreshing or self._news_refreshing
        self._wake_event.set()
        return not already_refreshing

    def set_system_notifications_enabled(self, enabled: bool) -> bool:
        with self._lock:
            self._system_notifications_enabled = bool(enabled)
            if not enabled:
                self._system_notification_cooldowns.clear()
            return self._system_notifications_enabled

    def test_system_notification(self) -> tuple[bool, str | None]:
        sent, error = self._system_notifier.notify(
            "黄金 / BTC 系统提醒测试",
            "STock 已启用 Windows 系统弹窗；正式提醒只监测黄金和 Bitcoin。",
        )
        with self._lock:
            self._system_notification_error = error
            if sent:
                self._last_system_notification_at = iso_utc(utc_now())
        return sent, error

    def runtime_status(self) -> dict[str, Any]:
        """Lightweight copy of asset monitor runtime state without cloning bars or news."""
        with self._lock:
            news_channels = sorted(
                {
                    str(channel)
                    for item in self._news
                    for channel in (item.get("channels") or [item.get("source")])
                    if channel
                }
            )
            return {
                "refresh_in_progress": bool(self._price_refreshing or self._news_refreshing or self._slow_refreshing),
                "last_updated_at": self._last_updated_at,
                "restored_from_cache": bool(self._restored_keys),
                "restored_assets": sorted(self._restored_keys),
                "news_updated_at": self._news_updated_at,
                "price_interval_seconds": self.price_interval_seconds,
                "oil_price_interval_seconds": OIL_PRICE_INTERVAL_SECONDS, "oil_tick_interval_seconds": 15,
                "treasury_price_interval_seconds": SLOW_ASSET_INTERVALS["US5Y"],
                "slow_refresh_in_progress": sorted(self._slow_refreshing),
                "news_interval_seconds": self.news_interval_seconds,
                "errors": [*self._price_errors, *(error for errors in self._slow_errors.values() for error in errors), *self._news_errors],
                "slow_errors": copy.deepcopy(self._slow_errors),
                "analyzer": self._analyzer_message,
                "news_channel_count": len(news_channels),
                "news_channels": news_channels,
                "news_story_count": len(self._news),
                "news_max_per_asset": MAX_NEWS_PER_ASSET,
                "search_interval_seconds": 60,
                "system_notifications_enabled": self._system_notifications_enabled,
                "system_notifications_available": self._system_notifier.available,
                "system_notification_last_sent_at": self._last_system_notification_at,
                "system_notification_error": self._system_notification_error,
            }

    def snapshot(self, *, for_research: bool = False) -> dict[str, Any]:
        with self._lock:
            assets = [_serialize_market_data(value) for value in self._market_data.values()]
            for asset in assets:
                if asset["key"] in self._restored_keys:
                    asset.update(quote_status="stale", quote_note="上次快照，等待新报价确认", restored_from_cache=True)
                    asset["anomaly"] = {"triggered": False}
            now = utc_now()
            current_quotes = {a["key"]: a for a in assets if not a.get("delayed") and a["quote_status"] == "live"
                              and 0 <= (now - datetime.fromisoformat(a["price_time"])).total_seconds() <= MAX_LIVE_QUOTE_AGE_SECONDS}
            treasury_reference = None
            for key, tick in self._current_ticks.items():
                age = (now - datetime.fromisoformat(tick["price_time"])).total_seconds()
                if tick["quote_status"] == "live" and 0 <= age <= MAX_LIVE_QUOTE_AGE_SECONDS:
                    current_quotes[key] = dict(tick)
                elif key in {"US5Y", "treasury_reference"} and 0 <= age <= (TREASURY_LAST_SECONDS if key == "US5Y" else 1800):
                    if not treasury_reference or tick["price_time"] > treasury_reference["price_time"]:
                        treasury_reference = dict(tick, quote_status=tick["quote_status"] if age <= MAX_LIVE_QUOTE_AGE_SECONDS else "last")
            assets.sort(key=lambda item: list(ASSET_DEFINITIONS).index(item["key"]))
            news_channels = sorted(
                {
                    str(channel)
                    for item in self._news
                    for channel in (item.get("channels") or [item.get("source")])
                    if channel
                }
            )
            result = {
                "generated_at": iso_utc(utc_now()),
                "assets": assets,
                "oil_reference": current_quotes.pop("oil_reference", None),
                "treasury_reference": treasury_reference if "US5Y" not in current_quotes else None,
                "current_quotes": {k:{f:v.get(f) for f in ("key","name","price","currency","price_time","change_bps",
                        "change_24h","change_pct","source","source_url","unit","quote_status","symbol")} for k,v in current_quotes.items()},
                "probabilities": copy.deepcopy(self._probabilities),
                "news": copy.deepcopy(self._news),
                "runtime": {
                    "refresh_in_progress": bool(self._price_refreshing or self._news_refreshing or self._slow_refreshing),
                    "last_updated_at": self._last_updated_at,
                    "restored_from_cache": bool(self._restored_keys),
                    "restored_assets": sorted(self._restored_keys),
                    "news_updated_at": self._news_updated_at,
                    "price_interval_seconds": self.price_interval_seconds,
                    "oil_price_interval_seconds": OIL_PRICE_INTERVAL_SECONDS, "oil_tick_interval_seconds": 15,
                    "treasury_price_interval_seconds": SLOW_ASSET_INTERVALS["US5Y"],
                    "slow_refresh_in_progress": sorted(self._slow_refreshing),
                    "news_interval_seconds": self.news_interval_seconds,
                    "errors": [*self._price_errors, *(error for errors in self._slow_errors.values() for error in errors), *self._news_errors],
                    "slow_errors": copy.deepcopy(self._slow_errors),
                    "analyzer": self._analyzer_message,
                    "news_channel_count": len(news_channels),
                    "news_channels": news_channels,
                    "news_story_count": len(self._news),
                    "news_max_per_asset": MAX_NEWS_PER_ASSET,
                    "search_interval_seconds": 60,
                    "system_notifications_enabled": self._system_notifications_enabled,
                    "system_notifications_available": self._system_notifier.available,
                    "system_notification_last_sent_at": self._last_system_notification_at,
                    "system_notification_error": self._system_notification_error,
                    "probability_method": "多因子启发式信号；新闻采用跨渠道去重、时效与来源质量加权；黄金技术走势使用 COMEX 分钟线校准到 XAU/USD 即时现货；原油与美债为延迟行情，不生成15分钟预测；美债方向指收益率，通常与债价相反；尚未经过历史概率校准",
                },
            }
            if for_research:
                result["research_inputs"] = copy.deepcopy(self._probability_context)
                if self._restored_keys:
                    for key in self._restored_keys:
                        result["research_inputs"].get("markets", {}).pop(key, None)
                        result["research_inputs"].get("bars", {}).pop(key, None)
                    result["research_inputs"]["base_signals"] = [row for row in result["research_inputs"].get("base_signals", []) if row.get("asset") not in self._restored_keys]
            # Quotes can expire while a refresh is blocked; recheck on every read.
            for row in result["probabilities"]:
                data = self._market_data.get(row["asset"])
                minutes = {"15m": 15, "1h": 60, "24h": 1440}.get(row["horizon"], 15)
                reason = "上次快照，等待新报价确认" if row["asset"] in self._restored_keys else _analysis_unavailable(data, minutes)
                if reason:
                    row.update({key: None for key in ("up_probability", "down_probability", "confidence", "probability_change")})
                    row.update(available=False, signal="待确认", drivers=[reason])
            return result

    def _capture_probability_inputs(self) -> None:
        self._probability_context = {
            "markets":{key:_serialize_market_data(data) for key,data in self._market_data.items()},
            "bars":{key:[[b.timestamp,b.open,b.high,b.low,b.close,b.volume] for b in data.bars] for key,data in self._market_data.items()},
            "news":copy.deepcopy(self._news), "base_signals":copy.deepcopy(self._probabilities),
        }

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            started = time.monotonic()
            try:
                self._refresh_once(background_news=True)
            except Exception as exc:
                with self._lock:
                    self._price_errors = [f"刷新失败: {type(exc).__name__}: {exc}"]
                    self._price_refreshing = False
            with self._lock:
                scheduled = [
                    due_at
                    for due_at in (self._next_price_at, self._next_news_at)
                    if due_at > 0
                ]
            if scheduled:
                wait_seconds = max(0.05, min(scheduled) - time.monotonic())
            else:
                elapsed = time.monotonic() - started
                wait_seconds = max(
                    0.05,
                    min(self.price_interval_seconds, self.news_interval_seconds) - elapsed,
                )
            self._wake_event.wait(wait_seconds)
            self._wake_event.clear()

    def _refresh_once(self, *, background_news: bool = False) -> None:
        # Independent workers keep delayed feeds from blocking fast gold/BTC quotes.
        self._start_slow_refreshes_if_due()
        with self._lock:
            if self._price_refreshing:
                return
            self._price_refreshing = True
            cycle_started = time.monotonic()
            refresh_prices = (
                self._force_prices
                or cycle_started >= self._next_price_at
                or not self._market_data
            )
            refresh_news = not self._news_refreshing and (
                self._force_news
                or cycle_started >= self._next_news_at
                or (not self._news and self._next_news_at <= 0)
            )
            refresh_history = (
                refresh_prices
                and (cycle_started >= self._next_history_at or not self._market_data)
            )
            previous_market_data = dict(self._market_data)
            self._force_prices = False
            if refresh_news:
                self._force_news = False

        price_errors: list[str] = []
        news_errors: list[str] = []
        refreshed: dict[str, AssetMarketData] = {}
        if refresh_prices:
            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = {
                    executor.submit(
                        _fetch_gold_market_data,
                        self.timeout_seconds,
                        previous_market_data.get("GOLD"),
                        refresh_history,
                    ): "GOLD",
                    executor.submit(
                        _fetch_btc_market_data,
                        self.timeout_seconds,
                        previous_market_data.get("BTC"),
                        refresh_history,
                    ): "BTC",
                }
                for future in as_completed(futures):
                    key = futures[future]
                    try:
                        refreshed[key] = future.result()
                    except Exception as exc:
                        price_errors.append(f"{key} 行情: {type(exc).__name__}: {exc}")

        news = None
        analyzer_message = None
        if refresh_news and background_news:
            with self._lock:
                cached_news = copy.deepcopy(self._news)
                self._news_refreshing = True
                self._next_news_at = max(
                    cycle_started + self.news_interval_seconds,
                    time.monotonic() + 0.1,
                )
                self._news_thread = threading.Thread(
                    target=self._refresh_news_background,
                    args=(cached_news,),
                    name="cross-asset-news",
                    daemon=True,
                )
                self._news_thread.start()
        elif refresh_news:
            try:
                with self._lock:
                    cached_news = copy.deepcopy(self._news)
                config = load_config(self.config_path)
                analyzer, analyzer_message = select_analyzer(
                    config.analysis.mode,
                    config.analysis.model,
                    watchlist=config.watchlist,
                    api_key=getattr(config.analysis, "api_key", None),
                    provider=getattr(config.analysis, "provider", "openai"),
                    base_url=getattr(config.analysis, "base_url", ""),
                )
                news, collected_errors = _collect_and_analyze_news(
                    RecordingAnalyzer(analyzer,self.ledger) if self.ledger else analyzer,
                    self.timeout_seconds,
                    cached_news,
                )
                if any(item.get("fallback_for") for item in news):
                    analyzer_message = "远程模型暂不可用，已使用本地规则分析"
                news_errors.extend(f"关联新闻: {message}" for message in collected_errors)
            except Exception as exc:
                news_errors.append(f"关联新闻: {type(exc).__name__}: {exc}")

        with self._lock:
            self._market_data.update(refreshed)
            first_live_keys = self._restored_keys.intersection(refreshed)
            self._restored_keys.difference_update(refreshed)
            cycle_finished = time.monotonic()
            if refresh_prices:
                self._next_price_at = max(
                    cycle_started + self.price_interval_seconds,
                    cycle_finished + 0.05,
                )
                self._price_errors = price_errors
                if refresh_history and {"GOLD", "BTC"}.issubset(refreshed):
                    self._next_history_at = cycle_started + HISTORY_INTERVAL_SECONDS
            if news is not None:
                self._news = news
                self._news_updated_at = iso_utc(utc_now())
            if refresh_news:
                if not background_news:
                    self._next_news_at = max(
                        cycle_started + self.news_interval_seconds,
                        cycle_finished + 0.1,
                    )
                    self._news_errors = news_errors
            if analyzer_message:
                self._analyzer_message = analyzer_message
            previous = {
                (str(item["asset"]), str(item["horizon"])): float(item["up_probability"])
                for item in self._probabilities
                if item.get("up_probability") is not None
            }
            try:
                self._probabilities = _build_probabilities(
                    self._market_data,
                    self._news,
                    previous,
                )
                self._capture_probability_inputs()
            except Exception as exc:
                price_errors.append(f"概率计算: {type(exc).__name__}: {exc}")
                self._price_errors = price_errors
            if refreshed:
                self._last_updated_at = iso_utc(utc_now())
            self._price_refreshing = False

        if refreshed:
            self._emit_system_alerts(previous_market_data, {key: value for key, value in refreshed.items() if key not in first_live_keys})
        self._persist_snapshot()

    def _start_slow_refreshes_if_due(self) -> None:
        with self._lock:
            if self._stop_event.is_set():
                return
            for key, fetcher in (("OIL", _fetch_oil_market_data), ("US5Y", _fetch_treasury_market_data)):
                if key in self._slow_refreshing or time.monotonic() < self._next_slow_at[key]:
                    continue
                self._slow_refreshing.add(key)
                now = time.monotonic()
                self._next_slow_at[key] = now + SLOW_ASSET_INTERVALS[key]
                if now < self._next_slow_history_at[key]:
                    fetcher = None
                else:
                    self._next_slow_history_at[key] = now + SLOW_ASSET_INTERVALS[key]
                worker = threading.Thread(target=self._refresh_slow_background, args=(key, fetcher), name=f"{key.lower()}-quotes", daemon=True)
                self._slow_threads[key] = worker
                worker.start()

    def _store_tick(self, slot: str, quote: dict) -> None:
        with self._lock:
            previous = self._current_ticks.get(slot)
            if not self._stop_event.is_set() and (not previous or
                    datetime.fromisoformat(quote["price_time"]) >= datetime.fromisoformat(previous["price_time"])):
                self._current_ticks[slot] = quote

    def _refresh_slow_background(self, key: str, fetcher: Any) -> None:
        errors = []
        tick = reference = None
        ref_key = "oil_reference" if key == "OIL" else "treasury_reference"
        try:
            try:
                if key == "OIL":
                    tick = _wti_streaming_quote(min(self.timeout_seconds, 4))
                if not tick:
                    tick = _cnbc_live_asset(key, min(self.timeout_seconds, 5), allow_previous=key == "US5Y")
            except (OSError, ValueError, TypeError, KeyError, IndexError):
                pass
            if tick:
                self._store_tick(key, tick)
            if key == "US5Y" and (not tick or (utc_now() - datetime.fromisoformat(tick["price_time"])).total_seconds() >= 60):
                reference = _treasury_reference(min(self.timeout_seconds, 4))
            if key == "OIL" and not tick:
                try:
                    reference = _uso_reference(min(self.timeout_seconds, 5))
                except (OSError, ValueError, TypeError, KeyError, IndexError):
                    pass
                if not reference:
                    try:
                        reference = _oil_perpetual_reference(min(self.timeout_seconds, 5))
                    except (OSError, ValueError, TypeError, KeyError, IndexError):
                        pass
            if reference:
                self._store_tick(ref_key, reference)
            if fetcher is None or self._stop_event.is_set():
                return
            market = fetcher(self.timeout_seconds)
            with self._lock:
                if self._stop_event.is_set():
                    return
                self._market_data[key] = market
                self._restored_keys.discard(key)
                previous = {(row["asset"], row["horizon"]): row["up_probability"]
                            for row in self._probabilities if row.get("up_probability") is not None}
                self._probabilities = _build_probabilities(self._market_data, self._news, previous)
                self._capture_probability_inputs()
                self._last_updated_at = iso_utc(utc_now())
        except Exception as exc:
            errors.append(f"{key} 行情: {type(exc).__name__}: {exc}")
        finally:
            with self._lock:
                if fetcher is not None or errors:
                    self._slow_errors[key] = errors
                self._slow_refreshing.discard(key)
                # Check aging quotes ahead of the 120 s cutoff without refetching
                # the chart or postponing its next scheduled refresh.
                latest = max((datetime.fromisoformat(self._current_ticks[slot]["price_time"])
                              for slot in (key, ref_key) if slot in self._current_ticks), default=None)
                age = (utc_now() - latest).total_seconds() if latest else float("inf")
                wait = 15 if key == "OIL" and tick else SLOW_ASSET_INTERVALS[key]
                if age < MAX_LIVE_QUOTE_AGE_SECONDS + 60:
                    wait = max(15, min(wait, MAX_LIVE_QUOTE_AGE_SECONDS - 25 - age))
                self._next_slow_at[key] = min(time.monotonic() + wait, self._next_slow_history_at[key])
            if fetcher is not None:
                self._persist_snapshot()

    def _emit_system_alerts(
        self,
        previous_market_data: dict[str, AssetMarketData],
        refreshed: dict[str, AssetMarketData],
    ) -> None:
        with self._lock:
            if not self._system_notifications_enabled or not self._system_notifier.available:
                return

        now = time.monotonic()
        for key, current in refreshed.items():
            if key not in ASSET_QUOTE_JUMP_RULES:
                continue
            candidate = _asset_alert_candidate(current, previous_market_data.get(key))
            if candidate is None:
                continue
            cooldown_key = f"{key}:{candidate['direction']}"
            with self._lock:
                last = self._system_notification_cooldowns.get(cooldown_key)
                if (
                    last
                    and now - last[0] < ASSET_ALERT_COOLDOWN_SECONDS
                    and float(candidate["severity"]) < last[1] * 1.5
                ):
                    continue

            asset_name = "黄金" if key == "GOLD" else "BTC"
            title = f"{asset_name}{candidate['label']}"
            body = (
                f"{candidate['horizon_label']} {float(candidate['return_pct']):+.2f}% | "
                f"{current.price:,.2f} {current.currency}。{candidate['reason']}"
            )
            sent, error = self._system_notifier.notify(title, body)
            with self._lock:
                self._system_notification_error = error
                if sent:
                    self._system_notification_cooldowns[cooldown_key] = (
                        now,
                        float(candidate["severity"]),
                    )
                    self._last_system_notification_at = iso_utc(utc_now())

    def _refresh_news_background(self, cached_news: list[dict[str, Any]]) -> None:
        news = None
        analyzer_message = None
        errors: list[str] = []
        try:
            config = load_config(self.config_path)
            analyzer, analyzer_message = select_analyzer(
                config.analysis.mode,
                config.analysis.model,
                watchlist=config.watchlist,
                api_key=getattr(config.analysis, "api_key", None),
                provider=getattr(config.analysis, "provider", "openai"),
                base_url=getattr(config.analysis, "base_url", ""),
            )
            news, collected_errors = _collect_and_analyze_news(
                RecordingAnalyzer(analyzer,self.ledger) if self.ledger else analyzer,
                self.timeout_seconds,
                cached_news,
            )
            if any(item.get("fallback_for") for item in news):
                analyzer_message = "远程模型暂不可用，已使用本地规则分析"
            errors.extend(f"关联新闻: {message}" for message in collected_errors)
        except Exception as exc:
            errors.append(f"关联新闻: {type(exc).__name__}: {exc}")

        with self._lock:
            try:
                if news is not None:
                    self._news = news
                    self._news_updated_at = iso_utc(utc_now())
                if analyzer_message:
                    self._analyzer_message = analyzer_message
                previous = {
                    (str(item["asset"]), str(item["horizon"])): float(item["up_probability"])
                    for item in self._probabilities
                    if item.get("up_probability") is not None
                }
                self._probabilities = _build_probabilities(
                    self._market_data,
                    self._news,
                    previous,
                )
                self._capture_probability_inputs()
            except Exception as exc:
                errors.append(f"概率计算: {type(exc).__name__}: {exc}")
            finally:
                self._news_errors = errors
                self._news_refreshing = False
                self._news_thread = None
        self._persist_snapshot()


