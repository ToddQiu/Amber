"""Native WeChat sessions; business requests retain HostedHandler's workspace checks."""
import hashlib
import hmac
import re
from http import HTTPStatus
from urllib.parse import urlsplit

from .hosted_accounts import login_rate_key

APP_ID = "wxc4a019c56f77fadc"
SESSION_PATH = "/api/mini/session"


def bearer(handler):
    values = handler.headers.get_all("Authorization", [])
    if len(values) == 1 and re.fullmatch(r"Bearer mini_[A-Za-z0-9_-]{43}", values[0]):
        return values[0][7:]
    return ""


def native_origin(handler):
    """None means the existing browser origin/CSRF rules still apply."""
    path = urlsplit(handler.path).path
    if path != SESSION_PATH and not (path.startswith('/api/') and bearer(handler)):
        return None
    refs = handler.headers.get_all("Referer", [])
    return (handler.headers.get_all("Host", []) == [handler.server.public_host]
            and not handler.headers.get_all("Origin", [])
            and not handler.headers.get("Sec-Fetch-Site")
            and not handler.headers.get("Cookie")
            and len(refs) == 1
            and re.fullmatch(r"https://servicewechat\.com/" + APP_ID + r"/[\w.-]+/page-frame\.html", refs[0]) is not None)


def context(handler, user):
    accounts = handler.server.accounts
    group = accounts.shared_workspace_group(user)
    display = "admin" if user == "stock" else next(
        (row["display_name"] for row in accounts.members() if row["id"] == user), "Amber")
    return {"user": user, "display_name": display, "group": str(group) if group else "personal",
            "workspace_name": "MH 共用工作台" if group else "管理员工作台" if user == "stock" else "个人工作台",
            "is_admin": user == "stock"}


def session(handler):
    if not handler._origin_ok():
        return
    accounts = handler.server.accounts
    token = bearer(handler)
    user = accounts.identify(token)
    try:
        if handler.command == "GET":
            if not user:
                handler._send_json({"error": "请登录 Amber"}, status=HTTPStatus.UNAUTHORIZED)
                return
            handler._send_json(context(handler, user))
            return
        # Do not read browser cookies or change the browser's session.
        data = handler._read_json(max_length=4096)
        action = data.get("action", "login")
        if action == "logout":
            accounts.logout(token)
            handler._send_json({"ok": True})
            return
        if action == "password":
            if not user or user == "stock":
                raise ValueError("请使用已登录的个人账号修改密码")
            if not all(isinstance(data.get(k), str) for k in ("current", "new")):
                raise ValueError("密码格式不正确")
            accounts.change_password(user, data["current"], data["new"])
        elif action == "login":
            name, password = data.get("name"), data.get("password")
            if not isinstance(name, str) or not isinstance(password, str) or not 1 <= len(password) <= 256 or len(name) > 80:
                raise ValueError("请填写账号和密码")
            # Same failure limiter (and bucket) as the web login form.
            rate_key = login_rate_key(name, handler.client_address[0])
            retry = handler.server.login_limiter.retry_after(rate_key)
            if retry:
                handler._retry_after = retry
                handler._send_json({"error": "登录尝试过于频繁，请稍后再试"},
                                   status=HTTPStatus.TOO_MANY_REQUESTS)
                return
            try:
                if name.strip().casefold() == "admin":
                    user = "stock" if hmac.compare_digest(hashlib.sha256(("admin:" + password).encode()).digest(),
                                                           handler.server.credential_digest) else None
                else:
                    user = accounts.authenticate(name, password)
            except ValueError:
                handler.server.login_limiter.record_failure(rate_key)
                raise
            if not user:
                handler.server.login_limiter.record_failure(rate_key)
                handler._send_json({"error": "账号或密码错误，或账号已停用"}, status=HTTPStatus.UNAUTHORIZED)
                return
            handler.server.login_limiter.record_success(rate_key)
            accounts.logout(token)
        else:
            raise ValueError("账号操作无效")
        handler._send_json({**context(handler, user), "token": accounts.session(user, client="mini")})
    except (ValueError, TypeError) as exc:
        handler._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
