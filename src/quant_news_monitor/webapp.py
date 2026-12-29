from __future__ import annotations

import argparse
import copy
import gzip
import json
import math
import os
import re
import socket
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from .assistant import Assistant
from .build_identity import runtime_build_ids
from urllib.parse import parse_qs, quote, unquote, urlparse

from .analyzers import select_analyzer
from .adr_monitor import HynixAdrMonitor
from .asset_monitor import CrossAssetMonitor, build_asset_outlooks
from contextvars import copy_context
from .config import credential_config_path, load_config
from .config_store import ConfigStore
from .fund_data import FUND_SOURCE_NAME, search_china_funds
from .korea_stock_monitor import KoreaStockMonitor
from .index_monitor import IndexMonitor
from .market_scanner import MarketMovementScanner, MovementRunSummary
from .market_sessions import start_calendar_warmup
from .models import iso_utc, news_event_key, parse_datetime, utc_now
from .monitor import NewsMonitor, RunSummary
from .portfolio_monitor import PortfolioMonitor, build_portfolio_analysis
from .portfolio_book import get_portfolio, portfolios, all_positions
from .startup_cache import SnapshotStore
from .read_snapshot import ReadSnapshot
from .us_sessions import build_extended_monitor
from .portfolio_chart import CHART_MODES, DEFAULT_PERIODS, chart_session_status, fetch_portfolio_chart, build_technical_analysis, normalize_chart_interval, resample_intraday_chart
from .short_term import analyze_short_term, forecast_duration_minutes
from .short_term_research import MinuteResearch, target_key
from .short_term_signals import STRATEGIES, DEFAULT_BENCHMARKS
from .short_term_models import MODELS
from .runtime import build_sources
from .storage import NewsStore
from .news_translation import NewsTranslator, is_chinese_headline
from .stock_mentions import matches_stock
from .social_sentiment import SocialSentimentMonitor
from .research_ledger import ResearchLedger
from .etf_research import import_payload
from . import investment
from .etf_sources import cached_etf
from .company_landscape import load_company_landscape, seed_company_research
from .fundamentals import FundamentalMonitor
from .earnings_calendar import EarningsCalendar
from .forward_monitor import ForwardMonitor
from .briefing import BriefingMonitor
from .movement_assessment import reverse_verifications
from .trump_monitor import (
    TrumpMonitor,
    apply_trump_factor_to_asset_snapshot,
    build_trump_factor,
)


UI_DIR = Path(__file__).resolve().parent / "ui"
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}

MOVEMENT_MARKET_ORDER = ("CN", "HK", "US", "KR")
MOVEMENT_CORE_STOCKS = (
    {"market": "KR", "symbol": "005930.KS", "name": "三星电子"},
    {"market": "KR", "symbol": "000660.KS", "name": "SK 海力士"},
)


from .webapp_signals import *  # noqa: F401,F403
from .webapp_signals import (_attach_trump_factors, _attach_trump_to_movements, _build_movement_scope, _clamp, _combine_sentiment_with_trump, _deduplicate_records, _link_rank, _movement_focus_symbols, _news_copy_rank, _normalized_stock_symbol, _record_is_watched, _serialize_movement_run, _serialize_run, _watch_news_factors, _zero_trump_factor)
from .webapp_routes import DashboardRoutesMixin


def _scoped_movements(rows, scope, extended_symbols=()):
    targets = {(item['market'], _normalized_stock_symbol(item['symbol'])): item for item in scope['items']}
    result = []
    for row in rows:
        market = row.get('market')
        item = targets.get((market, _normalized_stock_symbol(row.get('symbol'))))
        if not item and (scope['mode'] != 'all' or market not in {'CN', 'HK', 'US'}):
            continue
        if market == 'US' and row.get('symbol') in extended_symbols:
            continue
        result.append({**row, 'monitor_source': item['source'] if item else 'market',
                       'monitor_source_label': item['source_label'] if item else '市场发现'})
    return result


class AppState:
    assistant_enabled = True
    portfolio_desktop_notifications = True

    def __init__(
        self,
        config_path: str | Path,
        *,
        start_asset_monitor: bool = True,
        shared_services: dict[str, Any] | None = None,
    ):
        shared = shared_services or {}
        self.config_path = Path(config_path).resolve()
        self.assistant = Assistant(self.config_path.parent) if self.assistant_enabled else None
        self.build_id, self.ui_build_id = runtime_build_ids()
        self.config_store = ConfigStore(self.config_path)
        raw = self.config_store.read()
        self.research_ledger = ResearchLedger(load_config(self.config_path).storage.database.parent / "research.db")
        self.snapshot_store = SnapshotStore(load_config(self.config_path).storage.database)
        self.company_landscape = load_company_landscape(self.research_ledger)
        self.auto_enabled = bool(raw.get("auto_monitor_enabled", False))
        self.scan_in_progress = False
        self.movement_scan_in_progress = False
        self.last_run: dict[str, Any] | None = None
        self.last_movement_run: dict[str, Any] | None = None
        self._lock = threading.RLock()
        self._chart_cache: dict[tuple, tuple[float, dict]] = {}
        self._holding_signals_cache: dict[str, tuple[float, tuple, Any, Any]] = {}
        self._restore_chart_cache()
        self._stop_event = threading.Event()
        self._next_scan_at = time.monotonic()
        self._next_movement_at = 0.0
        self._movement_not_before = 0.0
        self.translator = shared.get("translator") or NewsTranslator(self.config_path.parent, enabled=bool(raw.get("news_translation_enabled", False)))
        self._scheduler = threading.Thread(
            target=self._scheduler_loop,
            name="news-monitor-scheduler",
            daemon=True,
        )
        self.asset_monitor = shared.get("asset_monitor") or CrossAssetMonitor(
            self.config_path,
            news_interval_seconds=max(1,min(300,int(raw.get("asset_news_interval_seconds",15)))),
            ledger=self.research_ledger,
            snapshot_store=self.snapshot_store,
            system_notifications_enabled=bool(
                raw.get("asset_system_notifications_enabled", True)
            ),
        )
        self.trump_monitor = TrumpMonitor(self.config_path,ledger=self.research_ledger)
        self.hynix_adr_monitor = shared.get("hynix_adr_monitor") or HynixAdrMonitor(snapshot_store=self.snapshot_store)
        self.korea_stock_monitor = shared.get("korea_stock_monitor") or KoreaStockMonitor(snapshot_store=self.snapshot_store)
        self.index_monitor = shared.get("index_monitor") or IndexMonitor(snapshot_store=self.snapshot_store, config_store=self.config_store)
        self.portfolio_monitor = PortfolioMonitor(str(self.config_path), snapshot_store=self.snapshot_store,
                                                  system_notifications_allowed=self.portfolio_desktop_notifications)
        self.social_monitor = SocialSentimentMonitor(self.config_path,ledger=self.research_ledger, trump_snapshot=self.trump_monitor.snapshot,
                                                    news_health=lambda: self.last_run if self.auto_enabled else None)
        self.forward_monitor = ForwardMonitor(self.config_path,self.research_ledger,lambda:self.assets_snapshot(for_research=True))
        self.minute_research = MinuteResearch(load_config(self.config_path).storage.database.parent / 'minute-research.db',
                                              self.portfolio_chart, context_provider=self.short_term_context)
        self.fundamental_monitor = FundamentalMonitor(self.config_path, self.research_ledger, self.company_landscape["companies"])
        self.earnings_calendar = shared.get("earnings_calendar") or EarningsCalendar(load_config(self.config_path).storage.database, self.config_store)
        from .briefing_editorial import fetch_week_calendar
        from .market_mood import MONITOR
        self.briefing_monitor = BriefingMonitor(self.config_path, self.briefing_context, week_calendar_fetcher=fetch_week_calendar,
                                               quote_snapshot_provider=self.briefing_quote_snapshot, report_config=self.briefing_config,
                                               sentiment_snapshot_provider=getattr(self, "public_sentiment_provider", None) or MONITOR.snapshot)
        from .instrument_analysis import InstrumentAnalysis
        self.instrument_analysis = InstrumentAnalysis(self)
        from .movement_investigation import MovementInvestigation
        self.movement_investigation = MovementInvestigation(self)
        from .portfolio_research import PortfolioResearch
        self.portfolio_research = PortfolioResearch(self)
        self._portfolio_researches = {"default": self.portfolio_research}
        self._analysis_auto_enabled = start_asset_monitor
        self._next_analysis_at = 0.0
        self._scheduler.start()
        if start_asset_monitor:
            self.translator.start()
            self.asset_monitor.start()
            self.trump_monitor.start()
            self.hynix_adr_monitor.start()
            self.korea_stock_monitor.start()
            self.index_monitor.start()
            self.portfolio_monitor.start()
            self.social_monitor.start()
            self.forward_monitor.start()
            self.minute_research.start()
            self.fundamental_monitor.start()
            self.earnings_calendar.start()
            self.briefing_monitor.start()

    def briefing_config(self):
        return self.config_store.read()

    def briefing_portfolio_snapshot(self):
        return self.portfolio_monitor.snapshot()

    def briefing_quote_snapshot(self, cutoff):
        from .briefing_front import cutoff_quote_section
        from .portfolio_book import all_positions
        return cutoff_quote_section(cutoff, self.asset_monitor.snapshot(), self.index_monitor.snapshot(),
                                    self.briefing_portfolio_snapshot(), all_positions(self.briefing_config()))

    def briefing_context(self):
        """Refresh news once, then collect bounded, attributed inputs off the UI thread."""
        result = {"news": [], "events": [], "earnings": [], "errors": []}
        self.trigger_scan()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not self._stop_event.wait(.2):
            with self._lock:
                if not self.scan_in_progress:
                    break
        with self._lock:
            run = copy.deepcopy(self.last_run or {})
            collecting = self.scan_in_progress
        result["news_last_scan_at"] = run.get("finished_at")
        if collecting:
            result["errors"].append("新闻刷新尚未完成，本期采用已采集且通过时间校验的记录")
        elif run.get("errors"):
            result["errors"].append("部分新闻来源刷新失败，覆盖可能不完整")
        store = NewsStore(load_config(self.config_path).storage.database)
        for name, reader in (("news", lambda: store.recent_news(10000)),
                             ("events", lambda: store.latest_market_movements(200))):
            try:
                result[name] = reader()
            except Exception as exc:
                result["errors"].append(f"{name}读取失败：{type(exc).__name__}")
        try:
            calendar = self.earnings_calendar.query(days="7", scope="all", limit=10000)
            result["earnings"] = calendar["items"]
            if calendar["runtime"].get("stale"):
                result["errors"].append("财报日程为上次缓存，日期待核实")
        except Exception as exc:
            result["errors"].append(f"财报日程读取失败：{type(exc).__name__}")
        result["portfolio_snapshot"] = self.briefing_portfolio_snapshot()
        result["collected_at"] = iso_utc(utc_now())
        return result

    def get_portfolio_research(self, portfolio_id="default"):
        get_portfolio(self.config_store.read(), portfolio_id)
        from .portfolio_research import PortfolioResearch
        with self._lock:
            if portfolio_id not in self._portfolio_researches:
                self._portfolio_researches[portfolio_id] = PortfolioResearch(self, portfolio_id)
            return self._portfolio_researches[portfolio_id]

    @property
    def portfolio_ledger(self):
        return self.research_ledger

    def refresh_portfolio_analyses(self):
        # Stagger portfolios so automatic startup does not flood the shared public source.
        if any(research.performance_busy for research in list(self._portfolio_researches.values())):
            return
        for book in portfolios(self.config_store.read()):
            research = self.get_portfolio_research(book["id"])
            if research.ensure_analysis():
                break
            # Populate public company inputs even when no analysis tab is open.
            # Each research service serializes and deduplicates its own queue.
            if not research.busy:
                for position in book.get("positions", []):
                    if research.ensure_company(f"{position['market']}:{position['symbol']}"):
                        return

    def portfolio_changed(self, portfolio_id="default", target=None):
        """Schedule downstream public inputs after a committed portfolio mutation."""
        self.portfolio_monitor.trigger_refresh()
        if not getattr(self, "_analysis_auto_enabled", True):
            return
        try:
            research = self.get_portfolio_research(portfolio_id)
            research.ensure_analysis()
            if target:
                research.ensure_company(target)
                # This runs in the authenticated mutation request, where MH's
                # credential context selects the member's own model key.
                analysis = load_config(self.config_path).analysis
                if analysis.api_key and analysis.mode != "rules":
                    self.instrument_analysis.request(portfolio_id, {"action": "ensure"})
        except Exception:
            # The holding has already been saved. A collector failure must not
            # present that successful trade as failed; the scheduler retries it.
            traceback.print_exc()

    def portfolio_directory(self, raw=None, current=None, *, book_ids=None):
        raw = self.config_store.read() if raw is None else raw
        rows, events = [], []
        for book in portfolios(raw):
            if book_ids is not None and book["id"] not in book_ids:
                continue
            view = current if current and book["id"] == current["id"] else build_portfolio_analysis(
                book.get("positions", []), self.portfolio_monitor.snapshot(book["id"]), [], [],
                principal_cny=book.get("principal_cny"), account=book)
            rows.append({"id": book["id"], "name": book["name"], "base_currency": view["base_currency"],
                         "summary": view["summary"], "runtime": view["runtime"], "updated_at": view["runtime"].get("updated_at")})
            events.extend(view.get("risk", {}).get("events", []))
        return {"portfolios": rows, "portfolio_risk_events": events}

    def _news_inputs(self, database):
        hours = load_config(self.config_path).lookback_hours
        def load():
            store = NewsStore(database)
            cutoff = iso_utc(utc_now() - timedelta(hours=hours))
            return {"news": store.recent_news(10000, published_since=cutoff), "alerts": store.recent_alerts(10000, published_since=cutoff),
                    "movements": store.latest_market_movements(200),
                    "total_news": store.count_news(), "as_of": iso_utc(utc_now())}
        with self._lock:
            if getattr(self, "_news_read_path", None) != database or getattr(self, "_news_read_hours", None) != hours:
                self._news_read_path = database
                self._news_read_hours = hours
                self._news_read_cache = ReadSnapshot(load)
            cache = self._news_read_cache
        return cache.get()

    def invalidate_read_snapshots(self):
        with self._lock:
            cache = getattr(self, "_news_read_cache", None)
        if cache is not None:
            cache.invalidate()

    def runtime_snapshot(self, portfolio_id="default"):
        get_portfolio(self.config_store.read(), portfolio_id)
        with self._lock:
            runtime = {"auto_enabled": self.auto_enabled, "scan_in_progress": self.scan_in_progress,
                       "movement_scan_in_progress": self.movement_scan_in_progress,
                       "last_run": self.last_run, "last_movement_run": self.last_movement_run}
        snapshot = self.portfolio_monitor.snapshot(portfolio_id)
        return {"runtime": runtime, "portfolio": {"id": portfolio_id, "runtime": {
            "refresh_in_progress": snapshot.get("refresh_in_progress", False),
            "updated_at": snapshot.get("updated_at")}}, "trump": {"runtime": self.trump_monitor.snapshot()["runtime"]}}

    def portfolio_details(self, portfolio_id="default", market=None, symbol=None):
        account = get_portfolio(self.config_store.read(), portfolio_id)
        if market is not None or symbol is not None:
            from .security_master import normalize
            market, symbol = normalize(market or "", symbol or "")
            if not any(p["market"] == market and p["symbol"] == symbol for p in account.get("positions", [])):
                raise ValueError("持仓不存在，请刷新后重试")
            target = f"{market}:{symbol}"
            return {"portfolio_id": portfolio_id, "target": target,
                    "cards": self.research_ledger.position_cards({target})}
        portfolio = build_portfolio_analysis(account.get("positions", []),
            self.portfolio_monitor.snapshot(portfolio_id), [], [], account=account)
        return {"portfolio_id": portfolio_id, "trades": {**portfolio["trades"], "records_loaded": True}}

    def export_portfolio(self, portfolio_id="default"):
        from .portfolio_export import build_workbook
        from .portfolio_valuation import valuation_snapshots
        captured_at = utc_now()
        raw = self.config_store.read()
        account = get_portfolio(raw, portfolio_id)
        snapshot = self.portfolio_monitor.snapshot(portfolio_id)
        kind = lambda name: name if portfolio_id == "default" else name + ":" + portfolio_id
        with self._lock:
            research = self._portfolio_researches.get(portfolio_id)
        if research is not None:
            with research.lock:
                peers = copy.deepcopy(research.data.get("peers", []))
        else:
            saved = self.portfolio_ledger.inputs(kind("portfolio_research"), limit=1)["items"]
            peers = saved[0]["payload"].get("peers", []) if saved else []
        imports = self.portfolio_ledger.inputs(kind("portfolio_research_import"), limit=50)["items"]
        peers += [row for entry in imports for row in entry["payload"].get("peers", [])]
        whitelist = raw.get("stock_whitelist", [])
        targets = {f"{row['market']}:{row['symbol']}" for row in [*account.get("positions", []), *whitelist]}
        cards = self.research_ledger.position_cards(targets)
        valuations = valuation_snapshots([*account.get("positions", []), *account.get("pending_positions", [])], refresh=False)
        return build_workbook(account, snapshot, whitelist, portfolio_id=portfolio_id,
                              captured_at=captured_at, peers=peers, cards=cards, valuations=valuations)

    def _portfolio_view(self, account, portfolio_snapshot, scoped_news, watchlist, *, compact=True):
        if scoped_news is None:
            scoped_news, watchlist = self._holding_signals(account)
        portfolio_id = account.get("id", "default")
        portfolio_positions = list(account.get("positions") or [])
        portfolio = build_portfolio_analysis(
            portfolio_positions,
            portfolio_snapshot,
            scoped_news,
            watchlist,
            principal_cny=account.get("principal_cny"),
            account=account,
        )
        from .stock_profile import watch_quote
        quote_as_of = utc_now()
        portfolio.update(id=portfolio_id, name=account.get("name") or "默认组合",
                         pending_positions=[{**row, "quote": watch_quote(portfolio_snapshot, row, now=quote_as_of)}
                                            for row in account.get("pending_positions", [])])
        from .portfolio_workspace import holding_metadata, position_workspace
        from .portfolio_valuation import valuation_snapshots
        valuations = valuation_snapshots([*portfolio["positions"], *portfolio["pending_positions"]],
                                         refresh=getattr(self, "_analysis_auto_enabled", True))
        for row in portfolio["pending_positions"]:
            row["workspace"] = position_workspace(row, (), (), valuations)
        research = self.get_portfolio_research(portfolio_id)
        with research.lock:
            peers = copy.deepcopy(research.data.get("peers", []))
        imports = self.portfolio_ledger.inputs(research.kind("portfolio_research_import"), limit=50)["items"]
        peers += [r for entry in imports for r in entry["payload"].get("peers", [])]
        cards = self.research_ledger.position_cards({f"{r['market']}:{r['symbol']}" for r in portfolio["positions"]})
        holding_now = utc_now()
        for row in portfolio["positions"]:
            row.update(holding_metadata(row, portfolio_id, holding_now))
            row["workspace"] = position_workspace(row, peers, cards, valuations)
            if compact:
                row["workspace"]["cards"] = [{**{key: card.get(key) for key in ("id", "target", "name", "stance", "version", "horizon")},
                    **{key: str(card.get(key) or "")[:240] for key in ("business", "facts", "risks")}}
                    for card in row["workspace"]["cards"]]
                row["workspace"]["cards_loaded"] = False
        if compact:
            portfolio["trades"] = {"summary": portfolio["trades"]["summary"], "records": [], "records_loaded": False}
        return portfolio

    def _holding_signals(self, account):
        config = load_config(self.config_path)
        held = {(row['market'], _normalized_stock_symbol(row['symbol'])) for row in account.get('positions', [])}
        watches = {(w.market, _normalized_stock_symbol(w.symbol)): w for w in config.watchlist if (w.market, _normalized_stock_symbol(w.symbol)) in held}
        news_bundle = self._news_inputs(config.storage.database)
        trump = self.trump_monitor.snapshot()
        trump_posts = trump['posts']
        portfolio_id = account.get('id', 'default')
        cache_key = (
            tuple(sorted((w.market, w.symbol, w.name, tuple(w.aliases)) for w in watches.values())),
            config.lookback_hours,
            news_bundle['value']['as_of'],
            tuple((p.get('id'), p.get('created_at')) for p in trump_posts[:30]),
        )
        now_mono = time.monotonic()
        with self._lock:
            cached = self._holding_signals_cache.get(portfolio_id)
            if cached and cached[0] > now_mono and cached[1] == cache_key:
                return copy.deepcopy(cached[2]), copy.deepcopy(cached[3])
        now = utc_now()
        records = news_bundle['value']['news']
        news = []
        for row in records:
            watch = watches.get((str(row.get('market')), _normalized_stock_symbol(row.get('symbol'))))
            if (watch and now - timedelta(hours=config.lookback_hours) <= parse_datetime(str(row.get('published_at') or '')) <= now + timedelta(minutes=5)
                    and (row.get('source') in {'manual', 'local-inbox'} or matches_stock(f"{row.get('title','')} {row.get('news_summary','')}", watch))):
                news.append(row)
        deduped = _deduplicate_records(news, limit=10000)
        factors = [{'market':w.market, 'symbol':w.symbol, 'trump_factor':build_trump_factor(trump_posts, market=w.market,
                    symbol=w.symbol, name=w.name, aliases=w.aliases, include_evidence=False)} for w in watches.values()]
        with self._lock:
            if len(self._holding_signals_cache) > 16:
                self._holding_signals_cache.pop(next(iter(self._holding_signals_cache)))
            self._holding_signals_cache[portfolio_id] = (time.monotonic() + 5.0, cache_key, copy.deepcopy(deduped), copy.deepcopy(factors))
        return deduped, factors

    def portfolio_snapshot(self, portfolio_id="default"):
        raw = self.config_store.read()
        account = get_portfolio(raw, portfolio_id)
        portfolio = self._portfolio_view(account, self.portfolio_monitor.snapshot(portfolio_id), None, None)
        return {'portfolio':portfolio, **self.portfolio_directory(raw, portfolio)}

    def dashboard(self, portfolio_id="default", *, compact=False) -> dict[str, Any]:
        news_as_of = iso_utc(utc_now())
        config = load_config(self.config_path)
        raw = self.config_store.read()
        account = get_portfolio(raw, portfolio_id)
        portfolio_positions = list(account.get("positions") or [])
        movement_scope = _build_movement_scope(all_positions(raw), mode=raw.get("movement_scope", "portfolio"))
        watched_keys = {
            (item.market, _normalized_stock_symbol(item.symbol))
            for item in config.watchlist
        }
        store = NewsStore(config.storage.database)
        cached_news = self._news_inputs(config.storage.database) if compact else None
        if cached_news:
            news_as_of = cached_news["value"]["as_of"]
        trump = self.trump_monitor.snapshot()
        trump_posts = trump["posts"]
        adr_premium = self.hynix_adr_monitor.snapshot()
        korea_quotes = self.korea_stock_monitor.snapshot()
        trump_factors = {
            (item.market, item.symbol): build_trump_factor(
                trump_posts,
                market=item.market,
                symbol=item.symbol,
                name=item.name,
                aliases=item.aliases,
                include_evidence=not compact,
            )
            for item in config.watchlist
        }
        watchlist = []
        for item in config.watchlist:
            watchlist.append(
                {
                    "market": item.market,
                    "symbol": item.symbol,
                    "name": item.name,
                    "query": item.query,
                    "aliases": list(item.aliases),
                    "trump_factor": copy.deepcopy(
                        trump_factors[(item.market, item.symbol)]
                    ),
                    "adr_premium": (
                        copy.deepcopy(adr_premium)
                        if item.market == "KR"
                        and _normalized_stock_symbol(item.symbol) == "000660"
                        else None
                    ),
                }
            )
        with self._lock:
            runtime = {
                "auto_enabled": self.auto_enabled,
                "scan_in_progress": self.scan_in_progress,
                "movement_scan_in_progress": self.movement_scan_in_progress,
                "last_run": self.last_run,
                "last_movement_run": self.last_movement_run,
            }
        cutoff = utc_now() - timedelta(hours=config.lookback_hours)
        watches = {(w.market, _normalized_stock_symbol(w.symbol)): w for w in config.watchlist}
        def relevant_record(item: dict) -> bool:
            watch = watches.get((str(item.get("market")), _normalized_stock_symbol(item.get("symbol"))))
            return bool(watch and (item.get("source") in {"manual", "local-inbox"}
                                  or matches_stock(f"{item.get('title', '')} {item.get('news_summary', '')}", watch)))
        scoped_news = [
            item
            for item in (cached_news["value"]["news"] if cached_news else store.recent_news(10000))
            if _record_is_watched(item, watched_keys)
            and parse_datetime(str(item.get("published_at") or "")) >= cutoff
            and parse_datetime(str(item.get("published_at") or "")) <= utc_now() + timedelta(minutes=5)
            and relevant_record(item)
        ]
        scoped_news = _deduplicate_records(scoped_news, limit=10000)
        watch_factors = _watch_news_factors(scoped_news)
        for watch in watchlist:
            watch["news_factors"] = self.translator.decorate(watch_factors.get(
                (watch["market"], _normalized_stock_symbol(watch["symbol"])),
                {"bullish": [], "bearish": [], "bullish_count": 0, "bearish_count": 0}))
            watch["news_factors"]["window_hours"] = config.lookback_hours
        scoped_alerts = [
            item
            for item in (cached_news["value"]["alerts"] if cached_news else store.recent_alerts(10000))
            if _record_is_watched(item, watched_keys)
            and parse_datetime(str(item.get("alert_created_at") or "")) >= cutoff
            and parse_datetime(str(item.get("published_at") or "")) >= cutoff
            and abs(float(item.get("score") or 0)) >= config.alert_threshold
            and relevant_record(item)
        ]
        scoped_alerts = _deduplicate_records(scoped_alerts, limit=10000)
        direction_threshold = 0.04
        stats = {
            "window_hours": config.lookback_hours,
            "total_news": cached_news["value"]["total_news"] if cached_news else store.count_news(),
            "news_count": len(scoped_news),
            "bullish": sum(
                1
                for item in scoped_news
                if float(item.get("score") or 0.0) > direction_threshold
            ),
            "bearish": sum(
                1
                for item in scoped_news
                if float(item.get("score") or 0.0) < -direction_threshold
            ),
            "neutral": sum(
                1
                for item in scoped_news
                if abs(float(item.get("score") or 0.0)) <= direction_threshold
            ),
            "direction_threshold": direction_threshold,
            "alert_count": len(scoped_alerts),
            "last_analyzed_at": max(
                (str(item.get("analyzed_at") or "") for item in scoped_news),
                default=None,
            ),
        }
        news = _attach_trump_factors(
            _deduplicate_records(
                scoped_news,
                limit=160,
            ),
            trump_factors,
        )
        alerts = _attach_trump_factors(
            _deduplicate_records(
                scoped_alerts,
                limit=80,
            ),
            trump_factors,
        )
        portfolio_snapshot = self.portfolio_monitor.snapshot(portfolio_id)
        portfolio = self._portfolio_view(account, portfolio_snapshot, scoped_news, watchlist, compact=compact)
        from .stock_profile import watch_quote
        quote_as_of = utc_now()
        whitelist = [{**row, 'quote': watch_quote(portfolio_snapshot, row, now=quote_as_of)} for row in raw.get('stock_whitelist', [])]
        directory = self.portfolio_directory(raw, portfolio)
        extended_monitor = build_extended_monitor(portfolio["positions"])
        extended_symbols = {row["symbol"] for row in extended_monitor["rows"] if row["market_session"] in {"pre", "post", "closed"}}
        rows = cached_news["value"]["movements"] if cached_news else store.latest_market_movements(200)
        scoped_movements = _scoped_movements(rows, movement_scope, extended_symbols)
        movements = _attach_trump_to_movements(scoped_movements + extended_monitor["events"], trump_posts, include_evidence=not compact)
        movements.sort(key=lambda item: item["intensity_score"], reverse=True)
        latest_movement_scan = max(
            (str(item["scan_id"]) for item in movements),
            default=None,
        )
        movement_scan_by_market = {
            market: max(
                (str(item["scan_id"]) for item in movements if item["market"] == market),
                default=None,
            )
            for market in movement_scope["markets"]
        }
        movement_stats = {
            "count": len(movements),
            "monitored_count": movement_scope["count"],
            "portfolio_count": movement_scope["portfolio_count"],
            "up": sum(1 for item in movements if item["direction"] == "up"),
            "down": sum(1 for item in movements if item["direction"] == "down"),
            "high_confidence": sum(1 for item in movements if float(item["confidence"]) >= 0.7),
            "direct_evidence": sum(1 for item in movements if str(item["evidence_url"]).startswith(("http://", "https://"))),
            "scan_id": latest_movement_scan,
            "stale_markets": [
                market
                for market, scan_id in movement_scan_by_market.items()
                if scan_id and scan_id != latest_movement_scan
            ],
        }
        sentiment = _combine_sentiment_with_trump(
            store.sentiment_by_symbol(hours=config.lookback_hours, records=scoped_news),
            watchlist,
        )
        trump["factors"] = sorted(
            [
                {
                    "market": item["market"],
                    "symbol": item["symbol"],
                    "name": item["name"],
                    **copy.deepcopy(item["trump_factor"]),
                }
                for item in watchlist
            ],
            key=lambda item: abs(float(item["score"])),
            reverse=True,
        )
        trump["global_factor"] = build_trump_factor(
            trump_posts,
            market="GLOBAL",
            symbol="GLOBAL",
            name="Global market",
            include_evidence=not compact,
        )
        return {
            "generated_at": iso_utc(utc_now()),
            "stats": {**stats, "watch_count": len(watchlist)},
            "freshness": {
                "news_published_at": max((str(item.get("published_at") or "") for item in scoped_news), default=None),
                "news_collected_at": max((str(item.get("discovered_at") or "") for item in scoped_news), default=None),
                "news_analyzed_at": stats["last_analyzed_at"],
            },
            "news": self.translator.decorate(
                self._compact_news_payload(news, limit=40 if compact else None, keep_markets=("KR",))
            ),
            "news_as_of": news_as_of,
            "news_refresh": {key: cached_news[key] for key in ("stale", "refreshing", "error")} if cached_news else {},
            "translation": self.translator.status(),
            "alerts": self.translator.decorate(self._compact_news_payload(alerts)),
            "movements": self.translator.decorate(movements),
            "reverse_verifications": reverse_verifications(movements, news, cutoff=utc_now()),
            "movement_stats": movement_stats,
            "extended_monitor": extended_monitor,
            "movement_scope": movement_scope,
            "sentiment_by_symbol": sentiment,
            "watchlist": watchlist,
            "stock_whitelist": whitelist,
            "korea_quotes": korea_quotes,
            "portfolio": portfolio,
            **directory,
            "trump": self.translator.decorate(trump),
            "settings": {
                "poll_interval_minutes": config.poll_interval_minutes,
                "poll_interval_seconds": config.news_interval_seconds,
                "max_items_per_asset": config.max_items_per_asset,
                "asset_news_interval_seconds":self.asset_monitor.news_interval_seconds,
                "lookback_hours": config.lookback_hours,
                "alert_threshold": config.alert_threshold,
                "analysis_mode": config.analysis.mode,
                "model": config.analysis.model,
                "google_news_rss": config.sources.google_news_rss,
                "yahoo_finance_rss": config.sources.yahoo_finance_rss,
                "bing_news_rss": config.sources.bing_news_rss,
                "news_translation_enabled": self.translator.enabled,
                "fundamentals_enabled": bool(raw.get("fundamentals_enabled", False)),
                "movement_scope": movement_scope["mode"],
                "api_key_configured": bool(getattr(config.analysis, "api_key", None)),
                "api_credential": self.analysis_credential_status(raw),
                "x_api_configured": bool(trump["runtime"]["configured"]),
                "x_api_credential_source": trump["runtime"]["credential_source"],
                "auto_monitor_enabled": bool(raw.get("auto_monitor_enabled", False)),
            },
            "runtime": runtime,
        }

    def short_term_context(self, market, symbol, now):
        config = load_config(self.config_path)
        last_run = copy.deepcopy(self.last_run or {})
        snapshot = {'news_covered': any(w.market == market and w.symbol == symbol for w in config.watchlist),
                    'news_runtime': {'auto_enabled': self.auto_enabled, 'last_run': last_run},
                    'news_error': '；'.join(str(error) for error in last_run.get('errors', [])) or None}
        try:
            snapshot['news'] = NewsStore(config.storage.database).recent_news(1000, market=market, symbol=symbol)
        except Exception as exc:
            snapshot['news_error'] = f'{type(exc).__name__}: {exc}'[:200]
        try:
            facts = self.fundamental_monitor.snapshot()
            snapshot['fundamentals'] = next((row for row in facts['items']
                                            if market == 'US' and row['symbol'] == symbol), None)
        except Exception as exc:
            snapshot['fundamentals_error'] = f'{type(exc).__name__}: {exc}'[:200]
        return snapshot

    def instrument_news_snapshot(self, market: str, symbol: str) -> dict[str, Any]:
        """Use the same full news window and relevance rules as holding news_count."""
        config = load_config(self.config_path)
        market, symbol = str(market).upper(), _normalized_stock_symbol(symbol)
        watch = next((w for w in config.watchlist if w.market == market and _normalized_stock_symbol(w.symbol) == symbol), None)
        if watch is None:
            raise ValueError("该标的不在新闻监测范围内")
        now = utc_now()
        snapshot = self._news_inputs(config.storage.database)
        records = [row for row in snapshot['value']['news']
            if str(row.get('market')) == market and _normalized_stock_symbol(row.get('symbol')) == symbol
            and now - timedelta(hours=config.lookback_hours) <= parse_datetime(str(row.get('published_at') or '')) <= now + timedelta(minutes=5)
            and (row.get('source') in {'manual', 'local-inbox'} or matches_stock(f"{row.get('title','')} {row.get('news_summary','')}", watch))]
        news = self.translator.decorate(_deduplicate_records(records, limit=10000))
        return {'market': market, 'symbol': symbol, 'news': news, 'count': len(news),
                'generated_at': snapshot['value']['as_of'], 'lookback_hours': config.lookback_hours,
                'news_refresh': {key: snapshot[key] for key in ('stale', 'refreshing', 'error')}}

    def news_snapshot(self, *, language: str = "all", cached=False) -> dict[str, Any]:
        if language not in {"zh", "all"}:
            raise ValueError("不支持的新闻语言")
        generated_at = iso_utc(utc_now())
        config = load_config(self.config_path)
        now = utc_now()
        watches = {(w.market, _normalized_stock_symbol(w.symbol)): w for w in config.watchlist}
        records = []
        source_language = "all" if self.translator.enabled else language
        snapshot = self._news_inputs(config.storage.database) if cached and source_language == "all" else None
        if snapshot:
            generated_at = snapshot["value"]["as_of"]
        store = None if snapshot else NewsStore(config.storage.database)
        for item in (snapshot["value"]["news"][:400] if snapshot else store.recent_news(400, language=source_language)):
            if language == "zh" and not self.translator.enabled and not is_chinese_headline(str(item.get("title", "")), str(item.get("source", ""))):
                continue
            watch = watches.get((str(item.get("market")), _normalized_stock_symbol(item.get("symbol"))))
            if not watch or not now - timedelta(hours=config.lookback_hours) <= parse_datetime(item.get("published_at")) <= now + timedelta(minutes=5):
                continue
            if item.get("source") not in {"manual", "local-inbox"} and not matches_stock(f"{item.get('title', '')} {item.get('news_summary', '')}", watch):
                continue
            records.append(item)
            if len(records) >= 800:
                break
        news = _deduplicate_records(records, limit=160)
        posts = self.trump_monitor.snapshot()["posts"]
        factors = {(w.market, w.symbol): build_trump_factor(posts, market=w.market, symbol=w.symbol, name=w.name, aliases=w.aliases, include_evidence=not cached)
                   for w in config.watchlist}
        translated = self.translator.decorate(_attach_trump_factors(news, factors))
        if language == "zh":
            translated = [item for item in translated if is_chinese_headline(str(item.get("title", "")), str(item.get("source", "")))
                          or item.get("title_translation_status") == "translated"]
        raw = self.config_store.read()
        scope = _build_movement_scope(all_positions(raw), mode=raw.get("movement_scope", "portfolio"))
        rows = snapshot["value"]["movements"] if snapshot else store.latest_market_movements(200)
        return {"generated_at": generated_at, "language": language, "news": self._compact_news_payload(translated),
                "reverse_verifications": reverse_verifications(_scoped_movements(rows, scope), translated, cutoff=now),
                "news_refresh": {key: snapshot[key] for key in ("stale", "refreshing", "error")} if snapshot else {},
                "translation": self.translator.status(),
                "runtime": {"auto_enabled": self.auto_enabled, "scan_in_progress": self.scan_in_progress,
                            "last_run": self.last_run, "poll_interval_seconds": config.news_interval_seconds,
                            "source_note": "每秒检查调度；单轮采集不重叠。实际到达时间取决于上游发布、请求耗时和限流。"}}

    @staticmethod
    def _compact_news_payload(
        items: list[dict[str, Any]],
        *,
        limit: int | None = None,
        keep_markets: tuple[str, ...] = (),
    ) -> list[dict[str, Any]]:
        if limit is not None and len(items) > limit:
            selected = list(items[:limit])
            if keep_markets:
                seen = {id(item) for item in selected}
                selected.extend(
                    item for item in items[limit:]
                    if item.get("market") in keep_markets and id(item) not in seen
                )
        else:
            selected = items
        compacted: list[dict[str, Any]] = []
        for item in selected:
            meta = item.get("analysis_metadata")
            if isinstance(meta, dict) and "clauses" in meta:
                item = {**item, "analysis_metadata": {k: v for k, v in meta.items() if k != "clauses"}}
            compacted.append(item)
        return compacted

    def trigger_scan(
        self,
        *,
        offline: bool = False,
        follow_with_movement: bool = False,
    ) -> bool:
        with self._lock:
            if self.scan_in_progress:
                return False
            self.scan_in_progress = True
        thread = threading.Thread(
            target=copy_context().run,
            args=(self._run_scan,),
            kwargs={
                "offline": offline,
                "follow_with_movement": follow_with_movement,
            },
            name="news-monitor-scan",
            daemon=True,
        )
        thread.start()
        return True

    def trigger_movement_scan(self) -> bool:
        with self._lock:
            if self.movement_scan_in_progress or time.monotonic() < self._movement_not_before:
                return False
            self.movement_scan_in_progress = True
        thread = threading.Thread(
            target=copy_context().run,
            args=(self._run_movement_scan,),
            name="market-movement-scan",
            daemon=True,
        )
        thread.start()
        return True

    def set_auto(self, enabled: bool) -> None:
        with self._lock:
            self.auto_enabled = enabled
            self._next_scan_at = time.monotonic()
            self.config_store.set_value("auto_monitor_enabled", enabled)

    def add_watch_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.config_store.add_watch_item(payload)

    def remove_watch_item(self, market: str, symbol: str) -> bool:
        return self.config_store.remove_watch_item(market, symbol)

    def add_position(self, payload: dict[str, Any]) -> dict[str, Any]:
        position = self.config_store.add_position(payload)
        self.portfolio_changed(payload.get("portfolio_id", "default"), f"{position['market']}:{position['symbol']}")
        return position

    def adjust_position(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        position = self.config_store.adjust_position(payload)
        self.portfolio_changed(payload.get("portfolio_id", "default"))
        return position

    def set_position_risk(self, payload: dict[str, Any]) -> dict[str, Any]:
        position = self.config_store.set_position_risk(payload)
        self.portfolio_monitor.trigger_refresh()
        return position

    def remove_position(self, market: str, symbol: str, portfolio_id="default") -> bool:
        removed = self.config_store.remove_position(market, symbol, portfolio_id)
        if removed:
            self.portfolio_changed(portfolio_id)
        return removed

    def trigger_portfolio_refresh(self) -> None:
        self.portfolio_monitor.trigger_refresh()

    def clear_positions(self, portfolio_id="default") -> int:
        removed = self.config_store.clear_positions(portfolio_id)
        if removed:
            self.portfolio_changed(portfolio_id)
        return removed

    def search_funds(self, query: str) -> dict[str, Any]:
        return {
            "items": search_china_funds(query),
            "source": FUND_SOURCE_NAME,
            "disclaimer": "基金净值按交易日确认，实际持仓以支付宝记录为准。",
        }

    def portfolio_chart(
        self, market: str, symbol: str, period: str | None, mode: str = "daily",
        *, interval: str | None = None,
    ) -> dict[str, Any]:
        market, symbol, mode = market.strip().upper(), symbol.strip().upper(), mode.strip().lower()
        selected = normalize_chart_interval(mode, interval)
        result = self._portfolio_chart_base(market, symbol, period, mode)
        retained = bool(result.get("retained_from_cache"))
        if selected not in {None, "1m"}:
            work = getattr(self, "_chart_runtime", None)
            selected_period = (period or DEFAULT_PERIODS.get(mode) or "").strip().lower()
            result = (work.resample(result, market, symbol, selected_period, selected, resample_intraday_chart)
                      if work else resample_intraday_chart(result, market, selected))
        return self._chart_response(result, market, symbol, retained=retained)

    def _portfolio_chart_base(
        self,
        market: str,
        symbol: str,
        period: str | None,
        mode: str = "daily",
    ) -> dict[str, Any]:
        """Return internal source data; portfolio_chart copies before responding."""
        market, symbol, mode = market.strip().upper(), symbol.strip().upper(), mode.strip().lower()
        key = (market, symbol, mode, (period or DEFAULT_PERIODS.get(mode) or "").strip().lower())
        ttl = (10 if market == "KR" and symbol == "^KS11" else 20 if (market, symbol) in {
            ("CN", "000001.SS"), ("CN", "000688.SS"), ("US", "NQ.CFD"),
        } else 60) if mode == "intraday" else 300
        with self._lock:
            from concurrent.futures import Future
            from .chart_cache import ChartWork
            if not hasattr(self, "_chart_runtime"):
                self._chart_runtime = ChartWork()
            work = self._chart_runtime
            cached = self._chart_cache.get(key)
            if cached and time.monotonic() - cached[0] < ttl:
                return cached[1]
            pending = work.inflight.get(key)
            owner = pending is None
            if owner:
                pending = work.inflight[key] = Future()
        if not owner:
            result, retained = pending.result()
            return {**result, "retained_from_cache": True} if retained else result
        try:
            try:
                result = copy.deepcopy(fetch_portfolio_chart(market, symbol, period, mode=mode))
            except (OSError, RuntimeError):
                if not cached:
                    raise
                result, retained = cached[1], True
            else:
                retained = False
            if result.get("kind") != "price_line" and result.get("candles") and "oscillators" not in (result.get("technical") or {}):
                result = {**result, "technical": build_technical_analysis(result["candles"], mode=result.get("mode", "daily"), is_fund=False)}
            with self._lock:
                if not retained:
                    self._chart_cache.pop(key, None)
                    self._chart_cache[key] = (time.monotonic(), result)
                    while len(self._chart_cache) > 16:
                        self._chart_cache.pop(next(iter(self._chart_cache)))
                elif self._chart_cache.get(key) is cached:
                    self._chart_cache[key] = (cached[0], result)
                pending.set_result((result, retained))
        except BaseException as exc:
            pending.set_exception(exc)
            raise
        finally:
            with self._lock:
                work.inflight.pop(key, None)
        if not retained:
            # Serialize saves, then capture the latest cache: an older request
            # cannot overwrite a newer snapshot. Disk I/O never owns _lock.
            with work.snapshot_lock:
                with self._lock:
                    entries = [{"key": list(k), "data": value[1]} for k, value in self._chart_cache.items()]
                self.snapshot_store.save("charts", {"entries": entries}, force=True)
        return {**result, "retained_from_cache": True} if retained else result

    def _restore_chart_cache(self) -> None:
        entries = (self.snapshot_store.load("charts") or {}).get("entries")
        for entry in entries[-16:] if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            key, data = entry.get("key"), entry.get("data")
            if not isinstance(key, list) or len(key) != 4 or not all(isinstance(part, str) for part in key) or not isinstance(data, dict):
                continue
            if key[0] not in {"CN", "HK", "KR", "US", "ASSET", "FUND"} or key[2] not in CHART_MODES or key[3] not in CHART_MODES[key[2]]:
                continue
            if data.get("mode") != key[2] or data.get("period") != key[3]:
                continue
            stats = data.get("stats")
            if not isinstance(stats, dict) or not isinstance(stats.get("latest"), (float, int)) or not math.isfinite(stats["latest"]) or stats["latest"] <= 0:
                continue
            if not isinstance(data.get("source_url"), str) or urlparse(data["source_url"]).scheme != "https":
                continue
            rows = data.get("points") if data.get("kind") == "nav" else data.get("candles")
            if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
                continue
            price_line = data.get("kind") == "price_line"
            if price_line and (key != ["US", "NQ.CFD", "intraday", "1d"] or data.get("symbol") != "NQ.CFD" or data.get("instrument_type") != "CFD"):
                continue
            fields = ("nav",) if data.get("kind") == "nav" else ("timestamp", "close") if price_line else ("timestamp", "open", "high", "low", "close")
            if not all(all(isinstance(row.get(field), (float, int)) and math.isfinite(row[field]) and row[field] > 0 for field in fields) for row in rows):
                continue
            if data.get("kind") != "nav" and any(row["timestamp"] > time.time() + 60 or (not price_line and (row["high"] < max(row["open"], row["close"], row["low"]) or row["low"] > min(row["open"], row["close"]))) for row in rows):
                continue
            self._chart_cache[tuple(key)] = (-float("inf"), data)

    @staticmethod
    def _chart_response(data: dict, market: str, symbol: str, *, retained: bool = False) -> dict:
        result = copy.deepcopy(data)
        if result.get("kind") != "price_line" and result.get("candles") and "oscillators" not in (result.get("technical") or {}):
            result["technical"] = build_technical_analysis(result["candles"], mode=result.get("mode", "daily"), is_fund=False)
        status = chart_session_status(market, symbol, result)
        if status != "unknown":
            result["session_status"] = status
        if status == "closed":
            result["note"] = "当前图表时段已收市或休市，保留最近有效行情和原始时间；最后一根不一定是官方收盘价。" + result.get("note", "")
        if retained:
            result["retained_from_cache"] = True
            result["note"] = "本次联网未能确认新数据，显示已保存的同标的、同周期图表；不是最新报价。" + result.get("note", "")
        return result

    def update_settings(self, payload: dict[str, Any]) -> None:
        personal = credential_config_path(self.config_path)
        if personal != self.config_path and "analysis_mode" in payload:
            payload = dict(payload)
            ConfigStore(personal).update_settings({"analysis_mode": payload.pop("analysis_mode")})
        saved = self.config_store.update_settings(payload)
        self.asset_monitor.set_news_interval(saved.get("asset_news_interval_seconds",15))
        self.translator.set_enabled(bool(saved.get("news_translation_enabled", False)))
        if "fundamentals_enabled" in payload and saved.get("fundamentals_enabled"):
            self.fundamental_monitor.trigger_refresh()
        with self._lock:
            self._next_scan_at = time.monotonic() + 1

    def etf_inputs(self, *, offset=0):
        result = self.research_ledger.inputs("etf_holdings", offset=offset)
        for item in result["items"]:
            item["display"] = self.translator.decorate(item["payload"])
        return result

    def company_research(self) -> dict:
        result = copy.deepcopy(self.company_landscape)
        facts = {row["symbol"]: row for row in self.fundamental_monitor.snapshot()["items"]}
        for company in result["companies"]:
            company["financials"] = facts.get(company.get("ticker"))
        return result

    def restore_features(self) -> dict:
        with self._lock:
            self.update_settings({"news_translation_enabled": True, "fundamentals_enabled": True,
                                  "movement_scope": "all", "google_news_rss": True,
                                  "yahoo_finance_rss": True, "bing_news_rss": True})
            self.set_auto(True)
            self.set_asset_system_notifications(True)
            settings = self.social_monitor.settings()
            self.social_monitor.configure({"enabled": True,
                                           "web_sources": list(dict.fromkeys(settings.get("web_sources", []) + ["hackernews", "valuepickr", "tradingqna"]))})
            self.forward_monitor.configure({"enabled": True})
            created = seed_company_research(self.research_ledger, self.company_landscape)
        return {"ok": True, "research_drafts_created": created, "features": self.feature_status()}

    def feature_status(self) -> dict:
        raw = self.config_store.read()
        credential = self.analysis_credential_status(raw)
        social = (self.social_monitor.feature_summary()
                  if "snapshot" not in getattr(self.social_monitor, "__dict__", {})
                  and hasattr(self.social_monitor, "feature_summary")
                  else self.social_monitor.snapshot())
        translation = self.translator.status()
        trump = (self.trump_monitor.runtime_status()
                 if "snapshot" not in getattr(self.trump_monitor, "__dict__", {})
                 and hasattr(self.trump_monitor, "runtime_status")
                 else self.trump_monitor.snapshot()["runtime"])
        fundamentals = (self.fundamental_monitor.runtime_status()
                        if "snapshot" not in getattr(self.fundamental_monitor, "__dict__", {})
                        and hasattr(self.fundamental_monitor, "runtime_status")
                        else self.fundamental_monitor.snapshot()["runtime"])
        earnings = self.earnings_calendar.runtime()
        assets = (self.asset_monitor.runtime_status()
                  if "snapshot" not in getattr(self.asset_monitor, "__dict__", {})
                  and hasattr(self.asset_monitor, "runtime_status")
                  else self.asset_monitor.snapshot()["runtime"])
        features = [
            {"id": "earnings", "name": "美股财报预告", "state": "error" if earnings["error"] else "ready" if earnings["collected_at"] and not earnings["stale"] else "waiting",
             "detail": earnings["error"] or "独立美股公司库 · 每6小时检查 · 日期为预计；盘前盘后信息按来源提供"},
            {"id": "news", "name": "新闻与事件分析", "state": "running" if self.auto_enabled else "disabled",
             "detail": "免费新闻源；限流时自动退避，不绕过来源访问限制"},
            {"id": "translation", "name": "中文翻译", "state": "disabled" if not translation["enabled"] else "error" if translation["state"] == "unavailable" else "running",
             "detail": translation.get("error") or f"{translation['state']} · 待处理 {translation['pending']} · 原文保留"},
            {"id": "fundamentals", "name": "公司财报", "state": "disabled" if not fundamentals["enabled"] else "error" if fundamentals["error"] else "running",
             "detail": fundamentals["error"] or "SEC 年度财报 · 每6小时检查 · A/H/K与非上市机构未覆盖"},
            {"id": "movements", "name": "市场异动", "state": "running" if self.auto_enabled else "disabled",
             "detail": "A股/港股/美股公开扫描 + 三星/海力士" if raw.get("movement_scope") == "all" else "持仓 + 三星/海力士"},
            {"id": "portfolio", "name": "持仓与盘前盘后", "state": "ready" if all_positions(raw) else "empty",
             "detail": "随录入持仓启用；不会恢复已删除仓位"},
            {"id": "social", "name": "公开社交情绪", "state": "running" if social["runtime"]["enabled"] else "disabled",
             "detail": f"已连接 {social['runtime']['web_connected_count']} 个公开源 · 24小时明确观点 {social['summary']['web_directional_count']} 条"},
            {"id": "trump", "name": "Trump 公开信息与政策因子", "state": "running" if trump["connected"] else "error" if trump["errors"] else "waiting" if trump.get("public_enabled") else "error" if trump["configured"] else "blocked",
             "detail": trump["message"]},
            {"id": "model", "name": "大模型分析", "state": "disabled" if (raw.get("analysis") or {}).get("mode") == "rules" else "ready" if credential["configured"] else "blocked",
             "detail": credential["error"] or ("已有密钥，连接是否成功以实际报告为准；规则模式不会调用模型" if credential["configured"] else "尚未配置模型密钥，可在分析与来源中填写；本地规则仍可使用")},
            {"id": "forward", "name": "前向研究记录", "state": "error" if self.forward_monitor.error else "running" if self.forward_monitor.settings()["enabled"] else "disabled",
             "detail": self.forward_monitor.error or "黄金/BTC前向记录；分数未经概率校准，不下单"},
            {"id": "notifications", "name": "系统异动提醒", "state": "running" if assets["system_notifications_enabled"] and assets["system_notifications_available"] else "disabled",
             "detail": assets.get("system_notification_error") or "仅黄金/BTC，达到条件才发送"},
        ]
        for source in social["sources"]:
            if source["key"] in {"xiaohongshu", "douyin", "x", "threads"}:
                features.append({"id": source["key"], "name": source["name"],
                                 "state": "running" if source["status"] == "connected" else "error" if source["configured"] else "blocked",
                                 "detail": source["message"]})
        return {"features": features, "checked_at": iso_utc(utc_now()),
                "blocked": [row["id"] for row in features if row["state"] == "blocked"]}

    def add_manual_news(self, payload: dict[str, Any]) -> None:
        config = load_config(self.config_path)
        market = str(payload.get("market", "")).upper().strip()
        symbol = str(payload.get("symbol", "")).upper().strip()
        title = str(payload.get("title", "")).strip()
        summary = str(payload.get("summary", "")).strip()
        if not title:
            raise ValueError("新闻标题不能为空")
        if not any(
            item.market == market and item.symbol == symbol for item in config.watchlist
        ):
            raise ValueError("请先把该股票加入股票池")
        record = {
            "market": market,
            "symbol": symbol,
            "title": title,
            "summary": summary,
            "source": "manual",
            "url": str(payload.get("url", "")).strip(),
            "published_at": iso_utc(utc_now()),
        }
        config.sources.inbox.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            with config.sources.inbox.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def assets_snapshot(self, *, for_research: bool = False) -> dict[str, Any]:
        trump = self.trump_monitor.snapshot()
        snapshot = apply_trump_factor_to_asset_snapshot(
            self.asset_monitor.snapshot(for_research=for_research),
            trump["posts"],
        )
        snapshot["outlooks"] = build_asset_outlooks(
            snapshot.get("assets", []),
            snapshot.get("news", []),
            snapshot.get("probabilities", []),
        )
        snapshot["trump"] = trump
        snapshot["runtime"]["trump_status"] = trump["runtime"]["status"]
        return snapshot if for_research else self.translator.decorate(snapshot)

    def trigger_asset_refresh(self) -> bool:
        return self.asset_monitor.trigger_refresh(include_news=True)

    def set_asset_system_notifications(self, enabled: bool) -> bool:
        saved = self.config_store.set_asset_system_notifications(enabled)
        return self.asset_monitor.set_system_notifications_enabled(saved)

    def test_asset_system_notification(self) -> tuple[bool, str | None]:
        return self.asset_monitor.test_system_notification()

    def trigger_trump_refresh(self) -> bool:
        return self.trump_monitor.trigger_refresh()

    def update_x_token(self, payload: dict[str, Any]) -> None:
        if bool(payload.get("clear", False)):
            self.trump_monitor.clear_token()
            return
        token = str(payload.get("token", "")).strip()
        if not token:
            raise ValueError("请输入 X API Bearer Token")
        self.trump_monitor.save_token(token)

    def analysis_credential_status(self, raw=None):
        from .ai_credentials import ModelCredentials
        from .model_providers import PROVIDERS, model_settings
        personal = credential_config_path(self.config_path)
        if raw is None or personal != self.config_path:
            raw = ConfigStore(personal).read()
        settings = model_settings(raw.get("analysis") or {})
        store = ModelCredentials(personal, settings["provider"], settings["base_url"])
        return {**settings, **store.status(), "providers": {
            key: {"label": item.label, "model": item.model, "base_url": item.url} for key, item in PROVIDERS.items()}}

    def update_analysis_credential(self, payload):
        try:
            ConfigStore(credential_config_path(self.config_path)).update_model_credentials(payload)
        except (OSError, RuntimeError):
            raise ValueError("密钥无法保存或读取，请在当前账号重试") from None
        return self.analysis_credential_status()

    def shutdown(self) -> None:
        self._stop_event.set()
        self.instrument_analysis.shutdown()
        self.movement_investigation.shutdown()
        self.briefing_monitor.shutdown()
        if self.assistant is not None:
            self.assistant.shutdown()
        self.translator.shutdown()
        self.forward_monitor.shutdown()
        self.minute_research.shutdown()
        self.asset_monitor.shutdown()
        self.trump_monitor.shutdown()
        self.hynix_adr_monitor.shutdown()
        self.korea_stock_monitor.shutdown()
        self.index_monitor.shutdown()
        self.portfolio_monitor.shutdown()
        for research in list(self._portfolio_researches.values()):
            research.shutdown()
        self.social_monitor.shutdown()
        self.fundamental_monitor.shutdown()
        self.earnings_calendar.shutdown()

    def _scheduler_loop(self) -> None:
        while not self._stop_event.wait(1.0):
            if self._analysis_auto_enabled and time.monotonic() >= self._next_analysis_at:
                self._next_analysis_at = time.monotonic() + 30
                try:
                    self.refresh_portfolio_analyses()
                except Exception:
                    traceback.print_exc()
            with self._lock:
                enabled = self.auto_enabled
                due = time.monotonic() >= self._next_scan_at
                scanning = self.scan_in_progress
            if enabled and due and not scanning:
                self.trigger_scan(follow_with_movement=True)

    def _run_scan(self, *, offline: bool, follow_with_movement: bool) -> None:
        started_at = utc_now()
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
            monitor = NewsMonitor(
                config,
                build_sources(config),
                analyzer,
                NewsStore(config.storage.database),
            )
            summary = monitor.run_once(offline=offline)
            result = _serialize_run(summary, started_at, analyzer_message, offline)
        except Exception as exc:
            traceback.print_exc()
            result = {
                "started_at": iso_utc(started_at),
                "finished_at": iso_utc(utc_now()),
                "fetched": 0,
                "inserted": 0,
                "analyzed": 0,
                "alert_count": 0,
                "errors": [f"{type(exc).__name__}: {exc}"],
                "analyzer": "启动失败",
                "offline": offline,
            }
        finally:
            try:
                from .config import MIN_NEWS_POLL_SECONDS
                interval = load_config(self.config_path).news_interval_seconds
                if not offline:
                    interval = max(MIN_NEWS_POLL_SECONDS, interval)
            except Exception:
                interval = 300 if not offline else 60
            self.invalidate_read_snapshots()
            with self._lock:
                self.last_run = result
                self.scan_in_progress = False
                self._next_scan_at = time.monotonic() + interval
                should_follow = (
                    follow_with_movement
                    and self.auto_enabled
                    and not self._stop_event.is_set()
                    and time.monotonic() >= self._next_movement_at
                )
                if should_follow:
                    self._next_movement_at = time.monotonic() + (300 if self.config_store.read().get("movement_scope") == "all" else 60)
            if should_follow:
                self.trigger_movement_scan()

    def _run_movement_scan(self) -> None:
        started_at = utc_now()
        raw = self.config_store.read()
        movement_scope = _build_movement_scope(all_positions(raw), mode=raw.get("movement_scope", "portfolio"))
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
            focus_symbols = _movement_focus_symbols(movement_scope)
            summary = MarketMovementScanner(
                analyzer,
                focus_symbols=focus_symbols,
            ).run()
            NewsStore(config.storage.database).save_market_movements(list(summary.movements))
            result = _serialize_movement_run(summary, analyzer_message)
            result["monitored_count"] = movement_scope["count"]
            result["retry_after_seconds"] = summary.retry_after_seconds
            if summary.retry_after_seconds:
                with self._lock:
                    self._next_movement_at = max(self._next_movement_at, time.monotonic() + summary.retry_after_seconds)
                    self._movement_not_before = self._next_movement_at
        except Exception as exc:
            result = {
                "started_at": iso_utc(started_at),
                "finished_at": iso_utc(utc_now()),
                "found": 0,
                "direct_evidence": 0,
                "market_counts": {
                    market: 0 for market in movement_scope["markets"]
                },
                "monitored_count": movement_scope["count"],
                "errors": [f"{type(exc).__name__}: {exc}"],
                "analyzer": "启动失败",
            }
        finally:
            self.invalidate_read_snapshots()
            with self._lock:
                self.last_movement_run = result
                self.movement_scan_in_progress = False



class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows SO_REUSEADDR permits multiple live servers on one port, routing
    # requests to an old instance even after a new version reports startup.
    allow_reuse_address = os.name != "nt"
    # Cold page loads and multiple team clients burst beyond the default backlog of five.
    request_queue_size = 128

    def __init__(self, address: tuple[str, int], app_state: AppState):
        super().__init__(address, DashboardHandler)
        self.app_state = app_state
        self.daily_sentiment = None
        self.sentiment_snapshot = None
        config_path = getattr(app_state, "config_path", None)
        if isinstance(config_path, Path):
            from .daily_sentiment import DailySentiment
            from functools import partial
            from .market_mood import public_snapshot
            self.daily_sentiment = DailySentiment(config_path.parent / "data" / "daily_sentiment.db",
                                                  enabled=getattr(app_state, "_analysis_auto_enabled", False))
            self.sentiment_snapshot = partial(public_snapshot, self.daily_sentiment, config_path.parent / "data" / "market_mood.db")
            briefing_monitor = getattr(app_state, "briefing_monitor", None)
            if briefing_monitor is not None:
                briefing_monitor.sentiment_snapshot_provider = self.sentiment_snapshot

    def service_actions(self):
        if self.daily_sentiment is not None:
            self.daily_sentiment.schedule()

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()



class DashboardHandler(DashboardRoutesMixin, BaseHTTPRequestHandler):
    server: DashboardServer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="股票新闻监测可视化软件")
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    start_calendar_warmup()
    try:
        state = AppState(args.config)
        server = DashboardServer((args.host, args.port), state)
    except (OSError, ValueError) as exc:
        print(f"启动失败: {exc}")
        return 2

    url = f"http://{args.host}:{server.server_port}"
    print(f"股票新闻监测软件已启动: {url}")
    print("关闭此窗口或按 Ctrl+C 停止。")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\n软件已停止。")
    finally:
        state.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
