"""Physical storage of immutable research inputs. Hashes always cover original JSON."""
from __future__ import annotations

import hashlib
import zlib


_ZLIB_V1 = b"STock:zlib:1\0"


def encode_input(kind: str, text: str) -> tuple[str | bytes, str]:
    raw = text.encode("utf-8")
    checksum = hashlib.sha256(raw).hexdigest()
    # Other input types are also queried as JSON by SQLite.
    if kind == "forecast_inputs" and len(raw) >= 4096:
        packed = _ZLIB_V1 + zlib.compress(raw, level=3)
        if len(packed) < len(raw):
            return packed, checksum
    return text, checksum


def input_text(value: str | bytes, checksum: str) -> str:
    if isinstance(value, str):
        return value
    if not value.startswith(_ZLIB_V1):
        raise ValueError("无法识别研究输入的存储格式")
    try:
        raw = zlib.decompress(value[len(_ZLIB_V1):])
    except zlib.error as exc:
        raise ValueError("预测依据解压失败，请核对研究库备份") from exc
    if hashlib.sha256(raw).hexdigest() != checksum:
        raise ValueError("预测依据校验失败，请核对研究库备份")
    return raw.decode("utf-8")
