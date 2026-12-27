"""Shared market-data layer classification and read-only access.

Production stores one research.db / monitor.db per member/group workspace.
Most bytes are public inputs (news snapshots, ETF holdings disclosures,
forecast inputs) duplicated into every workspace, while the same tables also
hold private rows (investment plans, research cards, valuation models,
portfolio research). Sharing must therefore be by *kind allowlist*, never by
whole table.

This module is deliberately read-only: it classifies kinds and reads shared
rows through a ``mode=ro`` connection. Nothing here writes, and with no
shared path configured every caller keeps the exact legacy behaviour.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .research_payload import input_text

# input_versions kinds whose payload is public market data, identical for
# every member: news snapshots (observe_news), ETF holdings disclosures
# (etf_research), and GOLD/BTC forecast input contexts (create_forecast).
SHARED_INPUT_KINDS = frozenset({"news", "etf_holdings", "forecast_inputs"})

# Kinds that must never leave the owning workspace. Prefix match on the part
# before ":" so per-portfolio variants (investment_plan:<id>,
# portfolio_research:<id>, ...) stay private too.
PRIVATE_INPUT_KIND_BASES = frozenset({
    "investment_plan",
    "research_card",
    "valuation_model",
    "portfolio_research",
    "portfolio_company_status",
    "portfolio_performance",
    "portfolio_analysis_inputs",
    "portfolio_research_import",
    "portfolio_event_record",
})

# monitor.db tables that are public market data vs per-workspace state.
SHARED_MONITOR_TABLES = frozenset({"news_items", "market_movements"})
PRIVATE_MONITOR_TABLES = frozenset({"alerts"})


def kind_base(kind: str) -> str:
    return str(kind or "").split(":", 1)[0]


def is_shared_input_kind(kind: str) -> bool:
    """True only for allowlisted public kinds; unknown kinds stay private."""
    return kind in SHARED_INPUT_KINDS


def is_private_input_kind(kind: str) -> bool:
    return kind_base(kind) in PRIVATE_INPUT_KIND_BASES


class SharedResearchReader:
    """Read-only view over a shared research.db (public kinds only)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro",
                             uri=True, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def inputs(self, kind: str, limit: int = 50, offset: int = 0) -> dict:
        if not is_shared_input_kind(kind):
            return {"items": [], "total": 0}
        if not self.path.is_file():
            return {"items": [], "total": 0}
        with closing(self._connect()) as db:
            total = db.execute(
                "SELECT COUNT(*) FROM input_versions WHERE kind=?",
                (kind,)).fetchone()[0]
            rows = db.execute(
                "SELECT v.*, (SELECT MIN(observed_at) FROM input_versions p "
                "WHERE p.kind=v.kind AND p.identity=v.identity) "
                "AS first_received_at, 0 AS analysis_count "
                "FROM input_versions v WHERE v.kind=? "
                "ORDER BY v.id DESC LIMIT ? OFFSET ?",
                (kind, max(1, min(limit, 200)), max(0, offset))).fetchall()
        return {"items": [{**dict(r), "payload": json.loads(input_text(r["payload"], r["sha256"])),
                           "source": "shared"} for r in rows],
                "total": total}

    def latest_payloads(self, kind: str) -> list[dict]:
        if not is_shared_input_kind(kind) or not self.path.is_file():
            return []
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT identity, payload, sha256 FROM input_versions WHERE kind=? "
                "AND id IN (SELECT MAX(id) FROM input_versions "
                "WHERE kind=? GROUP BY identity)",
                (kind, kind)).fetchall()
        return [json.loads(input_text(r["payload"], r["sha256"])) for r in rows]
