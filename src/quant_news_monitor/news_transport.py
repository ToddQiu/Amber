from __future__ import annotations

import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPException
from datetime import timezone
from email.utils import parsedate_to_datetime


def retry_delay(headers, *, fallback: float = 300, now: float | None = None) -> float:
    now = time.time() if now is None else now
    delays = []
    value = (headers or {}).get("Retry-After")
    if value:
        try:
            delays.append(float(value))
        except (ValueError, TypeError):
            try:
                when = parsedate_to_datetime(value)
                if when.tzinfo is None: when = when.replace(tzinfo=timezone.utc)
                delays.append(when.timestamp()-now)
            except (ValueError, TypeError, OverflowError):
                pass
    reset = (headers or {}).get("x-rate-limit-reset")
    if reset:
        try: delays.append(float(reset)-now)
        except (ValueError, TypeError): pass
    valid = [delay for delay in delays if 0 <= delay < float("inf")]
    return max(1, *valid) if valid else fallback


class NewsHttpClient:
    """Only for public news: bounded cache, conditional requests and provider backoff."""

    def __init__(self, *, clock=time.monotonic, opener=None, min_host_interval_seconds: float = 1.0):
        self.clock, self.opener = clock, opener
        # Minimum gap between request *starts* to one host. A ~70-symbol
        # watchlist used to fire parallel bursts at news.google.com and hit
        # 429s; spacing starts keeps one detection round under the limit.
        self.min_host_interval_seconds = max(0.0, float(min_host_interval_seconds))
        self._lock = threading.RLock()
        self._entries = {}
        self._hosts = {}
        self._host_locks: dict[str, threading.Lock] = {}
        self._host_last_start: dict[str, float] = {}

    def fetch(self, url: str, *, timeout: int, ttl: int = 15, headers=None, max_bytes: int = 2_000_000) -> bytes:
        with self._lock:
            if url not in self._entries:
                if len(self._entries) >= 256:
                    oldest = next((key for key,value in self._entries.items() if not value["busy"]), None)
                    if oldest is not None: self._entries.pop(oldest)
                self._entries[url] = {"lock":threading.Lock(),"busy":0,"payload":None,"checked":-float("inf"),"next":0,"failures":0,"etag":None,"modified":None}
            entry = self._entries[url]
            entry["busy"] += 1
        try:
            with entry["lock"]:
                now = self.clock()
                host = urllib.parse.urlsplit(url).hostname or "news"
                if entry["payload"] is not None and now-entry["checked"] < ttl:
                    return entry["payload"]
                with self._lock:
                    blocked_until = max(entry["next"], self._hosts.get(host,0))
                if now < blocked_until:
                    # The provider is backing off, but a previous good payload
                    # is still usable: serve it stale instead of failing the
                    # whole detection round. Article timestamps are kept, so
                    # readers still see dated news, not fresh-looking data.
                    if self._rate_limited_cache(entry, host, ttl):
                        entry["stale_served"] = entry.get("stale_served", 0) + 1
                        return entry["payload"]
                    raise OSError(f"{host} 请求退避中，约 {int(blocked_until-now)+1} 秒后重试")
                # Space out request starts to this host (holds only the
                # per-host pacing lock, so other hosts are unaffected).
                with self._lock:
                    host_lock = self._host_locks.setdefault(host, threading.Lock())
                with host_lock:
                    wait = self._host_last_start.get(host, 0.0) + self.min_host_interval_seconds - self.clock()
                    if wait > 0:
                        time.sleep(wait)
                    # A preceding request may have received Retry-After while
                    # this worker was queued for the same host.
                    with self._lock:
                        remaining = self._hosts.get(host, 0) - self.clock()
                    if remaining > 0:
                        if self._rate_limited_cache(entry, host, ttl):
                            return entry["payload"]
                        raise OSError(f"{host} 请求退避中，约 {int(remaining)+1} 秒后重试")
                    self._host_last_start[host] = self.clock()
                request_headers = {"User-Agent":"QuantNewsMonitor/0.1 (+local research tool)",**(headers or {})}
                if entry["etag"]: request_headers["If-None-Match"] = entry["etag"]
                if entry["modified"]: request_headers["If-Modified-Since"] = entry["modified"]
                request = urllib.request.Request(url,headers=request_headers)
                try:
                    try:
                        with (self.opener or urllib.request.urlopen)(request,timeout=timeout) as response:
                            payload = response.read(max_bytes + 1)
                            if len(payload)>max_bytes: raise ValueError("来源响应过大")
                            entry.update(payload=payload,etag=response.headers.get("ETag"),modified=response.headers.get("Last-Modified"))
                    except urllib.error.HTTPError as exc:
                        if exc.code != 304 or entry["payload"] is None: raise
                    entry.update(checked=self.clock(),next=0,failures=0)
                    return entry["payload"]
                except (OSError,ValueError,HTTPException) as exc:
                    entry["failures"] += 1
                    delay = min(900,30*2**min(entry["failures"]-1,5))
                    if isinstance(exc,urllib.error.HTTPError):
                        if exc.code in {429,503}:
                            delay = retry_delay(exc.headers,fallback=max(300,delay))
                            with self._lock: self._hosts[host] = max(self._hosts.get(host,0),self.clock()+delay)
                        elif exc.code in {401,403}: delay = 900
                    entry["next"] = self.clock()+delay
                    if self._rate_limited_cache(entry, host, ttl):
                        entry["stale_served"] = entry.get("stale_served", 0) + 1
                        return entry["payload"]
                    reason = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
                    raise OSError(f"{host} 暂不可用（{reason}），{int(delay)} 秒后重试") from exc
        finally:
            with self._lock: entry["busy"] -= 1

    def _rate_limited_cache(self, entry, host, ttl):
        # Reuse a recently validated feed only for provider throttling. A
        # disconnect, invalid payload or forbidden source must remain visible.
        now = self.clock()
        with self._lock:
            return (entry["payload"] is not None and now < self._hosts.get(host, 0)
                    and now - entry["checked"] <= ttl + 900)


news_http = NewsHttpClient()
