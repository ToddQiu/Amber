"""Shared workspace-independent market monitor pool for HostedServer."""
from __future__ import annotations

import threading
from typing import Any

from .index_catalog import INDEX_DEFINITIONS, index_selection


class _SharedNoopLifecycleProxy:
    """Delegate market reads to a shared monitor while isolating lifecycle mutations."""

    def __init__(self, target: Any):
        self._target = target

    def start(self) -> None:
        return None

    def shutdown(self) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._target, name)


class _SharedAssetMonitorProxy(_SharedNoopLifecycleProxy):
    """Share cross-asset market data while blocking per-workspace notification/interval overrides."""

    def set_system_notifications_enabled(self, enabled: bool) -> bool:
        return False

    def set_news_interval(self, seconds: int) -> None:
        return None


class _WorkspaceTranslatorView:
    """Expose workspace-scoped translation toggle atop a single shared NewsTranslator."""

    def __init__(self, shared: Any, config_store: Any, consumer_key: str):
        self._shared = shared
        self._config_store = config_store
        self._consumer_key = consumer_key
        self._lock = threading.Lock()
        self._closed = False
        self.enabled = bool(config_store.read().get("news_translation_enabled", False))
        shared.set_consumer_enabled(consumer_key, self.enabled)

    def start(self) -> None:
        with self._lock:
            if not self._closed:
                self._shared.set_consumer_enabled(self._consumer_key, self.enabled)

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            if not self._closed:
                self.enabled = bool(enabled)
                self._shared.set_consumer_enabled(self._consumer_key, self.enabled)

    def shutdown(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self.enabled = False
                self._shared.set_consumer_enabled(self._consumer_key, False)

    def status(self) -> dict[str, Any]:
        base = dict(self._shared.status())
        with self._lock:
            enabled = self.enabled
        base["enabled"] = enabled
        if not enabled:
            base["state"] = "disabled"
        return base

    def lookup(self, text: str, *, priority: int = 0, market: str = ""):
        if not self.enabled:
            from .news_translation import needs_translation
            return (text, "original") if not needs_translation(text) else (None, "disabled")
        return self._shared.lookup(text, priority=priority, market=market, force=True)

    def decorate(self, value: Any) -> Any:
        if not self.enabled:
            return _disabled_decorate(value)
        return self._shared.decorate(value, force=True)


def _disabled_decorate(value: Any) -> Any:
    """Return translation status 'disabled' when workspace disables translation but owner enables it."""
    import copy
    from .news_translation import needs_translation
    result = copy.deepcopy(value)

    def visit(item: Any) -> None:
        if isinstance(item, list):
            for child in item:
                visit(child)
        elif isinstance(item, dict):
            for child in list(item.values()):
                if isinstance(child, (list, dict)):
                    visit(child)
            for field in ("title", "summary", "news_summary", "evidence_title", "text"):
                text = item.get(field)
                if isinstance(text, str) and text:
                    if needs_translation(text):
                        item[field + "_zh"] = None
                        item[field + "_translation_status"] = "disabled"
                    else:
                        item[field + "_zh"] = text
                        item[field + "_translation_status"] = "original"
                    if field == "title":
                        item.pop("title_source_amount_zh", None)

    visit(result)
    return result


class _WorkspaceIndexView:
    """Share global index quotes while keeping each workspace's selected indices independent."""

    def __init__(self, shared: Any, config_store: Any, workspace_key: str):
        self._shared = shared
        self._config_store = config_store
        self._workspace_key = workspace_key
        self._lock = threading.Lock()
        self._closed = False
        default_ids = [d["id"] for d in INDEX_DEFINITIONS]
        raw_ids = config_store.read().get("index_watchlist", default_ids)
        try:
            self._ids = list(raw_ids)
            shared.watch_extra(workspace_key, self._ids)
        except ValueError:
            self._ids = default_ids
            shared.watch_extra(workspace_key, self._ids)

    def start(self) -> None:
        return None

    def shutdown(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self._shared.unwatch_extra(self._workspace_key)

    def configure(self, ids: Any) -> dict[str, Any]:
        selected = [row["id"] for row in index_selection(ids)]
        with self._lock:
            if self._closed:
                raise ValueError("工作空间已关闭，请重新载入工作台")
            self._config_store.set_value("index_watchlist", selected)
            self._shared.watch_extra(self._workspace_key, selected)
            self._ids = selected
        return self._shared.snapshot_for(selected)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            ids = list(self._ids)
        return self._shared.snapshot_for(ids)

    def refresh(self, *, force: bool = False) -> dict[str, Any]:
        self._shared.refresh(force=force)
        return self.snapshot()


class _WorkspaceEarningsView:
    """Share collected US earnings directory while applying workspace watchlist/portfolio scopes."""

    def __init__(self, shared: Any, config_store: Any):
        self._shared = shared
        self._config_store = config_store

    def start(self) -> None:
        return None

    def shutdown(self) -> None:
        return None

    def runtime(self) -> dict[str, Any]:
        return self._shared.runtime()

    def trigger_refresh(self) -> bool:
        return self._shared.trigger_refresh()

    def refresh(self) -> bool:
        return self._shared.refresh()

    def query(self, **kwargs: Any) -> dict[str, Any]:
        return self._shared.query_with_config(self._config_store, **kwargs)

    def annotations(self, *, today: Any = None) -> dict[str, Any]:
        return self._shared.annotations_with_config(self._config_store, today=today)


class SharedMarketPool:
    """Pool workspace-independent background monitors across HostedServer workspaces."""

    def __init__(self, owner_state: Any):
        self.owner_state = owner_state
        self.translator = owner_state.translator
        self.asset_monitor = owner_state.asset_monitor
        self.hynix_adr_monitor = owner_state.hynix_adr_monitor
        self.korea_stock_monitor = owner_state.korea_stock_monitor
        self.index_monitor = owner_state.index_monitor
        self.earnings_calendar = owner_state.earnings_calendar

    def for_workspace(self, config_store: Any, workspace_key: str) -> dict[str, Any]:
        return {
            "translator": _WorkspaceTranslatorView(self.translator, config_store, workspace_key),
            "asset_monitor": _SharedAssetMonitorProxy(self.asset_monitor),
            "hynix_adr_monitor": _SharedNoopLifecycleProxy(self.hynix_adr_monitor),
            "korea_stock_monitor": _SharedNoopLifecycleProxy(self.korea_stock_monitor),
            "index_monitor": _WorkspaceIndexView(self.index_monitor, config_store, workspace_key),
            "earnings_calendar": _WorkspaceEarningsView(self.earnings_calendar, config_store),
        }
