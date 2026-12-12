from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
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



def _normalized_stock_symbol(symbol: object) -> str:
    normalized = str(symbol or "").upper().rsplit(":", 1)[-1]
    for suffix in (".KS", ".KQ", ".HK", ".SS", ".SZ"):
        if normalized.endswith(suffix):
            return normalized[: -len(suffix)]
    return normalized


def _build_movement_scope(positions: list[dict[str, Any]], *, mode="portfolio") -> dict[str, Any]:
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for position in positions:
        market = str(position.get("market", "")).upper().strip()
        if market not in MOVEMENT_MARKET_ORDER:
            continue
        symbol = str(position.get("symbol", "")).upper().strip()
        normalized_symbol = _normalized_stock_symbol(symbol)
        if not normalized_symbol:
            continue
        key = (market, normalized_symbol)
        by_key[key] = {
            "market": market,
            "symbol": symbol,
            "name": str(position.get("name") or symbol),
            "is_portfolio": True,
            "is_core": False,
        }

    for core in MOVEMENT_CORE_STOCKS:
        market = str(core["market"])
        symbol = str(core["symbol"])
        key = (market, _normalized_stock_symbol(symbol))
        existing = by_key.get(key)
        if existing is not None:
            existing["is_core"] = True
            continue
        by_key[key] = {
            "market": market,
            "symbol": symbol,
            "name": str(core["name"]),
            "is_portfolio": False,
            "is_core": True,
        }

    order = {market: index for index, market in enumerate(MOVEMENT_MARKET_ORDER)}
    items = sorted(
        by_key.values(),
        key=lambda item: (
            order.get(str(item["market"]), len(order)),
            not bool(item["is_portfolio"]),
            str(item["symbol"]),
        ),
    )
    for item in items:
        if item["is_portfolio"] and item["is_core"]:
            item["source"] = "portfolio_core"
            item["source_label"] = "持仓 · 核心"
        elif item["is_portfolio"]:
            item["source"] = "portfolio"
            item["source_label"] = "持仓"
        else:
            item["source"] = "core"
            item["source_label"] = "核心"

    market_counts = {
        market: sum(1 for item in items if item["market"] == market)
        for market in MOVEMENT_MARKET_ORDER
    }
    markets = [market for market in MOVEMENT_MARKET_ORDER if market_counts[market]]
    return {
        "mode": mode,
        "count": None if mode == "all" else len(items),
        "portfolio_count": sum(1 for item in items if item["is_portfolio"]),
        "core_count": len(MOVEMENT_CORE_STOCKS),
        "markets": list(MOVEMENT_MARKET_ORDER) if mode == "all" else markets,
        "market_counts": market_counts,
        "items": items,
    }


def _movement_focus_symbols(scope: dict[str, Any]) -> dict[str, set[str] | None]:
    focused: dict[str, set[str]] = {}
    for item in scope.get("items", []):
        focused.setdefault(str(item["market"]), set()).add(str(item["symbol"]))
    if scope.get("mode") == "all":
        focused.update({market: None for market in ("CN", "HK", "US")})
    return focused


def _record_is_watched(
    record: dict[str, Any],
    watched_keys: set[tuple[str, str]],
) -> bool:
    key = (
        str(record.get("market", "")).upper(),
        _normalized_stock_symbol(record.get("symbol", "")),
    )
    return key in watched_keys


def _attach_trump_factors(
    records: list[dict[str, Any]],
    factors: dict[tuple[str, str], dict[str, Any]],
) -> list[dict[str, Any]]:
    attached = []
    for record in records:
        item = dict(record)
        key = (str(item.get("market", "")), str(item.get("symbol", "")))
        item["trump_factor"] = copy.deepcopy(factors.get(key, _zero_trump_factor()))
        attached.append(item)
    return attached


def _attach_trump_to_movements(
    movements: list[dict[str, Any]],
    posts: list[dict[str, Any]],
    *, include_evidence: bool = True,
) -> list[dict[str, Any]]:
    attached = []
    for movement in movements:
        item = dict(movement)
        factor = build_trump_factor(
            posts,
            market=str(item.get("market", "")),
            symbol=str(item.get("symbol", "")),
            name=str(item.get("name", "")),
            sector=str(item.get("sector", "")),
            include_evidence=include_evidence,
        )
        base_confidence = float(item.get("confidence") or 0.0)
        direction = 1.0 if float(item.get("change_pct") or 0.0) > 0 else -1.0
        alignment = direction * float(factor["score"])
        confidence_adjustment = _clamp(alignment * 0.12, -0.10, 0.12)
        if item.get("live_extended"):
            confidence_adjustment = 0.0
        item["base_confidence"] = round(base_confidence, 4)
        item["confidence"] = round(
            _clamp(base_confidence + confidence_adjustment, 0.0, 1.0),
            4,
        )
        item["trump_confidence_adjustment"] = round(confidence_adjustment, 4)
        item["trump_factor"] = factor
        attached.append(item)
    return attached


def _watch_news_factors(records: list[dict]) -> dict:
    grouped = {}
    for record in sorted(records, key=lambda row: str(row.get("published_at") or ""), reverse=True):
        metadata = record.get("analysis_metadata") or {}
        if (record.get("evidence_status") or metadata.get("evidence_status")) != "supported" or metadata.get("direction_eligible") is False:
            continue
        score = record.get("score")
        if not isinstance(score, (int, float)) or not math.isfinite(score) or abs(score) <= 0.04:
            continue
        if not (record.get("impact_reason") or record.get("analysis_summary")):
            continue
        key = (record.get("market"), _normalized_stock_symbol(record.get("symbol", "")))
        result = grouped.setdefault(key, {"bullish": [], "bearish": [], "bullish_count": 0, "bearish_count": 0})
        side = "bullish" if score > 0 else "bearish"
        result[side + "_count"] += 1
        if len(result[side]) < 3:
            result[side].append(record)
    return grouped


def _combine_sentiment_with_trump(
    sentiment: list[dict[str, object]],
    watchlist: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    values = {
        (str(item["market"]), str(item["symbol"])): dict(item)
        for item in sentiment
    }
    combined = []
    for watch in watchlist:
        key = (str(watch["market"]), str(watch["symbol"]))
        row = values.get(
            key,
            {
                "market": key[0],
                "symbol": key[1],
                "news_count": 0,
                "directional_count": 0,
                "bullish_count": 0,
                "bearish_count": 0,
                "average_score": 0.0,
                "latest_at": None,
            },
        )
        factor = copy.deepcopy(watch.get("trump_factor") or _zero_trump_factor())
        base_score = float(row.get("average_score") or 0.0)
        adjustment = float(factor["score"]) * 0.25
        row["base_average_score"] = round(base_score, 4)
        row["trump_adjustment"] = round(adjustment, 4)
        row["average_score"] = round(_clamp(base_score + adjustment, -1.0, 1.0), 4)
        row["trump_factor"] = factor
        combined.append(row)
    combined.sort(key=lambda item: abs(float(item["average_score"])), reverse=True)
    return combined


def _zero_trump_factor() -> dict[str, Any]:
    return {
        "score": 0.0,
        "direction": "neutral",
        "relevance": 0.0,
        "confidence": 0.0,
        "themes": [],
        "theme_labels": [],
        "post_count": 0,
        "direct_mention": False,
        "reason": "近 72 小时暂无与该标的相关的 Trump X 动态",
        "latest_post_id": "",
        "latest_post_url": "",
        "latest_post_at": "",
    }


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _deduplicate_records(records: list[dict[str, Any]], *, limit: int) -> list[dict[str, Any]]:
    unique: list[dict[str, Any]] = []
    positions: dict[tuple[str, str, str], int] = {}
    for record in records:
        title = re.sub(r"\s+-\s+[^-]{2,60}$", "", str(record.get("title", "")))
        title = re.sub(r"\s+", " ", title).strip().casefold()
        event_key = record.get("event_key") or news_event_key(str(record.get("market", "")), str(record.get("symbol", "")),
            str(record.get("title", "")), str(record.get("news_summary", "")), str(record.get("published_at", "")))
        key = (str(record.get("market", "")), str(record.get("symbol", "")), str(event_key or title))
        position = positions.get(key)
        if position is None:
            positions[key] = len(unique)
            unique.append(record)
        elif _news_copy_rank(record) > _news_copy_rank(unique[position]):
            unique[position] = record
    return unique[:limit]


def _news_copy_rank(record: dict) -> tuple[bool, int]:
    directional = record.get("direction_eligible") is True and abs(float(record.get("score") or 0)) > .04
    return directional, _link_rank(record.get("url"))


def _link_rank(value: object) -> int:
    url = str(value or "")
    if not url.startswith(("http://", "https://")):
        return 0
    return 1 if "news.google.com" in url else 2


def _serialize_run(
    summary: RunSummary,
    started_at: datetime,
    analyzer_message: str,
    offline: bool,
) -> dict[str, Any]:
    return {
        "started_at": iso_utc(started_at),
        "finished_at": iso_utc(utc_now()),
        "fetched": summary.fetched,
        "inserted": summary.inserted,
        "analyzed": summary.analyzed,
        "alert_count": len(summary.alerts),
        "errors": list(summary.errors),
        "analyzer": analyzer_message,
        "offline": offline,
    }


def _serialize_movement_run(
    summary: MovementRunSummary,
    analyzer_message: str,
) -> dict[str, Any]:
    return {
        "scan_id": summary.scan_id,
        "started_at": iso_utc(summary.started_at),
        "finished_at": iso_utc(summary.finished_at),
        "found": len(summary.movements),
        "direct_evidence": sum(1 for item in summary.movements if item.evidence_url.startswith(("http://", "https://"))),
        "market_counts": dict(summary.market_counts),
        "errors": list(summary.errors),
        "analyzer": analyzer_message,
    }


