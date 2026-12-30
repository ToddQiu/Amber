"""Desktop portfolio operations on one granted book, using the signed-in member's services."""
from . import investment
from .config_store import ConfigStore
from .etf_research import IDENTITY, latest_holdings
from .evidence_scope import target_key
from .instrument_analysis import InstrumentAnalysis
from .portfolio_account import session_exits
from .portfolio_book import DEFAULT_ID, get_portfolio
from .research_ledger import ResearchLedger
from .webapp import AppState


class _BookStore(ConfigStore):
    def __init__(self, member, owner, book_id):
        # All desktop configuration mutations acquire this path's shared RLock.
        super().__init__(owner.path)
        self.member, self.owner, self.book_id = member, owner, book_id

    def book(self):
        return get_portfolio(self.owner.read(), self.book_id)

    def read(self):
        data = self.member.read()
        book = self.book()
        data["portfolio"] = book if self.book_id == DEFAULT_ID else {"deleted": True}
        data["portfolios"] = [] if self.book_id == DEFAULT_ID else [book]
        return data

    def write(self, data):
        with self._lock:
            raw = self.owner.read()
            previous = get_portfolio(raw, self.book_id)
            updated = get_portfolio(data, self.book_id)
            held = {(row["market"], row["symbol"]) for row in previous.get("positions", [])}
            previous.clear()
            previous.update(updated)
            for row in updated.get("positions", []):
                if (row["market"], row["symbol"]) not in held:
                    self._ensure_position_in_watchlist(raw, row)
            self.owner.write(raw)


class _BookQuotes:
    def __init__(self, monitor, store):
        self.monitor, self.store = monitor, store

    def snapshot(self, portfolio_id=None):
        if portfolio_id not in (None, self.store.book_id):
            raise ValueError("组合与当前共享组合不符")
        account = self.store.book()
        pairs = {(p["market"],p["symbol"]) for p in [*account.get("positions", []), *account.get("pending_positions", [])]}
        pairs.update(session_exits(account, self.monitor.now()))
        visible = {symbol for _,symbol in pairs}
        snap = self.monitor.snapshot(self.store.book_id)
        snap["quotes"] = [q for q in snap.get("quotes", []) if q.get("symbol") in visible
                          and (not q.get("market") or (q["market"],q["symbol"]) in pairs)]
        snap["errors"] = [s for s in snap.get("errors", []) if str(s).partition(":")[0] in visible
                          or str(s).partition(":")[0] in snap.get("fx_rates", {})]
        return snap

    def trigger_refresh(self):
        return self.monitor.trigger_refresh()


class _BookResearch:
    def __init__(self, research, state):
        self.research, self.state = research, state

    def __getattr__(self, name):
        return getattr(self.research, name)

    def snapshot(self, year=None, *, target=None):
        data = self.research.snapshot(year, **({'target': target} if target is not None else {}))
        # The desktop analysis snapshot embeds workspace-wide news and ETF disclosure feeds.
        targets = self.state.targets()
        data["funds"] = self.state.visible_funds(data.get("funds", {}), targets)
        posts = []
        for post in data.get("posts", []):
            keys = set(post.get("targets") or []) | {post.get("target"), f"{post.get('market')}:{post.get('symbol')}"}
            if keys & targets:
                posts.append({**post, "targets": sorted(keys & targets),
                              "assessments": [a for a in post.get("assessments") or [] if a.get("target") in targets]})
        data["posts"] = posts
        return data


class _BookLedger(ResearchLedger):
    def __init__(self, path, store):
        super().__init__(path)
        self.store = store

    def save_card(self, payload):
        targets = {f"{p['market']}:{p['symbol']}" for p in self.store.book().get("positions", [])}
        if not isinstance(payload, dict) or payload.get("target") not in targets:
            raise ValueError("研究标的须为当前共享组合的持仓")
        return super().save_card(payload)


class _BookAnalysis(InstrumentAnalysis):
    def _saved(self, target):
        # Other members can publish to this book while its detail tab is open.
        saved = self.app.research_ledger.inputs(f'instrument_analysis:{target}', limit=1)['items']
        latest = saved[0]['payload'] if saved else {}
        if latest.get('status') == 'error' and '权限验证失败' in (latest.get('error') or ''):
            # Older versions published one member's credential failure to the whole book.
            latest = {**latest, 'status': 'stale' if latest.get('analysis') else 'waiting',
                      'attempted_at': '', 'error': None}
        cached = self.cache.get(target)
        if not cached or latest.get('attempted_at', '') > cached.get('attempted_at', ''):
            self.cache[target] = latest or {'status': 'waiting'}
        return self.cache[target]


class SharedPortfolioState(AppState):
    def __init__(self, member, owner, book_id, *, native_ledger=False):
        self.member, self.owner, self.book_id = member, owner, book_id
        self.config_store = _BookStore(member.config_store, owner.config_store, book_id)
        self.portfolio_monitor = _BookQuotes(owner.portfolio_monitor, self.config_store)
        self._portfolio_researches = {book_id: _BookResearch(owner.get_portfolio_research(book_id), self)}
        ledger_path = owner.research_ledger.path if native_ledger else owner.config_path.parent / "shared-books" / book_id / "research.db"
        self.research_ledger = _BookLedger(ledger_path, self.config_store)
        self.instrument_analysis = _BookAnalysis(self)

    def __getattr__(self, name):
        return getattr(self.member, name)

    @property
    def portfolio_ledger(self):
        return self.owner.research_ledger

    def portfolio_directory(self, raw=None, current=None, *, book_ids=None):
        return self.member.portfolio_directory()

    def get_portfolio_research(self, portfolio_id=DEFAULT_ID):
        if portfolio_id != self.book_id:
            raise ValueError("组合与当前共享组合不符")
        return self._portfolio_researches[portfolio_id]

    def _portfolio_view(self, account, portfolio_snapshot, scoped_news, watchlist, *, compact=True):
        news, factors = self.owner._holding_signals(account)
        return super()._portfolio_view(account, portfolio_snapshot, news, factors, compact=compact)

    def targets(self):
        book = self.config_store.book()
        targets = {f"{p['market']}:{p['symbol']}" for p in book.get("positions", [])}
        for item in investment.plans(self.portfolio_ledger, include_archived=True, portfolio_id=self.book_id):
            targets.update(row["key"] for row in item["plan"]["targets"])
        return targets

    @staticmethod
    def visible_funds(funds, targets):
        # The imported disclosure directory keys US ETFs by ticker and Chinese funds by code.
        symbols = {t.split(":", 1)[1] for t in targets}
        symbols.update(t.split(":", 1)[1].split(".")[0] for t in targets if t.startswith(("CN:", "FUND:")))
        return {key: fund for key, fund in funds.items() if key in targets or key in symbols}

    def etf_inputs(self, *, offset=0):
        funds = latest_holdings(self.portfolio_ledger)["payload"]["funds"]
        visible = self.visible_funds(funds, self.targets())
        row = {"identity": IDENTITY, "payload": {"funds": visible}}
        return {"items": [row] if visible and offset <= 0 else [], "total": int(bool(visible))}

    def instrument_news_snapshot(self, market, symbol):
        key = target_key({"market": market, "symbol": symbol})
        if not key or not any(target_key(p) == key for p in self.config_store.book().get('positions', [])):
            raise ValueError("该标的不在当前组合中")
        return self.owner.instrument_news_snapshot(*key)

    def shutdown(self):
        self.instrument_analysis.shutdown()
