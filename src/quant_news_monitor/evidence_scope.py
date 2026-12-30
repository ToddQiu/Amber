"""Identity, timing and eligibility rules shared by live and frozen evidence."""
from datetime import datetime, timezone
from urllib.parse import urlsplit

from .security_master import normalize


def target_key(row) -> tuple[str, str] | None:
    """Use the exchange-qualified security key. A missing identity never matches."""
    if not row.get("market") or not row.get("symbol"):
        return None
    try:
        return normalize(row["market"], row["symbol"])
    except ValueError:
        return None


def evidence_time(value):
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None


def public_link(value):
    url = str(value or "").strip()
    try:
        parts = urlsplit(url)
        if parts.scheme in {"http", "https"} and parts.hostname and parts.username is None:
            return url
    except ValueError:
        pass
    return ""


def direction_allowed(row):
    metadata = row.get("analysis_metadata") or {}
    return row.get("direction_eligible") is not False and metadata.get("direction_eligible") is not False
