"""Invite-only full web application; separate from the desktop listener and data."""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import signal
import threading
from http.cookies import SimpleCookie, CookieError
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from .webapp import AppState, DashboardHandler, UI_DIR
from .hosted_accounts import HostedAccounts, LoginRateLimiter, login_name, login_rate_key
from .market_sessions import warm_market_calendars
from . import hosted_mini
from .config import member_credentials
from .config_store import ConfigStore
from . import hosted_views as views
from .portfolio_book import get_portfolio, portfolios
from .hosted_portfolio import SharedPortfolioState


RELEASE_NOTICE = {
    "id": "2026-11-22-daily-sentiment",
    "title": "STock 更新简讯",
    "date": "2026年11月22日",
    "items": [
        {"title": "新增日频情绪曲线", "text": "在「市场监测 → SentimenTrader」查看 Smart Money、Dumb Money 与标普 500 曲线及每日明细。公开数据每日采集，注明来源日期，无需配置 API。"},
        {"title": "早晚报记录情绪快照", "text": "新生成的早晚报与导出 PDF 包含顶部情绪评分、CNN 恐惧与贪婪指数，以及生成时间和数据时间。后续导出保留本期读数，正文使用楷体。"},
        {"title": "总览展示更紧凑", "text": "精简报价、持仓区域的标题与采集状态行，增加正文空间。CNN 仪表盘位于左侧栏底部，运行状态点移至右上角。"},
    ],
}


# Only routes that operate on a single portfolio may enter a shared book.
SHARED_GET = frozenset({
    "/api/dashboard", "/api/runtime", "/api/investment", "/api/investment/export", "/api/news/instrument", "/api/research/cards", "/api/research/etf",
    *("/api/portfolio/"+p for p in (
        "snapshot", "details", "records", "chart", "backtests", "research", "export.xlsx", "dividend-announcements", "whitelist",
        "instrument-analysis", "instrument-analysis.pdf", "instrument-analysis/portfolio.pdf")),
})
SHARED_REPORTS = frozenset({
    "/api/investment/preview", "/api/portfolio/analysis.xlsx", "/api/portfolio/analysis.pdf",
})
SHARED_POST = SHARED_REPORTS | {
    "/api/investment/save", "/api/investment/import", "/api/research/cards",
    "/api/portfolio/instrument-analysis", "/api/portfolio/instrument-analysis.pdf", "/api/portfolio/instrument-analysis/portfolio.pdf",
    *("/api/portfolio/"+p for p in ("account", "adjust", "dividends", "identity", "pending",
       "plan", "positions", "principal", "records", "refresh", "research", "risk", "trades")),
}


def validate_origin(value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment or parsed.port not in (None, 443)
            or not re.fullmatch(r"[a-z0-9.-]+", parsed.hostname)
            or parsed.hostname in {"localhost", "127.0.0.1"}):
        raise ValueError("Public origin must be an HTTPS hostname without a path or credentials")
    return "https://" + parsed.hostname


def initialize_workspace(root: Path, template: Path) -> Path:
    root = root.resolve()
    marker = root / ".stock-hosted-workspace"
    config = root / "config.json"
    if marker.is_file():
        if not config.is_file():
            raise ValueError("Hosted workspace is incomplete; restore its backup before starting")
        return config
    if root.exists() and any(root.iterdir()):
        raise ValueError("Use a new empty directory; never expose the desktop workspace")
    raw = json.loads(template.read_text(encoding="utf-8"))
    if (raw.get("portfolio") != {"positions": [], "principal_cny": 0} or raw.get("portfolios")
            or raw.get("analysis", {}).get("mode") != "rules"):
        raise ValueError("Hosted template must have empty holdings, zero principal and rules analysis")
    raw["storage"] = {"database": "data/monitor.db", "alerts": "data/alerts.jsonl"}
    raw["sources"]["inbox"] = "data/inbox.jsonl"
    raw["asset_system_notifications_enabled"] = False
    root.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    marker.write_text("1\n", encoding="ascii")
    return config


def create_access_key(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents a restart from invalidating everyone's access.
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as handle:
        handle.write(secrets.token_urlsafe(32) + "\n")


def read_access_key(path: Path) -> str:
    key = path.read_text(encoding="ascii").strip()
    if not 12 <= len(key) <= 256 or not key.isprintable():
        raise ValueError("Administrator password must contain 12 to 256 printable characters")
    return key


class HostedState(AppState):
    assistant_enabled = False
    portfolio_desktop_notifications = False

    def __init__(self, config_path, *, start_asset_monitor=True, shared_directory=None, report_books=None, public_sentiment_provider=None, shared_services=None):
        self.shared_directory = shared_directory
        self.report_books = report_books
        self.public_sentiment_provider = public_sentiment_provider
        super().__init__(config_path, start_asset_monitor=start_asset_monitor, shared_services=shared_services)

    def briefing_config(self):
        raw = super().briefing_config()
        if self.report_books:
            books, _ = self.report_books()
            raw["portfolios"] = [*raw.get("portfolios", []), *books]
        return raw

    def briefing_portfolio_snapshot(self):
        snapshot = super().briefing_portfolio_snapshot()
        if self.report_books:
            books, monitor = self.report_books()
            targets = {(p["market"], p["symbol"]) for book in books for p in book.get("positions", [])}
            if targets:
                shared = monitor.snapshot()
                snapshot["quotes"].extend(q for q in shared["quotes"] if (q.get("market"), q.get("symbol")) in targets)
                for field in ("fx_rates", "fx_details"):
                    snapshot[field] = {**shared.get(field, {}), **snapshot.get(field, {})}
        return snapshot

    def portfolio_directory(self, raw=None, current=None, *, book_ids=None):
        result = super().portfolio_directory(raw, current, book_ids=book_ids)
        if self.shared_directory is not None and book_ids is None:
            result["shared_portfolios"] = self.shared_directory()
        return result

    def set_asset_system_notifications(self, enabled: bool) -> bool:
        return super().set_asset_system_notifications(False)

    def test_asset_system_notification(self) -> tuple[bool, str | None]:
        return False, "系统弹窗仅适用于桌面客户端，网站异动记录在事件中心"

    def assets_snapshot(self, *, for_research: bool = False) -> dict:
        result = super().assets_snapshot(for_research=for_research)
        result["runtime"].update(system_notifications_available=False,
                                 system_notifications_enabled=False,
                                 system_notification_error="网站异动记录在事件中心；系统弹窗需桌面客户端")
        return result


class HostedServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, state: AppState, origin: str, key: str, *, template=None):
        self.public_origin = validate_origin(origin)
        self.public_host = urlsplit(self.public_origin).netloc
        self.owner_state = state
        self.accounts = HostedAccounts(state.config_path.parent / "accounts.sqlite3")
        self.template = template
        self._member_states = {}
        self._group_states = {}
        self._shared_states = {}
        self._state_lock = threading.RLock()
        self._admin_directory_lock = threading.Lock()
        self._admin_directory_cache = None
        self._admin_directory_revision = 0
        self._request = threading.local()
        self.credential_digest = hashlib.sha256(("admin:" + key).encode("ascii")).digest()
        # Failed-login limiter shared by the form, Basic Auth, activation
        # and mini-program entry points; see LoginRateLimiter.
        self.login_limiter = LoginRateLimiter()
        self._slots = threading.BoundedSemaphore(32)
        super().__init__(address, HostedHandler)
        from .shared_services import SharedMarketPool
        self.shared_pool = SharedMarketPool(state)
        from .daily_sentiment import DailySentiment
        self.daily_sentiment = DailySentiment(state.config_path.parent / "data" / "daily_sentiment.db",
                                              enabled=state._analysis_auto_enabled)
        from .market_mood import public_snapshot
        self.sentiment_snapshot = partial(public_snapshot, self.daily_sentiment, state.config_path.parent / "data" / "market_mood.db")
        state.briefing_monitor.sentiment_snapshot_provider = self.sentiment_snapshot
        state.shared_directory = self.admin_directory

    def service_actions(self):
        self.daily_sentiment.schedule()

    @property
    def app_state(self):
        return getattr(self._request, "state", self.owner_state)

    def shared_directory(self, user=None, *, group=None):
        if group is not None:
            user = getattr(self._request, "user", None)
        grants = self.accounts.grants(user) if user else self.accounts.group_books(group)
        if not grants:
            return []
        rows = self.owner_state.portfolio_directory(book_ids=grants)["portfolios"]
        metrics = ("position_count", "principal_base", "principal_status", "net_assets_base",
                   "base_valuation_complete", "valuation_current", "stale_valued_count",
                   "total_market_value_base", "total_pnl_base", "total_pnl_pct", "daily_pnl_base",
                   "daily_pnl_pct", "daily_pnl_count", "daily_pnl_total_count", "daily_pnl_closed_count",
                   "daily_pnl_complete", "daily_pnl_quote_time",
                   "daily_pnl_delayed_count", "daily_pnl_prior_session_count", "daily_pnl_fx_reference_count",
                   "daily_pnl_periods", "recorded_valued_count", "recorded_valuation_dates")
        return [{"id": row["id"], "name": row["name"], "role": grants[row["id"]],
                 "base_currency": row["base_currency"], "updated_at": row["updated_at"],
                 "summary": {key: row["summary"].get(key) for key in metrics},
                 "runtime": {key: row["runtime"].get(key) for key in ("status", "restored_from_cache")}}
                for row in rows]

    def group_report_books(self, group):
        grants = self.accounts.group_books(group)
        books = portfolios(self.owner_state.config_store.read())
        return [book for book in books if book["id"] in grants], self.owner_state.portfolio_monitor

    def active_workspaces(self):
        """One entry per business workspace; MH personal archives are not live books."""
        root = self.owner_state.config_path.parent
        group = self.accounts.shared_group()
        if group:
            path = root / 'groups' / str(group['id']) / 'config.json'
            if path.is_file():
                yield 'group:' + str(group['id']), group['name'], path
        for member in self.accounts.members():
            if not group or member['group_id'] != group['id']:
                path = root / 'members' / member['id'] / 'config.json'
                if path.is_file():
                    yield 'member:' + member['id'], member['display_name'], path

    def admin_workspace(self, selector):
        # A group must not disappear between directory validation and opening it.
        with self._state_lock:
            if not any(key == selector for key, _, _ in self.active_workspaces()):
                raise PermissionError('工作空间不存在或已归档')
            kind, identity = selector.split(':', 1)
            if kind == 'member':
                return self.member_state(identity, include_disabled=True)
            return self.group_state(int(identity))

    def invalidate_admin_directory(self) -> None:
        with self._admin_directory_lock:
            self._admin_directory_revision += 1
            self._admin_directory_cache = None

    def admin_directory(self):
        import time as _time
        import copy as _copy
        workspaces = list(self.active_workspaces())
        cache_key = (
            self._admin_directory_revision,
            tuple((selector, path.stat().st_mtime_ns if path.is_file() else 0) for selector, _, path in workspaces),
            self.owner_state.portfolio_monitor.snapshot().get("updated_at"),
        )
        now = _time.monotonic()
        with self._admin_directory_lock:
            cached = self._admin_directory_cache
            if cached and cached[0] > now and cached[1] == cache_key:
                return _copy.deepcopy(cached[2])
        rows = []
        for selector, name, _ in workspaces:
            state = self.admin_workspace(selector)
            # Call the base method to avoid recursively including that member's grants.
            directory = AppState.portfolio_directory(state)
            rows.extend(dict(book, owner_workspace=selector, owner_name=name, role='edit')
                        for book in directory['portfolios'])
        with self._admin_directory_lock:
            self._admin_directory_cache = (_time.monotonic() + 5.0, cache_key, _copy.deepcopy(rows))
        return rows

    def group_state(self, group):
        # Caller holds _state_lock.
        if group not in self._group_states:
            root = self.owner_state.config_path.parent
            config = initialize_workspace(root / 'groups' / str(group), self.template)
            shared_services = self.shared_pool.for_workspace(ConfigStore(config), f'group:{group}')
            self._group_states[group] = HostedState(config, start_asset_monitor=self.owner_state._analysis_auto_enabled,
                shared_directory=partial(self.shared_directory, group=group),
                report_books=partial(self.group_report_books, group), public_sentiment_provider=self.sentiment_snapshot,
                shared_services=shared_services)
        return self._group_states[group]

    def _retire_workspace(self, state, *, viewer=None):
        # Caller holds _state_lock. A workspace may own a book or view another one.
        for key, view in list(self._shared_states.items()):
            if key[0] == viewer or view.owner is state or view.member is state:
                self._shared_states.pop(key).shutdown()
        if state is not None:
            state.shutdown()

    def _retire_member(self, user):
        self._retire_workspace(self._member_states.pop(user, None), viewer=user)

    def remove_group(self, group):
        group = int(group)
        with self._state_lock:
            self.accounts.remove_group(str(group))
            self._retire_workspace(self._group_states.pop(group, None))
            self.invalidate_admin_directory()

    def set_member_group(self, name, group):
        name, group = login_name(name), int(group) if group else None
        with self._state_lock:
            member = next((m for m in self.accounts.members() if m["name"] == name), None)
            self.accounts.set_group(name, None if group is None else str(group))
            if member and member["group_id"] != group:
                # Entering the shared workspace archives the private state. Leaving
                # it revokes only this viewer's bindings; other members stay active.
                shared = self.accounts.shared_group()
                if shared and shared["id"] == group:
                    self._retire_member(member["id"])
                else:
                    self._retire_workspace(None, viewer=member["id"])
                self.invalidate_admin_directory()

    def _member_group(self, user, *, include_disabled=False):
        membership = self.accounts.workspace_membership(user)
        if not membership or not (membership["enabled"] or include_disabled):
            raise PermissionError("账号已停用")
        return membership["shared_group"]

    def member_state(self, user, *, include_disabled=False):
        with self._state_lock:
            group = self._member_group(user, include_disabled=include_disabled)
            if group is not None:
                root = self.owner_state.config_path.parent
                initialize_workspace(root / "members" / user, self.template)
                if user in self._member_states:
                    self._retire_member(user)
                return self.group_state(group)
            if user not in self._member_states:
                # Returning from a group retires only this viewer's group-backed views.
                self._retire_member(user)
                root = self.owner_state.config_path.parent / "members" / user
                config = initialize_workspace(root, self.template)
                shared_services = self.shared_pool.for_workspace(ConfigStore(config), f'member:{user}')
                self._member_states[user] = HostedState(config, start_asset_monitor=self.owner_state._analysis_auto_enabled,
                                                        shared_directory=partial(self.shared_directory, user), public_sentiment_provider=self.sentiment_snapshot,
                                                        shared_services=shared_services)
            return self._member_states[user]

    def restore_members(self):
        for member in self.accounts.members():
            if member["enabled"]:
                self.member_state(member["id"])

    def shared_state(self, user, member_state, book, *, owner=None):
        owner = owner or self.owner_state
        with self._state_lock:
            # A request may have resolved its viewer or owner before an admin change.
            if (owner is not self.owner_state and owner not in self._member_states.values()
                    and owner not in self._group_states.values()):
                raise PermissionError("工作空间已变更，请重新载入工作台")
            current = self.owner_state
            if user != "stock":
                group = self._member_group(user)
                current = self._group_states.get(group) if group is not None else self._member_states.get(user)
            if current is not member_state:
                raise PermissionError("工作空间已变更，请重新载入工作台")
            key = (user, book, member_state.config_path, owner.config_path)
            existing = self._shared_states.get(key)
            if existing and (existing.member is not member_state or existing.owner is not owner):
                self._shared_states.pop(key).shutdown()
            if key not in self._shared_states:
                self._shared_states[key] = SharedPortfolioState(member_state, owner, book,
                    native_ledger=owner is not self.owner_state)
            return self._shared_states[key]

    def set_member_enabled(self, user, enabled):
        with self._state_lock:
            self.accounts.enable(user, enabled)
            self.invalidate_admin_directory()
            if enabled:
                self.member_state(user)
            else:
                self._retire_member(user)

    def server_close(self):
        super().server_close()
        for state in self._shared_states.values():
            state.shutdown()
        for state in (*self._member_states.values(), *self._group_states.values()):
            state.shutdown()

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class HostedHandler(DashboardHandler):
    server: HostedServer
    server_version = "STock"
    sys_version = ""

    def setup(self):
        self.request.settimeout(20)
        super().setup()

    def handle_one_request(self):
        self._retry_after = 0.0
        token = member_credentials.set(None)
        try:
            return super().handle_one_request()
        finally:
            member_credentials.reset(token)

    def end_headers(self):
        if getattr(self, "_retry_after", 0):
            self.send_header("Retry-After", str(math.ceil(self._retry_after)))
        if getattr(self, "_shared_revoked", False):
            self.send_header("X-STock-Shared-Revoked", "1")
        self.send_header("X-Frame-Options", "DENY")
        # Native form POSTs need their Origin for the same-origin check.
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        super().end_headers()

    def _origin_ok(self) -> bool:
        native = hosted_mini.native_origin(self)
        if native is not None:
            if not native:
                self._send_json({"error": "小程序请求来源无效"}, status=HTTPStatus.FORBIDDEN)
            return native
        # Do not trust forwarded host/origin headers. Only the configured HTTPS site is allowed.
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        if (hosts != [self.server.public_host] or len(origins) > 1
                or (origins and origins != [self.server.public_origin])
                or (self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")
                    and not (self.command == "GET" and urlsplit(self.path).path in {"/","/account/login","/account/activate"}))
                or (self.command != "GET" and origins != [self.server.public_origin])):
            self._send_json({"error": "请求来源与网站地址不一致"}, status=HTTPStatus.FORBIDDEN)
            return False
        return True

    def _cookie(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        item = cookie.get("__Host-stock_session")
        return item.value if item and not item.value.startswith("mini_") else ""

    def _index_html(self, payload):
        user = self.server._request.user
        group = self.server.accounts.shared_workspace_group(user)
        context = f' data-hosted-user="{views.e(user)}" data-workspace-group="{group or "personal"}"'
        if getattr(self, "_shared_book", None):
            context += f' data-shared-book="{views.e(self._shared_book)}" data-book-permission="{views.e(self._shared_role)}"'
            context += f' data-book-workspace="{views.e(getattr(self, "_book_workspace", ""))}"'
        return payload.replace(b'<html lang="zh-CN">',f'<html lang="zh-CN"{context}>'.encode(),1).replace(
            b"<head>", b'<head><script src="/account/session.js"></script><link rel="stylesheet" href="/account/desktop.css">',1).replace(
            b'</nav>', ('</nav>' + views.desktop_download(sidebar=True)).encode(), 1).replace(
            b'<div class="topbar-actions">','<div class="topbar-actions"><a class="secondary-button" href="/account">我的账号</a>'.encode(),1).replace(
            b'<div class="overview-workspace">', (
                '<label class="hosted-overview-picker" hidden>总览分区<select id="hosted-overview-section">'
                '<option value="market">市场速览</option><option value="briefing">早报 / 晚报</option>'
                '<option value="analysis">市场分析</option></select></label><div class="overview-workspace">'
            ).encode(),1)

    def _user(self):
        token = hosted_mini.bearer(self)
        if token:
            return self.server.accounts.identify(token)
        authorizations = self.headers.get_all("Authorization", [])
        if len(authorizations) == 1 and authorizations[0].startswith("Basic "):
            try:
                credentials = base64.b64decode(authorizations[0][6:], validate=True)
            except (ValueError, binascii.Error):
                credentials = b""
            username = credentials.split(b":", 1)[0].decode("utf-8", "replace")
            rate_key = login_rate_key(username, self.client_address[0])
            retry = self.server.login_limiter.retry_after(rate_key)
            if retry:
                # Refuse before hashing; a valid session cookie below still
                # works, so an attacker cannot lock the admin out entirely.
                self._retry_after = retry
            elif hmac.compare_digest(hashlib.sha256(credentials).digest(), self.server.credential_digest):
                self.server.login_limiter.record_success(rate_key)
                return "stock"
            else:
                self.server.login_limiter.record_failure(rate_key)
        return self.server.accounts.identify(self._cookie())

    def _trusted_request(self):
        self._shared_book = None
        self._book_workspace = ''
        self._shared_revoked = False
        if not self._origin_ok():
            return False
        user = self._user()
        if user:
            if self.headers.get("X-STock-Workspace", user) != user:
                self._send_json({"error":"已切换账号，请重新载入工作台"},status=HTTPStatus.UNAUTHORIZED)
                return False
            try:
                state = self.server.owner_state if user == "stock" else self.server.member_state(user)
                group = state.config_path.parent.name if isinstance(state, HostedState) and state.report_books else None
                if self.headers.get("X-STock-Group", group or "personal") != (group or "personal"):
                    self._send_json({"error": "工作组已变更，请重新载入工作台", "workspace_changed": True}, status=HTTPStatus.CONFLICT)
                    return False
                if group:
                    personal = self.server.owner_state.config_path.parent / "members" / user / "config.json"
                    member_credentials.set((state.config_path, personal))
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query, keep_blank_values=True)
                headers = self.headers.get_all("X-STock-Shared-Book", [])
                scoped = query.get("shared_book", [])
                workspace_headers = self.headers.get_all('X-STock-Book-Workspace', [])
                workspace_query = query.get('book_workspace', [])
                if (len(workspace_headers) > 1 or len(workspace_query) > 1
                        or (workspace_headers and workspace_query and workspace_headers != workspace_query)):
                    raise ValueError('工作空间编号不一致')
                workspace_values = workspace_headers or workspace_query
                if workspace_values and not (headers or scoped):
                    raise ValueError('工作空间请求必须指定组合')
                if headers or scoped:
                    if len(headers)>1 or len(scoped)>1 or (headers and scoped and headers != scoped):
                        raise ValueError("共享组合编号不一致")
                    book = (headers or scoped)[0]
                    owner = self.server.owner_state
                    if workspace_values:
                        if user != 'stock':
                            raise PermissionError('仅管理员可以跨工作空间管理持仓')
                        owner = self.server.admin_workspace(workspace_values[0])
                        self._book_workspace = workspace_values[0]
                    role = 'edit' if user == 'stock' else self.server.accounts.grants(user).get(book)
                    if not role:
                        self._shared_revoked = True
                        raise PermissionError("没有此共享组合的权限")
                    get_portfolio(owner.config_store.read(), book)
                    if query.get("portfolio_id", [book]) != [book]:
                        raise ValueError("所选组合与请求不一致")
                    route = parsed.path
                    if self.command == "GET":
                        allowed = route in SHARED_GET or (route == "/api/research/inputs" and query.get("kind") == ["etf_holdings"])
                    elif self.command == "POST":
                        allowed = route in SHARED_POST and (role == "edit" or route in SHARED_REPORTS or route == "/api/portfolio/research")
                    else:
                        allowed = self.command == "DELETE" and role == "edit" and re.fullmatch(
                            r"/api/portfolio/(?:positions(?:/[^/]+/[^/]+)?|dividends/[^/]+)", route)
                    if not allowed:
                        raise PermissionError("此操作超出共享组合权限")
                    query["portfolio_id"] = [book]
                    self.path = parsed._replace(query=urlencode(query,doseq=True)).geturl()
                    self._shared_book, self._shared_role = book, role
                    state = self.server.shared_state(user,state,book,owner=owner)
                self.server._request.state = state
            except (PermissionError, ValueError) as exc:
                self._send_json({"error":str(exc)},status=HTTPStatus.FORBIDDEN if isinstance(exc,PermissionError) else HTTPStatus.BAD_REQUEST)
                return False
            self.server._request.user = user
            return True
        if getattr(self, "_retry_after", 0):
            self._send_json({"error":"登录尝试过于频繁，请稍后再试"}, status=HTTPStatus.TOO_MANY_REQUESTS)
        elif self.command == "GET" and urlsplit(self.path).path in {"/", "/index.html"}:
            self._html(views.signin(), 401)
        else:
            self._send_json({"error":"请登录 STock"}, status=HTTPStatus.UNAUTHORIZED)
        return False

    def _account_analysis_allowed(self):
        return bool(self.server._request.user)

    def _read_json(self, *, max_length=64_000):
        payload = super()._read_json(max_length=max_length)
        if self._shared_book:
            if payload.get("portfolio_id", self._shared_book) != self._shared_book:
                raise ValueError("提交的组合与当前共享组合不一致")
            if (self._shared_role == "view" and urlsplit(self.path).path == "/api/portfolio/research"
                    and payload.get("action") != "prepare_analysis_export"):
                raise ValueError("只读成员不能修改组合研究")
            payload["portfolio_id"] = self._shared_book
        return payload

    def _html(self, html, status=200, mime="text/html; charset=utf-8"):
        data = html.encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control","no-store")
        csp = "default-src 'none'; style-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        if urlsplit(self.path).path == "/account/activate":
            csp += "; script-src 'self'"
        self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, target, cookie=None):
        self.send_response(303)
        if cookie is not None:
            self.send_header("Set-Cookie", f"__Host-stock_session={cookie}; Max-Age={604800 if cookie else 0}; Path=/; Secure; HttpOnly; SameSite=Lax")
            self.send_header("Clear-Site-Data", '"cache", "storage"')
        self.send_header("Location", target)
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length","0")
        self.end_headers()

    def _form(self):
        length = int(self.headers.get("Content-Length", 0))
        if not 0 <= length <= 4096 or self.headers.get_content_type() != "application/x-www-form-urlencoded":
            raise ValueError("无效表单")
        values = parse_qs(self.rfile.read(length).decode(), max_num_fields=12)
        if any(len(v)!=1 for v in values.values()):
            raise ValueError("表单字段重复")
        return {k:v[0] for k,v in values.items()}

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == hosted_mini.SESSION_PATH:
            self._mini_session()
        elif path == "/api/desktop/release":
            if self._origin_ok():
                from .desktop_release import desktop_release_metadata
                self._send_json(desktop_release_metadata(self.server.public_origin))
        elif path == "/api/release-notice":
            self._release_notice()
        elif path == "/api/options/workspace":
            self._options_workspace()
        elif path == "/api/portfolio/whitelist":
            self._portfolio_whitelist()
        elif path.split("/")[1] == "account":
            self._account()
        else:
            super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == hosted_mini.SESSION_PATH:
            self._mini_session()
        elif path == "/api/release-notice":
            self._release_notice()
        elif path == "/api/options/workspace":
            self._options_workspace()
        elif path.split("/")[1] == "account":
            self._account()
            self.server.invalidate_admin_directory()
        else:
            try:
                super().do_POST()
            finally:
                self.server.invalidate_admin_directory()

    def do_DELETE(self):
        try:
            super().do_DELETE()
        finally:
            self.server.invalidate_admin_directory()

    def _mini_session(self):
        self._shared_book = None
        hosted_mini.session(self)

    def _portfolio_whitelist(self):
        if not self._trusted_request():
            return
        accounts, user = self.server.accounts, self.server._request.user
        book = parse_qs(urlsplit(self.path).query).get("portfolio_id", ["default"])[0]
        if user == "stock":
            shared = accounts.shared_group()
            group = shared["id"] if shared else None
        else:
            group = accounts.shared_workspace_group(user)
        role = accounts.group_books(group).get(book) if group is not None else None
        if (not role or self._book_workspace or book == "default"
                or (user != "stock" and self._shared_book != book)):
            self._send_json({"region": None, "items": []})
            return
        store = ConfigStore(self.server.owner_state.config_path.parent / "groups" / str(group) / "config.json")
        if not store.path.is_file():
            self._send_json({"region": None, "items": []})
            return
        data = store.read()
        entry = data.get("portfolio_whitelists", {}).get(book)
        if not entry:
            self._send_json({"region": None, "items": []})
            return
        keys = set(entry["symbols"])
        from .models import utc_now
        from .stock_profile import watch_quote
        snapshot = self.server.owner_state.portfolio_monitor.snapshot(book)
        now = utc_now()
        rows = [{**row, "quote": watch_quote(snapshot, row, now=now)} for row in data.get("stock_whitelist", [])
                if f"{row['market']}:{row['symbol']}" in keys]
        self._send_json({"region": entry["region"], "items": rows,
                         "can_trade": user == "stock" or self._shared_role == "edit"})

    def _release_notice(self):
        if not self._trusted_request():
            return
        accounts, user = self.server.accounts, self.server._request.user
        if self.command == "GET":
            self._send_json({"notice": None if accounts.release_read(user, RELEASE_NOTICE["id"]) else RELEASE_NOTICE})
            return
        try:
            if self._read_json(max_length=512) != {"id": RELEASE_NOTICE["id"]}:
                raise ValueError("更新简讯版本无效，请刷新页面")
            accounts.mark_release_read(user, RELEASE_NOTICE["id"])
            self._send_json({"ok": True})
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)

    def _options_workspace(self):
        if not self._trusted_request():
            return
        state = self.server.app_state
        if not isinstance(state, HostedState):
            self._send_json({"error": "请登录云端工作台"}, status=HTTPStatus.FORBIDDEN)
            return
        ledger = state.research_ledger
        if self.command == "GET":
            saved = ledger.inputs("options_practice", limit=1)["items"]
            lessons = ledger.inputs("options_lesson", limit=20)["items"]
            self._send_json({"completed": [r["identity"] for r in lessons],
                             "revision": saved[0]["version"] if saved else 0,
                             "exercise": saved[0]["payload"] if saved else None})
            return
        try:
            data = self._read_json(max_length=500_000)
            if "lesson" in data:
                lesson = data["lesson"]
                if lesson not in ("contract", "pricing", "cash", "roll", "risk", "soxl"):
                    raise ValueError("无法识别的课程")
                ledger.observe("options_lesson", lesson, {"completed": True})
                self._send_json({"ok": True})
                return
            record, revision = data.get("exercise"), data.get("revision")
            if (type(revision) is not int or revision < 0 or not isinstance(record, dict)
                    or set(record) != {"version", "capital", "case", "actions"} or record["version"] != 1
                    or type(record["capital"]) not in (int, float) or not 0 < record["capital"] <= 1e10
                    or record["case"] not in ("standard", "soxl") or not isinstance(record["actions"], list)
                    or len(record["actions"]) > 500 or any(not isinstance(a, dict) or a.get("type") not in
                        ("open","advance","close","settle","roll","sell-shares") for a in record["actions"])):
                raise ValueError("练习记录格式无效")
            row = ledger.observe("options_practice", "workspace", record, expected_version=revision)
            self._send_json({"revision": row["version"]})
        except (TypeError, ValueError) as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)

    def _account(self):
        if not self._origin_ok():
            return
        parsed = urlsplit(self.path)
        route = parsed.path
        post = self.command == "POST"
        accounts = self.server.accounts
        if not post and route == "/account/style.css":
            self._html((UI_DIR/"hosted_accounts.css").read_text(encoding="utf-8"),mime="text/css; charset=utf-8")
            return
        if not post and route == "/account/desktop.css":
            self._html((UI_DIR/"hosted_desktop.css").read_text(encoding="utf-8"),mime="text/css; charset=utf-8")
            return
        if not post and route == "/account/session.js":
            self._html((UI_DIR/"hosted_session.js").read_text(encoding="utf-8"),mime="text/javascript; charset=utf-8")
            return
        if not post and route == "/account/activate.js":
            self._html((UI_DIR/"hosted_activate.js").read_text(encoding="utf-8"),mime="text/javascript; charset=utf-8")
            return
        if not post and route in {"/account/login","/account/activate"}:
            code = parse_qs(parsed.query).get("code", [""])[0][:80]
            self._html(views.signin(route.endswith("activate") and bool(code), code=code))
            return
        fields = {}
        try:
            fields = self._form() if post else {}
            if post and route in {"/account/login","/account/activate"}:
                password = fields.get("password","")
                if not 1 <= len(password) <= 256:
                    raise ValueError("请检查账号和密码")
                if route.endswith("activate") and not 12 <= len(password) <= 256:
                    # Same check as accounts.activate, before the limiter, so
                    # choosing a short new password is not a failed guess.
                    raise ValueError("请设置 12 至 256 个字符的密码")
                rate_key = login_rate_key(
                    fields.get("code","") if route.endswith("activate") else fields.get("name",""),
                    self.client_address[0])
                retry = self.server.login_limiter.retry_after(rate_key)
                if retry:
                    self._retry_after = retry
                    self._html(views.signin(route.endswith("activate"), "登录尝试过于频繁，请稍后再试",
                                            code=fields.get("code",""), ticket=fields.get("ticket","")), 429)
                    return
                try:
                    if route.endswith("activate"):
                        user = accounts.activate(fields.get("code","").strip(),password,ticket=fields.get("ticket",""))
                    elif fields.get("name","").strip().casefold() == "admin":
                        verifier = hashlib.sha256(("admin:"+password).encode()).digest()
                        user = "stock" if hmac.compare_digest(verifier,self.server.credential_digest) else None
                    else:
                        user = accounts.authenticate(fields.get("name",""),password)
                except ValueError:
                    self.server.login_limiter.record_failure(rate_key)
                    raise
                if not user:
                    self.server.login_limiter.record_failure(rate_key)
                    raise ValueError("账号或密码错误，或账号已停用")
                self.server.login_limiter.record_success(rate_key)
                accounts.logout(self._cookie())
                self._redirect("/",accounts.session(user))
                return
            user = self._user()
            if not user:
                if getattr(self, "_retry_after", 0):
                    self._html(views.signin(False, "登录尝试过于频繁，请稍后再试"), 429)
                else:
                    self._html(views.signin(),401)
                return
            if post and route == "/account/logout":
                accounts.logout(self._cookie())
                self._redirect("/account/login","")
                return
            if post and route == "/account/password" and user != "stock":
                accounts.change_password(user, fields.get("current",""), fields.get("new",""))
                self._redirect("/account", accounts.session(user))
                return
            owner = self.server.owner_state
            books = portfolios(owner.config_store.read())
            if not post and route == "/account":
                self._html(views.account_page(accounts,books,user))
                return
            if (not post and route == "/account/shared") or (post and route in {"/account/position","/account/trade"}):
                query = parse_qs(parsed.query, keep_blank_values=True)
                if any(len(values) != 1 for values in query.values()):
                    raise ValueError('组合参数重复')
                book = fields.get("book") if post else query.get("book",[""])[0]
                workspace = fields.get('workspace', '') if post else query.get('workspace', [''])[0]
                if workspace:
                    if user != 'stock':
                        self._html(views.page('仅管理员可操作', '<a href="/account">返回我的账号</a>'), 403)
                        return
                    owner = self.server.admin_workspace(workspace)
                role = 'edit' if user == 'stock' else accounts.grants(user).get(book)
                if not role or (post and role != "edit"):
                    self._html(views.page("没有组合权限",'<a href="/account">返回我的账号</a>'),403)
                    return
                get_portfolio(owner.config_store.read(),book)
                if post:
                    if route.endswith("trade"):
                        market,symbol = fields.get("target","").split(":",1)
                        owner.adjust_position({k:fields[k] for k in ("quantity","execution_price","action","request_id")} |
                                              {"market":market,"symbol":symbol,"portfolio_id":book})
                    else:
                        owner.add_position({k:fields[k] for k in ("name","symbol","market","quantity","average_cost")} | {"portfolio_id":book})
                    self._redirect("/account/shared?"+urlencode({"book":book, "workspace":workspace}))
                else:
                    self.server._request.user = user
                    self._shared_book, self._shared_role = book, role
                    self._book_workspace = workspace
                    self._serve_static("/")
                return
            if user != "stock":
                self._html(views.page("仅管理员可操作",'<a href="/account">返回我的账号</a>'),403)
                return
            if not post and route == "/account/holdings":
                workspaces = [("admin / MH 授权组合", books, '')]
                for selector, name, path in self.server.active_workspaces():
                    workspaces.append((name, portfolios(ConfigStore(path).read()), selector))
                self._html(views.all_holdings(workspaces))
                return
            if post and route == "/account/invite":
                name = fields.get("name","").strip()
                ticket = accounts.invite(name, fields.get("group"))
                self._html(views.account_page(accounts,books,user,initial_password=ticket,invited_name=name))
                return
            if post and route == "/account/revoke":
                accounts.revoke_invite(fields.get("name",""))
            elif post and route == "/account/group/create":
                accounts.create_group(fields["name"])
            elif post and route == "/account/group/remove":
                self.server.remove_group(fields["group"])
            elif post and route == "/account/group/member":
                self.server.set_member_group(fields["name"], fields.get("group"))
            elif post and route in {"/account/group/share","/account/group/unshare"}:
                get_portfolio(owner.config_store.read(), fields["book"])
                accounts.share_book(fields["group"], fields["book"], route.endswith("/share"), fields.get("role","view"))
            elif post and route == "/account/enable":
                self.server.set_member_enabled(fields["member"],fields["enabled"]=="1")
            elif post and route == "/account/grant":
                get_portfolio(owner.config_store.read(),fields["book"])
                accounts.grant(fields["member"],fields["book"],fields["role"])
            else:
                self.send_error(404)
                return
            self._redirect("/account")
        except (ValueError, KeyError, PermissionError) as exc:
            if route in {"/account/login","/account/activate"}:
                self._html(views.signin(route.endswith("activate"),str(exc),code=fields.get("code",""),
                                        ticket=fields.get("ticket","")),400)
            else:
                self._html(views.page("操作未完成",'<a href="/account">返回账号管理</a>',message=str(exc)),
                           403 if isinstance(exc, PermissionError) else 400)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("/var/lib/stock"))
    parser.add_argument("--template", type=Path, default=Path("/app/config.example.json"))
    parser.add_argument("--origin", default=os.environ.get("STOCK_PUBLIC_ORIGIN", ""))
    parser.add_argument("--key-file", type=Path, default=Path("/run/secrets/admin_key"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--create-key", action="store_true")
    args = parser.parse_args(argv)
    if args.create_key:
        create_access_key(args.key_file)
        print("Access key created. Keep it private; the login username is admin.")
        return 0
    origin = validate_origin(args.origin)
    key = read_access_key(args.key_file)
    config = initialize_workspace(args.workspace, args.template)
    threading.Thread(target=warm_market_calendars, name="calendar-warmup", daemon=True).start()
    state = HostedState(config)
    try:
        server = HostedServer((args.host, args.port), state, origin, key, template=args.template)
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: threading.Thread(target=server.shutdown, daemon=True).start())
        print(f"STock full application ready behind HTTPS proxy: {origin}", flush=True)
        try:
            server.restore_members()
            server.serve_forever(poll_interval=0.5)
        finally:
            server.server_close()
    finally:
        state.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
