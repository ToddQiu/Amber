"""Metadata provider for hosted Windows desktop installer releases."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


DEFAULT_DESKTOP_RELEASE: dict[str, Any] = {
    "version": "1.2.0",
    "filename": "Amber-Setup-1.2.0-x64.exe",
    "download_path": "/downloads/Amber-Setup-1.2.0-x64.exe",
    "sha256": "67031b9565c6643914f468f4ea9897fabc31eabbe6850746f28107a5d6559551",
    "bytes": 157579231,
    "released_at": "2026-12-01T11:51:38+08:00",
    "signed": False,
    "min_supported_version": "1.1.0",
    "notes": [
        "同步云端多租户共享行情池与接口响应性能优化",
        "新增桌面端版本检测、SHA-256 校验下载与交互式安装入口（未商业签名）",
        "保留现有账号体系、MH 共用隔离与云端数据源",
    ],
}


def desktop_release_metadata(public_origin: str = "") -> dict[str, Any]:
    """Return current Windows installer release metadata, allowing env override."""
    payload = dict(DEFAULT_DESKTOP_RELEASE)
    payload["notes"] = list(DEFAULT_DESKTOP_RELEASE["notes"])
    override = os.environ.get("STOCK_DESKTOP_RELEASE_FILE", "").strip()
    if override:
        path = Path(override)
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                payload.update({k: v for k, v in loaded.items() if v is not None})
    filename = str(payload.get("filename") or f"Amber-Setup-{payload['version']}-x64.exe")
    payload["filename"] = filename
    download_path = str(payload.get("download_path") or f"/downloads/{filename}")
    if not download_path.startswith("/"):
        download_path = "/" + download_path
    payload["download_path"] = download_path
    origin = public_origin.rstrip("/") if public_origin else ""
    payload["download_url"] = f"{origin}{download_path}" if origin else download_path
    payload["signed"] = bool(payload.get("signed", False))
    return payload
