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
from datetime import datetime, timedelta, timezone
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
from .read_snapshot import ReadSnapshotTimeout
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


import sys as _sys

def _wa(name: str, default=None):
    mod = _sys.modules.get("quant_news_monitor.webapp")
    return getattr(mod, name, default) if mod is not None else default
from .webapp_signals import *  # noqa: F401,F403

class DashboardRoutesMixin:

    def _local_assistant(self) -> bool:
        return (type(self.server) is _wa("DashboardServer")
                and self.server.server_address[0] in {"127.0.0.1", "::1"}
                and self.client_address[0] in {"127.0.0.1", "::1"})

    def _account_analysis_allowed(self) -> bool:
        return self._local_assistant()

    def _trusted_request(self) -> bool:
        try:
            host = urlparse("http://" + self.headers.get("Host", ""))
            allowed = {"127.0.0.1", "localhost", "::1", self.server.server_address[0]}
            origin = self.headers.get("Origin")
            valid = host.hostname in allowed and host.port == self.server.server_port
            if origin:
                parsed = urlparse(origin)
                valid = valid and parsed.scheme == "http" and parsed.netloc == host.netloc
        except ValueError:
            valid = False
        if not valid:
            self._send_json({"error": "不允许外部页面访问本机监测服务"}, status=HTTPStatus.FORBIDDEN)
        return valid

    def do_GET(self) -> None:
        if not self._trusted_request():
            return
        try:
            try:
                self._dispatch_get()
            except ReadSnapshotTimeout as exc:
                self._send_json({"error": str(exc), "retry_after_seconds": 1}, status=HTTPStatus.SERVICE_UNAVAILABLE)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def _dispatch_get(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/daily-sentiment":
            self._send_json(self.server.daily_sentiment.snapshot(curves=True))
            return
        if parsed.path in {"/api/sentimentrader", "/api/sentimentrader/settings"}:
            if not self._account_analysis_allowed():
                self._send_json({"error": "请在本机或登录后的账号中配置数据源"}, status=HTTPStatus.FORBIDDEN)
                return
            from .sentimentrader import client
            try:
                source = client(self.server.app_state.config_path)
                self._send_json(source.settings() if parsed.path.endswith('/settings') else source.snapshot())
            except (OSError, ValueError):
                self._send_json({"error": "数据账号读取失败，请重新配置"}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path.startswith("/api/assistant/"):
            if not self._local_assistant():
                self._send_json({"available": False, "error": "本地助手仅在桌面本机服务启用"}, status=HTTPStatus.FORBIDDEN)
                return
            try:
                if parsed.path == "/api/assistant/status":
                    self._send_json({"available": True, **self.server.app_state.assistant.status()})
                elif parsed.path.startswith("/api/assistant/jobs/"):
                    self._send_json(self.server.app_state.assistant.get(parsed.path.rsplit("/", 1)[1]))
                else:
                    self._send_json({"error": "接口不存在"}, status=HTTPStatus.NOT_FOUND)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path in {"/api/investment", "/api/investment/export"}:
            query = parse_qs(parsed.query)
            portfolio_id = (query.get("portfolio_id") or ["default"])[0]
            try:
                _wa("get_portfolio", get_portfolio)(self.server.app_state.config_store.read(), portfolio_id)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            rows = investment.plans(self.server.app_state.portfolio_ledger, include_archived=True, portfolio_id=portfolio_id)
            if parsed.path.endswith("/export"):
                identifier = (query.get("id") or [""])[0]
                row = next((r for r in rows if r["plan"]["id"] == identifier), None)
                if row is None:
                    self._send_json({"error": "方案不存在"}, status=HTTPStatus.NOT_FOUND)
                else:
                    self._send_json({"format": "stock-investment-plan", "plan": row["plan"]}, download_name="STock-investment-plan.json")
            else:
                self._send_json({"items": rows})
            return
        if parsed.path.startswith("/api/research"):
            try:
                state = self.server.app_state
                query = parse_qs(parsed.query)
                value = lambda key,default: (query.get(key) or [default])[0]
                if parsed.path == "/api/research/earnings/annotations":
                    result = state.earnings_calendar.annotations()
                elif parsed.path in {"/api/research/earnings", "/api/research/earnings/export"}:
                    result = state.earnings_calendar.query(search=value("search", ""), days=value("days", "30"),
                        scope=value("scope", "liquid"), sort=value("sort", "date"), include_unknown=value("include_unknown", "0") == "1",
                        offset=int(value("offset", 0)), limit=10000 if parsed.path.endswith("/export") else 100)
                    if parsed.path.endswith("/export"):
                        self._send_json(result, download_name="quantify-earnings-calendar.json")
                        return
                elif parsed.path == "/api/research/companies":
                    result = state.company_research()
                elif parsed.path == "/api/research/etf":
                    symbol = value("symbol", "").strip().upper()
                    if hasattr(state, "targets") and not state.visible_funds({symbol: True}, state.targets()):
                        raise ValueError("ETF须为当前共享组合或配置方案中的标的")
                    result = _wa("cached_etf", cached_etf)(state.portfolio_ledger, symbol)
                elif parsed.path == "/api/research/cards":
                    result = state.research_ledger.cards(search=value("search", ""), stance=value("stance", "all"), offset=int(value("offset", 0)))
                elif parsed.path == "/api/research/valuations":
                    result = state.research_ledger.valuations(offset=int(value("offset", 0)))
                elif parsed.path == "/api/research/inputs" and value("kind","all") == "etf_holdings":
                    result = state.etf_inputs(offset=int(value("offset",0)))
                elif parsed.path == "/api/research/inputs":
                    result = state.research_ledger.inputs(value("kind","all"),offset=int(value("offset",0)))
                    for item in result["items"]:
                        item["display"] = state.translator.decorate(item["payload"])
                elif parsed.path.startswith("/api/research/inputs/"):
                    result = state.research_ledger.input_detail(int(parsed.path.rsplit("/",1)[1]))
                    result["display"] = state.translator.decorate(result["payload"])
                elif parsed.path.startswith("/api/research/forecasts/"):
                    result = state.research_ledger.detail(parsed.path.rsplit("/",1)[1])
                    result["news_display"] = state.translator.decorate(result["inputs"].get("news", []))
                elif parsed.path in {"/api/research","/api/research/export"}:
                    if parsed.path.endswith("/export") and value("type","") == "inputs":
                        inputs = state.research_ledger.inputs(value("kind","all"),limit=200)
                        result = {"schema_version":1,"exported_at":_wa("iso_utc", iso_utc)(_wa("utc_now", utc_now)()),"total_matching":inputs["total"],
                                  "exported_count":len(inputs["items"]),"truncated":inputs["total"]>len(inputs["items"]),
                                  # Shared row IDs belong to another database, rolling rows have no version ID.
                                  "inputs":[{**row, "versions": [], "analyses": []}
                                            if row.get("source") == "shared" or not row["id"]
                                            else state.research_ledger.input_detail(row["id"])
                                            for row in inputs["items"]]}
                        self._send_json(result,download_name="quantify-input-versions.json")
                        return
                    filters = {key:value(key,"all") for key in ("asset","horizon","status")}
                    result = state.forward_monitor.snapshot(**filters,offset=int(value("offset",0)))
                    if parsed.path.endswith("/export"):
                        records,total = state.research_ledger.forecasts(**filters,limit=1000)
                        result = {"schema_version":1,"exported_at":_wa("iso_utc", iso_utc)(_wa("utc_now", utc_now)()),"total_matching":total,
                                  "exported_count":len(records),"truncated":total>len(records),
                                  "records":[state.research_ledger.detail(row["id"]) for row in records]}
                        self._send_json(result,download_name="quantify-forward-records.json")
                        return
                else:
                    raise ValueError("记录接口不存在")
                self._send_json(result)
            except (ValueError,TypeError) as exc:
                self._send_json({"error":str(exc)},status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/social":
            query = parse_qs(parsed.query)
            try:
                self._send_json(self.server.app_state.translator.decorate(self.server.app_state.social_monitor.snapshot(
                    hours=int((query.get("hours") or [24])[0]),
                    platform=(query.get("platform") or ["all"])[0],
                    sample_scope=(query.get("sample_scope") or ["all"])[0],
                    sample_query=(query.get("sample_query") or [""])[0],
                )))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/portfolios":
            try:
                self._send_json(self.server.app_state.portfolio_directory())
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/portfolio/records":
            try:
                identifier = (parse_qs(parsed.query).get("portfolio_id") or ["default"])[0]
                self._send_json(self.server.app_state.config_store.portfolio_records(identifier))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/movements/investigation":
            query = parse_qs(parsed.query)
            try:
                investigation = self.server.app_state.movement_investigation
                market, symbol = (query.get("market") or [""])[0], (query.get("symbol") or [""])[0]
                if query.get("automatic") == ["1"]:
                    self._send_json(investigation.ensure(market, symbol, force=query.get("force") == ["1"]))
                else:
                    self._send_json(investigation.snapshot(
                        market, symbol, (query.get("movement_signature") or [""])[0]))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path in {"/api/analysis-skills", "/api/briefing-skills"}:
            if not self._account_analysis_allowed():
                self._send_json({"error": "Skill 仅在本机管理"}, status=HTTPStatus.FORBIDDEN)
            else:
                from .analysis_skills import read_skills
                self._send_json(read_skills(self.server.app_state.config_store,
                                           'briefing' if parsed.path == '/api/briefing-skills' else 'analysis'))
            return
        if parsed.path == "/api/portfolio/instrument-analysis":
            try:
                identifier = (parse_qs(parsed.query).get("portfolio_id") or ["default"])[0]
                self._send_json(self.server.app_state.instrument_analysis.snapshot(identifier))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path in {"/api/portfolio/instrument-analysis.pdf", "/api/portfolio/instrument-analysis/portfolio.pdf"}:
            query = parse_qs(parsed.query)
            identifier = (query.get("portfolio_id") or ["default"])[0]
            analysis = self.server.app_state.instrument_analysis
            try:
                if parsed.path.endswith("/portfolio.pdf"):
                    filename, content = analysis.export_portfolio_pdf(identifier)
                else:
                    filename, content = analysis.export_pdf(identifier, (query.get("target") or [""])[0],
                                                            (query.get("generated_at") or [None])[0])
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            except (OSError, RuntimeError, ImportError):
                self._send_json({"error": "AI 分析 PDF 暂时无法导出，请稍后重试"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return
            self._send_attachment(filename, content, "application/pdf", "STock-AI-analysis.pdf")
            return
        if parsed.path == "/api/portfolio/export.xlsx":
            try:
                identifier = (parse_qs(parsed.query).get("portfolio_id") or ["default"])[0]
                filename, content = self.server.app_state.export_portfolio(identifier)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            except (OSError, RuntimeError):
                self._send_json({"error": "组合快照暂时无法导出，请稍后重试"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return
            self._send_xlsx(filename, content)
            return
        if parsed.path == "/api/watchlist/whitelist":
            self._send_json({"items": self.server.app_state.config_store.read().get("stock_whitelist", [])})
            return
        if parsed.path == "/api/dashboard":
            try:
                query = parse_qs(parsed.query)
                options = {"compact": True} if query.get("details") == ["0"] else {}
                self._send_json(self.server.app_state.dashboard((query.get("portfolio_id") or ["default"])[0], **options))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/portfolio/snapshot":
            try:
                identifier = (parse_qs(parsed.query).get("portfolio_id") or ["default"])[0]
                self._send_json(self.server.app_state.portfolio_snapshot(identifier))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/portfolio/dividend-announcements":
            try:
                from . import dividend_announcements
                query = parse_qs(parsed.query)
                identifier = (query.get("portfolio_id") or ["default"])[0]
                account = _wa("get_portfolio", get_portfolio)(self.server.app_state.config_store.read(), identifier)
                market = (query.get("market") or [""])[0]
                symbol = (query.get("symbol") or [""])[0]
                if not any(p["market"] == market and p["symbol"] == symbol for p in account.get("positions", [])):
                    raise ValueError("请选择当前组合的持仓")
                self._send_json(dividend_announcements.lookup(market, symbol))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path in {"/api/runtime", "/api/portfolio/details"}:
            try:
                query = parse_qs(parsed.query)
                identifier = (query.get("portfolio_id") or ["default"])[0]
                result = self.server.app_state.runtime_snapshot(identifier) if parsed.path == "/api/runtime" else self.server.app_state.portfolio_details(
                    identifier, (query.get("market") or [None])[0], (query.get("symbol") or [None])[0])
                self._send_json(result)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/news/instrument":
            try:
                query = parse_qs(parsed.query)
                self._send_json(self.server.app_state.instrument_news_snapshot(
                    (query.get('market') or [''])[0], (query.get('symbol') or [''])[0]))
            except ValueError as error:
                self._send_json({'error': str(error)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/news":
            try:
                language = (parse_qs(parsed.query).get("language") or ["all"])[0]
                options = {"cached": True} if parse_qs(parsed.query).get("cached") == ["1"] else {}
                self._send_json(self.server.app_state.news_snapshot(language=language, **options))
            except ValueError as error:
                self._send_json({"error": str(error)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/health":
            self._send_json({"status": "ok", "build_id": self.server.app_state.build_id,
                             "ui_build_id": self.server.app_state.ui_build_id})
            return
        if parsed.path == "/api/features":
            self._send_json(self.server.app_state.feature_status())
            return
        if parsed.path == "/api/fundamentals":
            self._send_json(self.server.app_state.fundamental_monitor.snapshot())
            return
        if parsed.path == "/api/securities/resolve":
            from .security_master import resolve
            query = parse_qs(parsed.query)
            try:
                self._send_json(resolve((query.get("market") or [""])[0], (query.get("symbol") or [""])[0]))
            except (ValueError, OSError, RuntimeError) as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/portfolio/research":
            try:
                query = parse_qs(parsed.query)
                research = self.server.app_state.get_portfolio_research((query.get("portfolio_id") or ["default"])[0])
                year = int(query["year"][0]) if "year" in query else None
                if query.get("daily") == ["1"]:
                    if not year or not 2000 <= year <= datetime.now(timezone.utc).year:
                        raise ValueError("每日盈亏年份无效")
                    self._send_json(research.daily_snapshot(year, simulate=query.get("simulate") == ["1"]))
                    return
                research.ensure_analysis(year)
                target = research.company_target(query.get("target", [None])[0])
                research.ensure_company(target)
                self._send_json(research.snapshot(year, target=target))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/briefings/pdf":
            query = parse_qs(parsed.query)
            try:
                path = self.server.app_state.briefing_monitor.pdf_file((query.get("id") or [""])[0])
                content = path.read_bytes()
            except (KeyError, FileNotFoundError):
                self._send_json({"error": "PDF尚未生成或文件已移走，请重新导出"}, status=HTTPStatus.NOT_FOUND)
                return
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            except OSError:
                self._send_json({"error": "PDF暂时无法读取，请重新导出"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return
            disposition = "attachment" if query.get("download") == ["1"] else "inline"
            self.send_response(HTTPStatus.OK.value)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Content-Disposition", f"{disposition}; filename=\"STock-briefing.pdf\"; filename*=UTF-8''{quote(path.name, safe='')}")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(content)
            return
        if parsed.path in {"/api/briefings", "/api/briefings/report"}:
            try:
                query = parse_qs(parsed.query)
                monitor = self.server.app_state.briefing_monitor
                result = monitor.get((query.get("id") or [""])[0]) if parsed.path.endswith("/report") else monitor.snapshot(limit=100)
                self._send_json(result)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/portfolio/backtests":
            from .backtest_archive import read
            try:
                query = parse_qs(parsed.query)
                research = self.server.app_state.get_portfolio_research((query.get("portfolio_id") or ["default"])[0])
                self._send_json(read(research, (query.get("id") or [None])[0]))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/assets":
            self._send_json(self.server.app_state.assets_snapshot())
            return
        if parsed.path == "/api/indices":
            self._send_json(self.server.app_state.index_monitor.snapshot())
            return
        if parsed.path == "/api/market-mood":
            result = self.server.sentiment_snapshot()
            self._send_json(result)
            return
        if parsed.path == "/api/funds/search":
            query = (parse_qs(parsed.query).get("q") or [""])[0]
            try:
                self._send_json(self.server.app_state.search_funds(query))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except (OSError, RuntimeError, json.JSONDecodeError) as exc:
                self._send_json(
                    {"error": f"基金检索暂时不可用：{exc}"},
                    status=HTTPStatus.BAD_GATEWAY,
                )
            return
        if parsed.path == '/api/short-term/catalog':
            self._send_json({'models':MODELS,'strategies':STRATEGIES,'benchmarks':DEFAULT_BENCHMARKS})
            return
        if parsed.path in {'/api/short-term/research', '/api/short-term/record'}:
            query = parse_qs(parsed.query)
            try:
                research = self.server.app_state.minute_research
                if parsed.path.endswith('/record'):
                    result = research.record((query.get('id') or [''])[0])
                else:
                    result = research.snapshot((query.get('market') or [''])[0], (query.get('symbol') or [''])[0])
                self._send_json(result)
            except ValueError as exc:
                self._send_json({'error': str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/short-term":
            query = parse_qs(parsed.query, keep_blank_values=True)
            market = (query.get("market") or [""])[0].strip().upper()
            symbol = (query.get("symbol") or [""])[0].strip().upper()
            mode = (query.get("mode") or ["daily"])[0]
            try:
                if market not in {"US", "CN", "HK", "KR"} or mode not in {"daily", "intraday", "forecast"}:
                    raise ValueError("不支持的研判市场或周期")
                duration = {}
                for unit in ('hours', 'minutes'):
                    if unit in query:
                        try:
                            duration[unit] = int(query[unit][0])
                        except ValueError:
                            raise ValueError("预测时长须为整数小时或整数分钟") from None
                if mode == 'forecast':
                    forecast_duration_minutes(**duration)
                chart = self.server.app_state.portfolio_chart(market, symbol, "1d", "intraday")
                self._send_json(_wa("analyze_short_term", analyze_short_term)(chart, market, symbol, mode, **duration))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except (OSError, RuntimeError, json.JSONDecodeError) as exc:
                self._send_json({"error": f"研判行情暂不可用：{exc}"}, status=HTTPStatus.BAD_GATEWAY)
            return
        if parsed.path == "/api/portfolio/chart":
            query = parse_qs(parsed.query, keep_blank_values=True)
            market = (query.get("market") or [""])[0]
            symbol = (query.get("symbol") or [""])[0]
            period = (query.get("period") or [None])[0]
            mode = (query.get("mode") or ["daily"])[0]
            interval = (query.get("interval") or [None])[0]
            try:
                self._send_json(
                    self.server.app_state.portfolio_chart(
                        market, symbol, period, mode, **({"interval": interval} if interval is not None else {})
                    )
                )
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except (OSError, RuntimeError, json.JSONDecodeError) as exc:
                self._send_json(
                    {"error": f"历史行情暂时不可用：{exc}",
                     "retry_after_seconds": getattr(exc, "retry_after_seconds", 20)},
                    status=HTTPStatus.BAD_GATEWAY,
                )
            return
        self._serve_static(parsed.path)

    def do_POST(self) -> None:
        if not self._trusted_request():
            return
        try:
            self._dispatch_post()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def _dispatch_post(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/assistant/"):
            if not self._local_assistant():
                self._send_json({"error": "本地助手不向远程客户端开放"}, status=HTTPStatus.FORBIDDEN)
                return
            try:
                payload = self._read_json(max_length=12_000)
                if parsed.path == "/api/assistant/ask":
                    self._send_json(self.server.app_state.assistant.submit(payload), status=HTTPStatus.ACCEPTED)
                elif parsed.path == "/api/assistant/cancel":
                    self._send_json(self.server.app_state.assistant.cancel(str(payload.get("id", ""))))
                else:
                    self._send_json({"error": "接口不存在"}, status=HTTPStatus.NOT_FOUND)
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        try:
            payload = self._read_json(max_length=1_400_000 if parsed.path in {"/api/research/etf/import", "/api/portfolio/analysis.xlsx", "/api/portfolio/analysis.pdf"} or parsed.path.startswith("/api/investment/") else 550_000 if parsed.path == "/api/portfolio/research" else 64_000)
            if parsed.path in {"/api/sentimentrader/settings", "/api/sentimentrader/catalog", "/api/sentimentrader/refresh"}:
                if not self._account_analysis_allowed():
                    self._send_json({"error": "请在本机或登录后的账号中配置数据源"}, status=HTTPStatus.FORBIDDEN)
                    return
                from .sentimentrader import client
                source = client(self.server.app_state.config_path)
                if parsed.path.endswith('/settings'):
                    result = source.update(payload)
                elif parsed.path.endswith('/catalog'):
                    result = source.catalog()
                else:
                    result = source.snapshot(refresh=True)
                self._send_json(result)
                return
            if parsed.path in {"/api/portfolio/instrument-analysis.pdf", "/api/portfolio/instrument-analysis/portfolio.pdf"}:
                if not self._account_analysis_allowed():
                    self._send_json({"error": "标的模型分析仅在本机使用"}, status=HTTPStatus.FORBIDDEN)
                    return
                identifier = payload.get("portfolio_id")
                if not isinstance(identifier, str):
                    raise ValueError("请选择要导出的持仓组合")
                try:
                    analysis = self.server.app_state.instrument_analysis
                    if parsed.path.endswith("/portfolio.pdf"):
                        filename, content = analysis.export_fresh_portfolio_pdf(identifier)
                    else:
                        filename, content = analysis.export_fresh_pdf(identifier, payload.get("target"))
                except (OSError, RuntimeError, ImportError):
                    self._send_json({"error": "本轮分析暂时无法导出，请稍后重试"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                    return
                self._send_attachment(filename, content, "application/pdf", "STock-AI-analysis.pdf")
                return
            if parsed.path in {"/api/portfolio/analysis.xlsx", "/api/portfolio/analysis.pdf"}:
                from .portfolio_analysis_export import build_analysis_workbook
                identifier = payload.get("portfolio_id")
                requested = (parse_qs(parsed.query).get("portfolio_id") or [identifier])[0]
                if not isinstance(identifier, str) or requested != identifier:
                    raise ValueError("导出组合编号不一致，请重新导出")
                account = _wa("get_portfolio", get_portfolio)(self.server.app_state.config_store.read(), identifier)
                if parsed.path.endswith('.pdf'):
                    from .portfolio_analysis_pdf import build_analysis_pdf
                    filename, content = build_analysis_pdf(account, payload, captured_at=_wa("utc_now", utc_now)())
                    self._send_attachment(filename, content, 'application/pdf', 'STock-portfolio-analysis.pdf')
                else:
                    filename, content = build_analysis_workbook(account, payload, captured_at=_wa("utc_now", utc_now)())
                    self._send_xlsx(filename, content)
                return
            if parsed.path in {"/api/briefings/settings", "/api/briefings/run", "/api/briefings/export"}:
                monitor = self.server.app_state.briefing_monitor
                if parsed.path.endswith("/settings"):
                    self._send_json(monitor.update_settings(payload))
                elif parsed.path.endswith("/export"):
                    try:
                        result = monitor.export_pdf(payload.get("id", ""))
                    except KeyError:
                        self._send_json({"error": "报告不存在"}, status=HTTPStatus.NOT_FOUND)
                        return
                    self._send_json(result, status=HTTPStatus.ACCEPTED if result.get("accepted") else HTTPStatus.OK)
                else:
                    result = monitor.trigger(payload.get("market", "GLOBAL"), payload.get("kind"), payload.get("date"), refresh=payload.get("refresh", False))
                    self._send_json(result, status=HTTPStatus.ACCEPTED if result.get("accepted") else HTTPStatus.OK)
                return
            if parsed.path.startswith('/api/short-term/'):
                research = self.server.app_state.minute_research
                if parsed.path == '/api/short-term/research/settings':
                    self._send_json(research.configure(payload))
                    return
                market, symbol = target_key(payload.get('market',''), payload.get('symbol',''))
                if parsed.path in {'/api/short-term/predict','/api/short-term/strategies'}:
                    duration = {unit: payload[unit] for unit in ('hours', 'minutes') if unit in payload}
                    minutes = forecast_duration_minutes(**duration)
                    if payload.get('model_id') not in (None,'auto') and payload['model_id'] not in MODELS:
                        raise ValueError('未知预测策略')
                    try:
                        chart = self.server.app_state.portfolio_chart(market,symbol,'1d','intraday')
                    except (RuntimeError,OSError) as exc:
                        self._send_json({'error':f'分钟行情暂不可用：{exc}'},status=HTTPStatus.BAD_GATEWAY)
                        return
                    result=research.inspect_strategies(market,symbol,chart) if parsed.path.endswith('/strategies') else research.issue(market,symbol,chart,minutes=minutes,model_id=payload.get('model_id'))
                    self._send_json(result)
                elif parsed.path == '/api/short-term/research/watch':
                    research.register(market,symbol,payload.get('enabled',True))
                    self._send_json(research.snapshot(market,symbol))
                elif parsed.path == '/api/short-term/research/run':
                    research.register(market,symbol)
                    self._send_json({'accepted':research.trigger()},status=HTTPStatus.ACCEPTED)
                elif parsed.path == '/api/short-term/research/rollback':
                    research.rollback(market,symbol,payload.get('horizon',30))
                    self._send_json(research.snapshot(market,symbol))
                else:
                    self._send_json({'error':'接口不存在'},status=HTTPStatus.NOT_FOUND)
                return
            if parsed.path.startswith(("/api/portfolio/", "/api/investment/")):
                portfolio_id = (parse_qs(parsed.query).get("portfolio_id") or [payload.get("portfolio_id", "default")])[0]
                _wa("get_portfolio", get_portfolio)(self.server.app_state.config_store.read(), portfolio_id)
                payload["portfolio_id"] = portfolio_id
            if parsed.path == "/api/indices/settings":
                self._send_json(self.server.app_state.index_monitor.configure(payload.get("selected_ids")))
                return
            if parsed.path == "/api/portfolios":
                result = self.server.app_state.config_store.save_portfolio(payload.get("name"), payload.get("id"))
                self._send_json(result)
                return
            if parsed.path in {"/api/investment/preview", "/api/investment/import", "/api/investment/save"}:
                ledger = self.server.app_state.portfolio_ledger
                if parsed.path.endswith("/preview"):
                    plan, warnings = investment.parse_payload(payload)
                    result = {"plan": plan, "warnings": warnings}
                elif parsed.path.endswith("/import"):
                    result = investment.import_plan(ledger, payload, portfolio_id)
                else:
                    result = investment.save(ledger, payload, portfolio_id)
                self._send_json(result)
                return
            if parsed.path == "/api/research/earnings/refresh":
                accepted = self.server.app_state.earnings_calendar.trigger_refresh()
                self._send_json({"accepted": accepted, "runtime": self.server.app_state.earnings_calendar.runtime()},
                                status=HTTPStatus.ACCEPTED if accepted else HTTPStatus.CONFLICT)
                return
            if parsed.path == "/api/research/etf/import":
                self._send_json(_wa("import_payload", import_payload)(self.server.app_state.research_ledger, payload), status=HTTPStatus.CREATED)
                return
            if parsed.path == "/api/features/restore":
                self._send_json(self.server.app_state.restore_features())
                return
            if parsed.path == "/api/fundamentals/refresh":
                accepted = self.server.app_state.fundamental_monitor.trigger_refresh()
                self._send_json({"accepted": accepted}, status=HTTPStatus.ACCEPTED if accepted else HTTPStatus.CONFLICT)
                return
            if parsed.path == "/api/research/cards":
                result = self.server.app_state.research_ledger.save_card(payload)
                self._send_json(result, status=HTTPStatus.CREATED)
                return
            if parsed.path == "/api/research/valuations":
                result = self.server.app_state.research_ledger.save_valuation(payload)
                self._send_json(result, status=HTTPStatus.CREATED)
                return
            if parsed.path == "/api/research/settings":
                self.server.app_state.forward_monitor.configure(payload)
                self._send_json({"ok":True})
                return
            if parsed.path == "/api/social/refresh":
                accepted = self.server.app_state.social_monitor.trigger_refresh(payload.get("platform"), manual=True)
                result = {"accepted": True} if accepted else {"accepted": False, "error": "采集任务正在运行，请等待本轮完成"}
                self._send_json(result, status=HTTPStatus.ACCEPTED if accepted else HTTPStatus.CONFLICT)
                return
            if parsed.path == "/api/social/settings":
                self.server.app_state.social_monitor.configure(payload)
                self._send_json({"ok": True})
                return
            if parsed.path == "/api/social/import":
                result = self.server.app_state.social_monitor.import_posts(payload)
                self._send_json(result, status=HTTPStatus.CREATED)
                return
            if parsed.path == "/api/scan":
                accepted = self.server.app_state.trigger_scan(
                    offline=bool(payload.get("offline", False))
                )
                status = HTTPStatus.ACCEPTED if accepted else HTTPStatus.CONFLICT
                self._send_json({"accepted": accepted}, status=status)
                return
            if parsed.path == "/api/movements/scan":
                accepted = self.server.app_state.trigger_movement_scan()
                status = HTTPStatus.ACCEPTED if accepted else HTTPStatus.CONFLICT
                self._send_json({"accepted": accepted}, status=status)
                return
            if parsed.path == "/api/movements/investigation":
                if not self._local_assistant():
                    self._send_json({"error": "异动模型分析仅在本机使用"}, status=HTTPStatus.FORBIDDEN)
                    return
                result = self.server.app_state.movement_investigation.request(
                    payload.get("market", ""), payload.get("symbol", ""), force=payload.get("force") is True)
                self._send_json(result, status=HTTPStatus.ACCEPTED if result["status"] == "running" else HTTPStatus.OK)
                return
            if parsed.path == "/api/assets/refresh":
                accepted = self.server.app_state.trigger_asset_refresh()
                status = HTTPStatus.ACCEPTED if accepted else HTTPStatus.CONFLICT
                self._send_json({"accepted": accepted}, status=status)
                return
            if parsed.path == "/api/assets/notifications":
                enabled = self.server.app_state.set_asset_system_notifications(
                    bool(payload.get("enabled", False))
                )
                self._send_json({"ok": True, "enabled": enabled})
                return
            if parsed.path == "/api/assets/alert-test":
                sent, error = self.server.app_state.test_asset_system_notification()
                status = HTTPStatus.OK if sent else HTTPStatus.SERVICE_UNAVAILABLE
                self._send_json({"ok": sent, "error": error}, status=status)
                return
            if parsed.path == "/api/trump/refresh":
                accepted = self.server.app_state.trigger_trump_refresh()
                status = HTTPStatus.ACCEPTED if accepted else HTTPStatus.CONFLICT
                self._send_json({"accepted": accepted}, status=status)
                return
            if parsed.path == "/api/trump/token":
                self.server.app_state.update_x_token(payload)
                self._send_json({"ok": True})
                return
            if parsed.path == "/api/analysis/credential":
                self._send_json(self.server.app_state.update_analysis_credential(payload))
                return
            if parsed.path == "/api/analysis/test":
                from .config import analysis_config_from_raw
                from .model_providers import test_connection
                store = self.server.app_state.config_store
                configured = analysis_config_from_raw(store.read(), store.path)
                test_connection(configured, payload)
                self._send_json({"ok": True})
                return
            if parsed.path == "/api/auto":
                self.server.app_state.set_auto(bool(payload.get("enabled", False)))
                self._send_json({"ok": True})
                return
            if parsed.path == "/api/watchlist/whitelist":
                if payload.get("action", "add") == "add":
                    from .security_master import resolve
                    try:
                        identity = resolve(str(payload.get("market", "")), str(payload.get("symbol", "")))
                    except RuntimeError as exc:
                        raise ValueError(f"证券识别暂不可用：{exc}") from exc
                    payload = {**payload, "market": identity["market"], "symbol": identity["symbol"], "name": identity["name"]}
                item = self.server.app_state.config_store.save_stock_whitelist(payload)
                self._send_json({"item": item})
                return
            if parsed.path == "/api/watchlist":
                item = self.server.app_state.add_watch_item(payload)
                self._send_json({"item": item}, status=HTTPStatus.CREATED)
                return
            if parsed.path == "/api/watchlist/replace":
                from .security_master import resolve
                previous = payload.get("previous")
                if not isinstance(previous, dict):
                    raise ValueError("缺少原股票标识")
                try:
                    identity = resolve(str(payload.get("market", "")), str(payload.get("symbol", "")))
                except RuntimeError as exc:
                    raise ValueError(f"证券识别暂不可用：{exc}") from exc
                item = self.server.app_state.config_store.add_watch_item(identity, replace=(
                    str(previous.get("market", "")).upper(), str(previous.get("symbol", "")).upper()))
                self._send_json({"item": item})
                return
            if parsed.path == "/api/portfolio/positions":
                item = self.server.app_state.add_position(payload)
                self._send_json({"item": item}, status=HTTPStatus.CREATED)
                return
            if parsed.path == "/api/portfolio/principal":
                amount = self.server.app_state.config_store.set_portfolio_principal(payload.get("principal_cny"), portfolio_id)
                self._send_json({"principal_cny": amount})
                return
            if parsed.path == "/api/portfolio/dividends":
                self._send_json({"item": self.server.app_state.config_store.save_dividend(payload)})
                return
            if parsed.path == "/api/portfolio/trades":
                self._send_json({"item": self.server.app_state.config_store.add_historical_trade(payload)}, status=HTTPStatus.CREATED)
                self.server.app_state.trigger_portfolio_refresh()
                return
            if parsed.path in {"/api/analysis-skills", "/api/briefing-skills"}:
                if not self._account_analysis_allowed():
                    self._send_json({"error": "Skill 仅在本机管理"}, status=HTTPStatus.FORBIDDEN)
                else:
                    from .analysis_skills import save_skills
                    self._send_json(save_skills(self.server.app_state.config_store, payload,
                                               'briefing' if parsed.path == '/api/briefing-skills' else 'analysis'))
                return
            if parsed.path == "/api/portfolio/records":
                self._send_json(self.server.app_state.config_store.save_portfolio_records(payload))
                return
            if parsed.path == "/api/portfolio/pending":
                self._send_json(self.server.app_state.config_store.save_pending_position(payload))
                return
            if parsed.path == "/api/portfolio/instrument-analysis":
                if not self._account_analysis_allowed():
                    self._send_json({"error": "标的模型分析仅在本机使用"}, status=HTTPStatus.FORBIDDEN)
                else:
                    self._send_json(self.server.app_state.instrument_analysis.request(portfolio_id, payload))
                return
            if parsed.path == "/api/portfolio/account":
                result = self.server.app_state.config_store.set_portfolio_account(payload)
                self.server.app_state.trigger_portfolio_refresh()
                self._send_json(result)
                return
            if parsed.path == "/api/portfolio/identity":
                result = self.server.app_state.config_store.correct_position_identity(payload)
                self.server.app_state.portfolio_changed(portfolio_id)
                self._send_json(result)
                return
            if parsed.path == "/api/portfolio/research":
                research = self.server.app_state.get_portfolio_research(portfolio_id)
                action = payload.get("action")
                if action == "refresh":
                    self._send_json({"started": research.refresh(payload.get("target"))})
                elif action == "refresh_performance":
                    self._send_json({"started": research.refresh_performance(payload.get("year"))})
                elif action == "prepare_analysis_export":
                    self._send_json(research.prepare_analysis_export(payload.get("year")))
                elif action == "import":
                    self._send_json({"id": research.import_data(payload.get("data"))})
                elif action == "freeze":
                    self._send_json(research.freeze(payload))
                elif action == "save_backtest":
                    from .backtest_archive import save
                    self._send_json(save(research, payload))
                else:
                    raise ValueError("研究操作无效")
                return
            if parsed.path == "/api/portfolio/adjust":
                item = self.server.app_state.adjust_position(payload)
                self._send_json({"item": item, "closed": item is None})
                return
            if parsed.path == "/api/portfolio/risk":
                item = self.server.app_state.set_position_risk(payload)
                self._send_json({"item": item})
                return
            if parsed.path == "/api/portfolio/plan":
                self._send_json({"item": self.server.app_state.config_store.set_position_plan(payload)})
                return
            if parsed.path == "/api/portfolio/refresh":
                self.server.app_state.trigger_portfolio_refresh()
                self._send_json({"accepted": True}, status=HTTPStatus.ACCEPTED)
                return
            if parsed.path == "/api/settings":
                self.server.app_state.update_settings(payload)
                self._send_json({"ok": True})
                return
            if parsed.path == "/api/inbox":
                self.server.app_state.add_manual_news(payload)
                self.server.app_state.trigger_scan(offline=True)
                self._send_json({"ok": True}, status=HTTPStatus.CREATED)
                return
            self._send_json({"error": "接口不存在"}, status=HTTPStatus.NOT_FOUND)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
        except OSError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_DELETE(self) -> None:
        if not self._trusted_request():
            return
        parsed = urlparse(self.path)
        parts = [unquote(value) for value in parsed.path.split("/") if value]
        try:
            portfolio_id = (parse_qs(parsed.query).get("portfolio_id") or ["default"])[0]
            if len(parts) == 3 and parts[:2] == ["api", "portfolios"]:
                if self._read_json().get("confirmed") is not True:
                    raise ValueError("删除组合需要明确确认")
                _wa("get_portfolio", get_portfolio)(self.server.app_state.config_store.read(), parts[2])
                research = self.server.app_state._portfolio_researches.get(parts[2])
                if research and research.busy:
                    raise ValueError("组合研究正在更新，不能删除")
                with self.server.app_state.research_ledger.session() as db:
                    has_legacy = db.execute(
                        "SELECT 1 FROM input_versions WHERE kind LIKE ? AND kind NOT LIKE ? LIMIT 1",
                        ("%:" + parts[2], "portfolio_company_status:%"),
                    ).fetchone()
                    has_cache = db.execute(
                        "SELECT 1 FROM rolling_cache WHERE kind LIKE ? AND kind NOT LIKE ? LIMIT 1",
                        ("%:" + parts[2], "portfolio_company_status:%"),
                    ).fetchone()
                    if has_legacy or has_cache:
                        raise ValueError("组合仍有配置计划或研究记录，请保留该组合")
                self.server.app_state.config_store.delete_portfolio(parts[2])
                research = self.server.app_state._portfolio_researches.pop(parts[2], None)
                if research:
                    research.shutdown()
                self.server.app_state.trigger_portfolio_refresh()
                self._send_json({"ok": True})
                return
            if len(parts) == 4 and parts[:3] == ["api", "portfolio", "dividends"]:
                if self._read_json().get("confirmed") is not True:
                    raise ValueError("删除股息记录需要明确确认")
                self.server.app_state.config_store.delete_dividend(parts[3], portfolio_id)
                self._send_json({"ok": True})
                return
            if parsed.path == "/api/portfolio/positions":
                if self._read_json().get("confirmed") is not True:
                    raise ValueError("清空全部持仓需要明确确认")
                removed = self.server.app_state.clear_positions(portfolio_id)
                self._send_json({"ok": True, "removed_count": removed})
                return
            if len(parts) == 5 and parts[:3] == ["api", "watchlist", "whitelist"]:
                removed = self.server.app_state.config_store.remove_stock_whitelist(parts[3], parts[4])
                self._send_json({"ok": True} if removed else {"error": "白名单记录不存在"},
                                status=HTTPStatus.OK if removed else HTTPStatus.NOT_FOUND)
                return
            if len(parts) == 4 and parts[:2] == ["api", "watchlist"]:
                removed = self.server.app_state.remove_watch_item(parts[2], parts[3])
                if not removed:
                    self._send_json({"error": "股票不存在"}, status=HTTPStatus.NOT_FOUND)
                else:
                    self._send_json({"ok": True})
                return
            if len(parts) == 5 and parts[:3] == ["api", "portfolio", "positions"]:
                removed = self.server.app_state.remove_position(parts[3], parts[4], portfolio_id)
                if not removed:
                    self._send_json({"error": "持仓不存在"}, status=HTTPStatus.NOT_FOUND)
                else:
                    self._send_json({"ok": True})
                return
            self._send_json({"error": "接口不存在"}, status=HTTPStatus.NOT_FOUND)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)

        except OSError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)

    def _send_xlsx(self, filename: str, content: bytes) -> None:
        from .portfolio_export import MIME_TYPE

        self._send_attachment(filename, content, MIME_TYPE, "STock-portfolio.xlsx")

    def _send_attachment(self, filename: str, content: bytes, mime_type: str, fallback: str) -> None:
        self.send_response(HTTPStatus.OK.value)
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Content-Disposition", f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def _read_json(self, *, max_length: int = 64_000) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > max_length:
            raise ValueError("请求内容过大")
        if length == 0:
            return {}
        if self.headers.get_content_type() != "application/json":
            raise ValueError("请求内容类型须为 application/json")
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("请求必须是 JSON 对象")
        return payload

    def _send_json(self, data: Any, *, status: HTTPStatus = HTTPStatus.OK, download_name: str | None = None) -> None:
        if self.command in {"POST", "PUT", "PATCH", "DELETE"} and status < 400:
            invalidate = getattr(self.server.app_state, "invalidate_read_snapshots", None)
            if invalidate:
                invalidate()
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        compressed = False
        for coding in self.headers.get("Accept-Encoding", "").split(","):
            parts = coding.strip().split(";")
            if parts[0].strip().lower() != "gzip":
                continue
            try:
                quality = next((float(part.split("=", 1)[1]) for part in parts[1:] if part.strip().startswith("q=")), 1)
            except (ValueError, IndexError):
                quality = 0
            if 0 < quality <= 1 and len(payload) >= 4096:
                packed = gzip.compress(payload, compresslevel=1)
                if len(packed) < len(payload):
                    payload, compressed = packed, True
            break
        self.send_response(status.value)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Vary", "Accept-Encoding")
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        if download_name:
            self.send_header("Content-Disposition",f'attachment; filename="{download_name}"')
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def _serve_static(self, request_path: str) -> None:
        routes = {
            "/": "index.html",
            "/index.html": "index.html",
            "/styles.css": "styles.css",
            "/app.js": "app.js",
            "/portfolio_chart.js": "portfolio_chart.js",
            "/korea_stocks.js": "korea_stocks.js",
            "/assets_view.js": "assets_view.js",
            "/settings_view.js": "settings_view.js",
            "/market_mood.js": "market_mood.js",
            "/sentimentrader.js": "sentimentrader.js",
            "/sentimentrader.css": "sentimentrader.css",
            "/watchlist.js": "watchlist.js",
            "/chart_tools.js": "chart_tools.js",
            "/chart_tools.css": "chart_tools.css",
            "/startup_memory.js": "startup_memory.js",
            "/social.js": "social.js",
            "/research.js": "research.js",
            "/earnings.js": "earnings.js",
            "/workbench.js": "workbench.js",
            "/workbench.css": "workbench.css",
            "/briefing.js": "briefing.js",
            "/briefing.css": "briefing.css",
            "/briefing_deck.js": "briefing_deck.js",
            "/briefing_deck.css": "briefing_deck.css",
            "/briefing_reader.js": "briefing_reader.js",
            "/briefing_reader.css": "briefing_reader.css",
            "/analysis_skills.js": "analysis_skills.js",
            "/analysis_skills.css": "analysis_skills.css",
            "/annotations.js": "annotations.js",
            "/annotations.css": "annotations.css",
            "/indices.js": "indices.js",
            "/market_overlay.js": "market_overlay.js",
            "/market_overlay.css": "market_overlay.css",
            "/indices.css": "indices.css",
            "/investment_core.js": "investment_core.js",
            "/investment.js": "investment.js",
            "/valuation_core.js": "valuation_core.js",
            "/valuation.js": "valuation.js",
            "/valuation.css": "valuation.css",
            "/short_term.js": "short_term.js",
            "/short_term.css": "short_term.css",
            "/portfolio_research.js": "portfolio_research.js",
            "/portfolio_daily.js": "portfolio_daily.js",
            "/movement_investigation.js": "movement_investigation.js",
            "/portfolio_research_core.js": "portfolio_research_core.js",
            "/portfolio_research.css": "portfolio_research.css",
            "/portfolio_workspace.js": "portfolio_workspace.js",
            "/portfolio_pending.js": "portfolio_pending.js",
            "/portfolio_records.js": "portfolio_records.js",
            "/portfolio_workspace.css": "portfolio_workspace.css",
            "/portfolio_trades.js": "portfolio_trades.js",
            "/portfolio_trades.css": "portfolio_trades.css",
            "/portfolio_dividends.js": "portfolio_dividends.js",
            "/portfolio_dividends.css": "portfolio_dividends.css",
            "/backtest_core.js": "backtest_core.js",
            "/backtest.js": "backtest.js",
            "/backtest_learning.js": "backtest_learning.js",
            "/options_core.js": "options_core.js",
            "/options_learning.js": "options_learning.js",
            "/options.js": "options.js",
            "/options.css": "options.css",
            "/assistant.js": "assistant.js",
            "/assistant.css": "assistant.css",
            "/backtest.css": "backtest.css",
            "/portfolio_books.js": "portfolio_books.js",
            "/portfolio_books.css": "portfolio_books.css",
            "/investment.css": "investment.css",
            "/logo.svg": "logo.svg",
            "/trash.svg": "trash.svg",
            "/icons.svg": "icons.svg",
            "/favicon.ico": "logo.svg",
        }
        filename = routes.get(request_path)
        if filename is None:
            self.send_error(HTTPStatus.NOT_FOUND.value)
            return
        path = _wa("UI_DIR", UI_DIR) / filename
        try:
            stat = path.stat()
            payload = path.read_bytes()
            if filename == "index.html":
                payload = self._index_html(payload)
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND.value)
            return
        etag = f'"{hashlib.sha1(payload).hexdigest()[:16]}"'
        last_modified = self.date_time_string(int(stat.st_mtime))
        if_none_match = self.headers.get("If-None-Match")
        if if_none_match:
            candidates = [token.strip() for token in if_none_match.split(",")]
            matched = "*" in candidates or any(
                token == etag or (token.startswith("W/") and token[2:].strip() == etag)
                for token in candidates
            )
        else:
            matched = filename != "index.html" and self.headers.get("If-Modified-Since") == last_modified
        if matched:
            self.send_response(HTTPStatus.NOT_MODIFIED.value)
            self.send_header("ETag", etag)
            self.send_header("Last-Modified", last_modified)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            return
        self.send_response(HTTPStatus.OK.value)
        self.send_header("Content-Type", STATIC_TYPES.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("ETag", etag)
        self.send_header("Last-Modified", last_modified)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(payload)

    def _index_html(self, payload):
        return payload

    def log_message(self, format: str, *args: object) -> None:
        return


