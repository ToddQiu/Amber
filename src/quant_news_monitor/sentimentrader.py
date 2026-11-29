"""Account-scoped official daily Data API. Never mixed into the live mood score."""
from __future__ import annotations

import base64
import copy
import json
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .ai_credentials import _write_private
from .config import credential_config_path


BASE_URL = "https://api.sentimentrader.com/ws"
MAX_SELECTION = 100
RECOMMENDED = [
    {"name": "Smart Money Confidence", "use": "中期机构情绪参考"},
    {"name": "Dumb Money Confidence", "use": "中期大众情绪参考"},
    {"name": "Smart Money / Dumb Money Confidence Spread", "use": "两类情绪背离"},
    {"name": "50 日均线上方股票占比", "use": "中期市场广度"},
    {"name": "200 日均线上方股票占比", "use": "长期市场广度"},
    {"name": "SPY Optix", "use": "美股大盘情绪"},
    {"name": "个股 / ETF Optix", "use": "已覆盖标的情绪"},
    {"name": "Trend Score", "use": "标的趋势确认"},
    {"name": "Relative Trend Score", "use": "相对趋势确认"},
    {"name": "Gold Optix", "use": "黄金情绪"},
]


class DataError(ValueError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward the vendor's Basic credentials to a redirected endpoint.
        return None


def _fetch(endpoint, credentials):
    token = base64.b64encode((credentials["email"] + ":" + credentials["password"]).encode()).decode()
    req = Request(BASE_URL + endpoint, headers={"Authorization": "Basic " + token, "Accept": "application/json"})
    try:
        with build_opener(_NoRedirect).open(req, timeout=12) as response:
            raw = response.read(8_000_001)
        if len(raw) > 8_000_000:
            raise DataError("服务商返回的数据过大")
        value = json.loads(raw)
        if isinstance(value, str):
            value = json.loads(value)
        if not isinstance(value, (list, dict)) or (isinstance(value, dict) and any(
                k.lower() in {"error", "errors", "message", "exception"} for k in value)):
            raise DataError("服务商未返回有效数据，请检查订阅权限")
        return value
    except HTTPError as exc:
        status = exc.code
        exc.close()
        if status in {401, 403}:
            raise DataError("账号验证或 Data API 权限不足") from None
        if status == 429:
            raise DataError("服务商限流，请稍后重试") from None
        raise DataError(f"服务商请求失败（HTTP {status}）") from None
    except (URLError, OSError, UnicodeError, json.JSONDecodeError):
        raise DataError("服务商暂时无法连接或数据格式无效") from None


def _catalog(payload):
    if not isinstance(payload, list):
        raise DataError("指标目录格式无效")
    result = {}
    for item in payload:
        if not isinstance(item, dict):
            raise DataError("指标目录格式无效")
        identifier, name = item.get("url"), item.get("chart_name")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,180}", identifier):
            continue
        if not isinstance(name, str) or not name.strip():
            continue
        result[identifier] = {"id": identifier, "name": name.strip()[:300]}
    if payload and not result:
        raise DataError("未识别到可用的指标编号")
    return list(result.values())


def _history(payload, now):
    if not isinstance(payload, dict):
        raise DataError("指标历史格式无效")
    result = {}
    for stamp, item in payload.items():
        try:
            parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            observation = parsed.date()
        except (TypeError, ValueError):
            raise DataError("指标日期无效") from None
        if observation > now.date():
            raise DataError("指标日期晚于采集日期")
        value = item.get("close") if isinstance(item, dict) else None
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise DataError("指标数值无效")
        # Date-only values are observation dates, never real-time publication timestamps.
        result[observation.isoformat()] = {"date": observation.isoformat(), "source_time": stamp, "value": value}
    return sorted(result.values(), key=lambda row: row["date"])


def _row(meta, history, captured_at):
    last = history[-1] if history else None
    values = [row["value"] for row in history]
    value = last["value"] if last else None
    rank = (sum(x < value for x in values) + .5 * sum(x == value for x in values)) / len(values) * 100 if len(values) >= 20 else None
    return {**meta, "value": value, "date": last["date"] if last else None,
            "source_time": last["source_time"] if last else None,
            "change": value - history[-2]["value"] if len(history) >= 2 else None,
            "percentile": round(rank, 1) if rank is not None else None, "samples": len(values),
            "captured_at": captured_at, "status": "ready" if last else "unavailable",
            "history": history, "error": None}


class Credentials:
    """Use the same OS/account encryption as AI keys, in a separate secret file."""
    def __init__(self, config_path):
        account = Path(config_path).resolve().parent
        self.hosted = (account / ".stock-hosted-workspace").is_file()
        self.path = account / ".credentials" / ("sentimentrader.fernet" if self.hosted else "sentimentrader.dpapi")
        member = account.parent.name == "members" and (account.parent.parent / ".stock-hosted-workspace").is_file()
        root = account.parent.parent if member else account
        self.seal = root / ".model-keyring" / (account.name if member else "owner")

    def _cipher(self, create=False):
        from cryptography.fernet import Fernet
        if create and not self.seal.exists():
            _write_private(self.seal, Fernet.generate_key(), replace=False)
        return Fernet(self.seal.read_bytes())

    def load(self):
        if not self.path.exists():
            return {"email": "", "password": "", "enabled": False, "selected": [], "catalog": []}
        try:
            raw = self.path.read_bytes()
            if self.hosted:
                raw = self._cipher().decrypt(raw)
            else:
                from .trump_monitor import _unprotect_windows
                raw = _unprotect_windows(raw)
            return json.loads(raw)
        except Exception:
            raise DataError("数据账号无法读取，请清除后重新配置") from None

    def save(self, value):
        raw = json.dumps(value, ensure_ascii=False).encode()
        if self.hosted:
            raw = self._cipher(create=True).encrypt(raw)
        else:
            from .trump_monitor import _protect_windows
            raw = _protect_windows(raw)
        _write_private(self.path, raw)


class Client:
    def __init__(self, config_path):
        self.credentials = Credentials(config_path)
        self.lock = threading.RLock()
        self.pending = False
        self.generation = 0
        self.last_attempt = 0.0
        self.rows = []
        self.error = None

    def settings(self):
        with self.lock:
            saved = self.credentials.load()
            return {k: saved[k] for k in ("email", "enabled", "selected", "catalog")} | {
                "configured": bool(saved["email"] and saved["password"]), "recommended": RECOMMENDED,
                "max_selection": MAX_SELECTION}

    def update(self, payload):
        if not isinstance(payload, dict) or not payload or set(payload) - {"email", "password", "enabled", "selected", "clear"}:
            raise ValueError("数据账号设置字段无效")
        with self.lock:
            if "clear" in payload:
                if payload != {"clear": True}:
                    raise ValueError("清除账号请求无效")
                self.credentials.path.unlink(missing_ok=True)
            else:
                saved = self.credentials.load()
                email = payload.get("email", saved["email"])
                password = payload.get("password", saved["password"])
                if (not isinstance(email, str) or not re.fullmatch(r"[^\s:@]+@[^\s:@]+\.[^\s:@]+", email)
                        or len(email) > 254 or not isinstance(password, str) or not 1 <= len(password) <= 4096
                        or any(ord(c) < 32 for c in password)):
                    raise ValueError("请填写有效的 Data API 邮箱和密码")
                changed = (email, password) != (saved["email"], saved["password"])
                if changed:
                    if email != saved["email"] and "password" not in payload:
                        raise ValueError("更换邮箱时请重新填写密码")
                    saved.update(catalog=[], selected=[])
                enabled = payload.get("enabled", saved["enabled"])
                if not isinstance(enabled, bool):
                    raise ValueError("启用状态无效")
                selected = payload.get("selected", saved["selected"])
                allowed = {row["id"] for row in saved["catalog"]}
                if (not isinstance(selected, list) or len(selected) > MAX_SELECTION or any(
                        not isinstance(x, str) or x not in allowed for x in selected)):
                    raise ValueError("请从已验证的订阅目录中选择指标")
                saved.update(email=email, password=password, enabled=enabled, selected=list(dict.fromkeys(selected)))
                self.credentials.save(saved)
            self.generation += 1
            self.rows, self.error, self.last_attempt = [], None, 0
            return self.settings()

    def catalog(self):
        with self.lock:
            saved, generation = self.credentials.load(), self.generation
        if not saved["password"]:
            raise ValueError("请先保存 Data API 账号")
        catalog = _catalog(_fetch("/getAllUserSelectedSymbols", saved))
        with self.lock:
            if self.generation != generation:
                raise ValueError("配置已变更，请重新读取目录")
            allowed = {row["id"] for row in catalog}
            saved.update(catalog=catalog, selected=[x for x in saved["selected"] if x in allowed])
            self.credentials.save(saved)
            self.generation += 1
            self.rows, self.error, self.last_attempt = [], None, 0
            return self.settings()

    def snapshot(self, *, refresh=False):
        with self.lock:
            settings = self.settings()
            eligible = settings["configured"] and settings["enabled"] and settings["selected"]
            interval = 30 if refresh else 300
            if eligible and not self.pending and (not self.last_attempt or time.monotonic() - self.last_attempt >= interval):
                self.pending = True
                self.last_attempt = time.monotonic()
                threading.Thread(target=self._refresh, daemon=True, name="sentimentrader-daily").start()
            state = "unconfigured" if not settings["configured"] else "disabled" if not settings["enabled"] else "unselected" if not settings["selected"] else "error" if self.error else "ready" if self.rows else "waiting"
            return {"status": state, "refreshing": self.pending, "error": self.error,
                    "rows": copy.deepcopy(self.rows), "selected_count": len(settings["selected"]),
                    "source": "SentimenTrader Data API", "frequency": "按指标原始周期（非实时行情）",
                    "method": "变动为相邻有效期差值；分位为本次最多 252 期样本内的中位秩，至少 20 期。未参与综合情绪评分。"}

    def _refresh(self):
        try:
            with self.lock:
                saved, generation = self.credentials.load(), self.generation
                previous = {r["id"]: r for r in self.rows}
            catalog = {row["id"]: row for row in saved["catalog"]}
            def read(identifier):
                meta = catalog[identifier]
                try:
                    payload = _fetch("/getSymbolDataLimitDays/" + quote(identifier, safe="") + "?days=252", saved)
                    now = datetime.now(timezone.utc)
                    return _row(meta, _history(payload, now), now.isoformat())
                except (DataError, ValueError):
                    old = previous.get(identifier, _row(meta, [], None))
                    return {**old, "status": "error", "error": "本轮获取失败；已有数值保留原始日期"}
            with ThreadPoolExecutor(max_workers=4) as pool:
                rows = list(pool.map(read, saved["selected"]))
            with self.lock:
                if self.generation == generation:
                    self.rows = rows
                    self.error = "部分指标本轮未更新，请检查数据权限或稍后重试" if any(r["status"] == "error" for r in rows) else None
        except Exception:
            with self.lock:
                if self.generation == locals().get("generation"):
                    self.error = "数据暂不可用，请检查账号配置"
        finally:
            with self.lock:
                self.pending = False


_clients = {}
_clients_lock = threading.Lock()


def client(config_path):
    path = Path(credential_config_path(config_path)).resolve()
    with _clients_lock:
        if path not in _clients:
            _clients[path] = Client(path)
        return _clients[path]
