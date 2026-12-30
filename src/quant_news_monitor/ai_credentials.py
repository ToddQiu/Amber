"""Model credentials scoped to a desktop user or hosted account and provider endpoint."""
from __future__ import annotations

import os
from pathlib import Path
import threading
from tempfile import NamedTemporaryFile
from .model_providers import PROVIDERS, credential_scope, environment_key


def _write_private(path, data, *, replace=True):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        if replace:
            os.replace(tmp.name, path)
        else:
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                pass  # Another writer installed the account's key first.
    finally:
        Path(tmp.name).unlink(missing_ok=True)


class ModelCredentials:
    _lock = threading.RLock()

    def __init__(self, config_path, provider="openai", base_url=""):
        self.provider = provider
        self.env = PROVIDERS[provider].env
        scope = credential_scope(provider, base_url)
        account = Path(config_path).resolve().parent
        self.hosted = (account / ".stock-hosted-workspace").is_file()
        self.path = account / ".credentials" / (scope + (".fernet" if self.hosted else ".dpapi"))
        if self.hosted:
            member = account.parent.name == "members" and (account.parent.parent / ".stock-hosted-workspace").is_file()
            root = account.parent.parent if member else account
            self.seal_path = root / ".model-keyring" / (account.name if member else "owner")

    def _hosted_cipher(self, *, create=False):
        from cryptography.fernet import Fernet
        if create and not self.seal_path.exists():
            _write_private(self.seal_path, Fernet.generate_key(), replace=False)
        return Fernet(self.seal_path.read_bytes())

    def source(self):
        if not self.hosted and environment_key(self.provider):
            return "environment"
        if not self.path.is_file():
            return "none"
        return "account" if self.hosted else "windows_dpapi"

    def load(self):
        environment = "" if self.hosted else environment_key(self.provider)
        if environment:
            return environment
        with self._lock:
            if not self.path.is_file():
                return ""
            if self.hosted:
                from cryptography.fernet import InvalidToken
                try:
                    return self._hosted_cipher().decrypt(self.path.read_bytes()).decode()
                except InvalidToken:
                    raise ValueError("账号密钥无法读取") from None
            from .windows_dpapi import _unprotect_windows
            return _unprotect_windows(self.path.read_bytes()).decode("utf-8")

    def available_key(self):
        try:
            return self.load() or None
        except (OSError, RuntimeError, ValueError, UnicodeError):
            # A migrated Windows-user secret must not prevent the app opening.
            return None

    def status(self):
        source = self.source()
        configured = bool(self.available_key())
        return {"configured": configured, "source": source,
                "error": "密钥无法读取，请在当前账号重新配置" if source != "none" and not configured else None}

    def save(self, api_key):
        if self.source() == "environment":
            raise ValueError(f"当前密钥由 {self.env} 环境变量提供，请在启动环境中管理")
        if not isinstance(api_key, str):
            raise ValueError("请输入有效的 API Key")
        value = api_key.strip()
        if not (20 if self.provider == "openai" else 1) <= len(value) <= 4096 or not value.isascii() or not value.isprintable() or " " in value:
            raise ValueError("API Key 格式无效，请完整粘贴密钥，不要包含空格或换行")
        with self._lock:
            if self.hosted:
                encrypted = self._hosted_cipher(create=True).encrypt(value.encode())
            else:
                from .windows_dpapi import _protect_windows
                encrypted = _protect_windows(value.encode("utf-8"))
            _write_private(self.path, encrypted)

    def clear(self):
        if self.source() == "environment":
            raise ValueError(f"当前密钥由 {self.env} 环境变量提供，请在启动环境中管理")
        with self._lock:
            self.path.unlink(missing_ok=True)


OpenAICredentials = ModelCredentials
