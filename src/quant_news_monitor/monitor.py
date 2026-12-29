from __future__ import annotations

import re
from dataclasses import dataclass, replace
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta

from .analyzers import Analyzer, NewsAnalysisBatch, RuleAnalyzer
from .config import AppConfig
from .models import Alert, NewsItem, canonical_news_url, utc_now
from .sources import NewsSource
from .stock_mentions import matches_stock
from .storage import NewsStore, append_alert
from .research_ledger import ResearchLedger, RecordingAnalyzer


@dataclass(frozen=True)
class RunSummary:
    fetched: int
    inserted: int
    analyzed: int
    alerts: tuple[Alert, ...]
    errors: tuple[str, ...]


def _dedupe_key(item: NewsItem) -> tuple[str, str, str]:
    """Cross-source duplicate key: same headline on the same day.

    The store dedupes by fingerprint, which still differs per symbol and per
    redirect URL, so one story (e.g. Nvidia) collected for several symbols or
    from Google/Yahoo/Bing shows up repeatedly. Google redirect URLs differ
    per symbol query, so including the URL let the same headline through
    3-4 times; a non-empty title alone (plus day) is the key. Only untitled
    items fall back to the URL. Nothing is invented, only repeats removed.
    """
    title = re.sub(r"\s+", " ", item.title.casefold()).strip()
    day = item.published_at.date().isoformat() if item.published_at else ""
    if title:
        return (title, "", day)
    url = canonical_news_url(item.url) or ""
    if not url:
        return ("", "", item.fingerprint)
    return ("", url, day)


class NewsMonitor:
    def __init__(
        self,
        config: AppConfig,
        sources: list[NewsSource],
        analyzer: Analyzer,
        store: NewsStore,
    ):
        self.config = config
        self.sources = sources
        if hasattr(analyzer, "watchlist"):
            analyzer.watchlist = config.watchlist
        self.ledger = ResearchLedger(config.storage.database.parent / "research.db",
                                     shared_path=config.storage.shared_research_database)
        self.analyzer = RecordingAnalyzer(analyzer,self.ledger)
        self.store = store

    def run_once(self, *, offline: bool = False, rescore_rules: bool = False,
                 history_days: int | None = None, limit: int | None = None) -> RunSummary:
        errors: list[str] = []
        collected: list[NewsItem] = []

        rules = isinstance(self.analyzer.analyzer, RuleAnalyzer)
        if rescore_rules and not rules:
            raise ValueError("历史规则重评需要使用规则分析器")
        sources = [source for source in self.sources if not rescore_rules and not (offline and source.is_network)]
        with ThreadPoolExecutor(max_workers=min(3,max(1,len(sources)))) as executor:
            futures = {executor.submit(source.collect,self.config.watchlist,self.config.max_items_per_asset):source for source in sources}
            for future in as_completed(futures):
                source = futures[future]
                try:
                    collected.extend(future.result())
                    warnings = list(getattr(source, "errors", ()))
                    if warnings:
                        # One line per source: 69 per-symbol warnings used to
                        # flood the header banner. Full detail stays on
                        # source.errors / the diagnostics page.
                        errors.append(f"数据源 {source.name} 部分失败（{len(warnings)} 项）: {warnings[0]}")
                except Exception as exc:
                    errors.append(f"数据源 {source.name} 失败: {type(exc).__name__}: {exc}")

        seen: set[tuple[str, str, str]] = set()
        unique: list[NewsItem] = []
        for item in collected:
            key = _dedupe_key(item)
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)
        collected = unique

        now = utc_now()
        cutoff = now - timedelta(hours=self.config.lookback_hours)
        if rescore_rules:
            cutoff = now - timedelta(days=history_days) if history_days is not None else None
        watches = {(w.market, w.symbol): w for w in self.config.watchlist}
        def eligible(item: NewsItem) -> bool:
            if not offline and (item.source == "demo" or item.title.startswith("[演示数据]")):
                return False
            watch = watches.get((item.market, item.symbol))
            return bool(watch and (cutoff is None or cutoff <= item.published_at) and item.published_at <= now + timedelta(minutes=5)
                        and (item.source in {"manual", "local-inbox"} or matches_stock(f"{item.title} {item.summary}", watch)))
        recent = [item for item in collected if eligible(item)]
        for item in recent:
            self.ledger.observe_news(item)
        inserted = self.store.add_items(recent)

        analyzed = 0
        alerts: list[Alert] = []
        analyzer_id = getattr(self.analyzer, "analysis_id", self.analyzer.name)
        batch_limit = limit or (500 if rules else 20)
        pending = self.store.pending_analyses(batch_limit, analyzer=analyzer_id, eligible=eligible,
                                              rules_only=rules, replay=rescore_rules, published_since=cutoff)
        batch = NewsAnalysisBatch(self.analyzer)
        for item, previous_analyzer in pending:
            previous_rule = previous_analyzer if rules else None
            try:
                watch = watches[(item.market, item.symbol)]
                item = replace(item, target_name=watch.name, target_aliases=watch.aliases)
                analysis = batch.analyze(item)
                if batch.unavailable and previous_analyzer:
                    # Never replace a completed analysis just because its requested upgrade failed.
                    self.store.save_error(item, batch.warning, analyzer=analyzer_id)
                    continue
                if not self.store.save_analysis(item, analysis, utc_now(), previous_rule=previous_rule,
                                                require_pending=(rules or batch.unavailable) and previous_rule is None):
                    continue
                if batch.unavailable:
                    self.store.save_error(item, batch.warning, analyzer=analyzer_id)
                analyzed += 1
            except Exception as exc:
                self.store.save_error(item, f"{type(exc).__name__}: {exc}", analyzer=analyzer_id)
                errors.append(f"分析 {item.symbol} / {item.title[:40]} 失败: {exc}")
                continue

            self.store.reconcile_alert(item.fingerprint, self.config.alert_threshold)
            if previous_rule or abs(analysis.score) < self.config.alert_threshold:
                continue

            alert = Alert(
                fingerprint=item.fingerprint,
                created_at=utc_now(),
                market=item.market,
                symbol=item.symbol,
                title=item.title,
                url=item.url,
                score=analysis.score,
                polarity="bullish" if analysis.score > 0 else "bearish",
                level="high" if abs(analysis.score) >= 0.65 else "medium",
                event_type=analysis.event_type,
                horizon=analysis.horizon,
                summary=analysis.summary,
                risk_flags=analysis.risk_flags,
            )
            if self.store.create_alert(alert):
                try:
                    append_alert(self.config.storage.alerts, alert)
                except OSError as exc:
                    errors.append(f"写入告警文件失败: {exc}")
                alerts.append(alert)

        if batch.unavailable:
            errors.append(batch.warning)
        return RunSummary(
            fetched=len(collected),
            inserted=inserted,
            analyzed=analyzed,
            alerts=tuple(alerts),
            errors=tuple(errors),
        )
