"""Presentation-independent scope, matching and summaries for workbench reads."""
from __future__ import annotations

import copy
import math
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from .evidence_scope import direction_allowed, evidence_time, target_key
from .models import iso_utc, news_event_key, utc_now
from .stock_mentions import matches_stock
from .trump_monitor import build_trump_factor

if TYPE_CHECKING:
    from .market_scanner import MovementRunSummary
    from .monitor import RunSummary


MOVEMENT_MARKET_ORDER = ("CN", "HK", "US", "KR")
MOVEMENT_CORE_STOCKS = (
    {"market": "KR", "symbol": "005930.KS", "name": "三星电子"},
    {"market": "KR", "symbol": "000660.KS", "name": "SK 海力士"},
)



def watch_index(watchlist):
    return {key: w for w in watchlist
            if (key := target_key({"market": w.market, "symbol": w.symbol})) is not None}


def watched_records(records, watches, *, now, hours, alert_threshold=None):
    """Apply one watch window before any screen-specific limits or translations."""
    start, end = now - timedelta(hours=hours), now + timedelta(minutes=5)
    matched = []
    for row in records:
        watch = watches.get(target_key(row))
        if watch is None:
            continue
        published = evidence_time(row.get("published_at"))
        if not published or not start <= published <= end:
            continue
        if alert_threshold is not None:
            created = evidence_time(row.get("alert_created_at"))
            if not created or not start <= created <= end or abs(float(row.get("score") or 0)) < alert_threshold:
                continue
        if row.get("source") not in {"manual", "local-inbox"} and not matches_stock(
                f"{row.get('title', '')} {row.get('news_summary', '')}", watch):
            continue
        # Attribute equivalent spellings to the configured instrument without
        # mutating the shared SQLite snapshot (also used by investigation).
        if (row.get("market"), row.get("symbol")) != (watch.market, watch.symbol):
            row = {**row, "market": watch.market, "symbol": watch.symbol}
        matched.append(row)
    return _deduplicate_records(matched, limit=10000)


def _build_movement_scope(positions: list[dict[str, Any]], *, mode="portfolio") -> dict[str, Any]:
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for position in positions:
        market = str(position.get("market", "")).upper().strip()
        if market not in MOVEMENT_MARKET_ORDER:
            continue
        symbol = str(position.get("symbol", "")).upper().strip()
        key = target_key(position)
        if not key:
            continue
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
        key = target_key(core)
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


def _scoped_movements(rows, scope, extended_symbols=()):
    targets = {target_key(item): item for item in scope["items"]}
    result = []
    for row in rows:
        key = target_key(row)
        if not key:
            continue
        item = targets.get(key)
        if not item and (scope["mode"] != "all" or key[0] not in {"CN", "HK", "US"}):
            continue
        if key[0] == "US" and key[1] in extended_symbols:
            continue
        result.append({**row, "monitor_source": item["source"] if item else "market",
                       "monitor_source_label": item["source_label"] if item else "市场发现"})
    return result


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
        if (record.get("evidence_status") or metadata.get("evidence_status")) != "supported" or not direction_allowed(record):
            continue
        score = record.get("score")
        if not isinstance(score, (int, float)) or not math.isfinite(score) or abs(score) <= 0.04:
            continue
        if not (record.get("impact_reason") or record.get("analysis_summary")):
            continue
        key = target_key(record)
        if key is None:
            continue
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


