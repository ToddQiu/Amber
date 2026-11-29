# Portfolio performance automatic calculation repair

2026-11-29, Asia/Shanghai. Shared cloud release; Windows cloud desktop needs a refresh, not a reinstall.

The MH Wenzhou live book had complete annual adjusted history for its 32 market-priced securities. GC007 / 204007.SS was incorrectly sent to the stock historical-price provider, which returned HTTP 404. The complete-portfolio guard then withheld simulated return, drawdown and volatility even though current principal valuation was present.

GC007 now retains its current principal weight in the buy-and-hold simulation. Its principal contribution is constant; quoted annualized repo rates never become prices or investment returns. Unconfirmed interest is excluded, and fixed principal does not enter return correlations. No stock with missing history is dropped or renormalized away. A principal-only portfolio has a deterministic flat model, without fabricated daily market bars.

The annual/rolling collector returns explicit principal metadata for GC007 and makes no historical-price request for it. Existing automatic collection remains: fresh histories are reused for 30 minutes, failed collections retry after 5 minutes, changes to the security list trigger collection. The page reads results every 30 seconds (60 seconds while hidden) and recomputes when holdings, cash or valuation updates arrive. Cash, quantities, trade history, principal settings, account membership and permissions are unchanged.

Validation:

- Regression reproduced both the missing-history failure and inappropriate repo-rate pricing, then passed after the fix.
- 23 Node tests passed, including annual calculation, missing-data guards, mirror consistency and research flows.
- 26 Python tests and 7 subtests passed: history collection, automatic refresh/cache isolation and analysis export.
- Headless Chromium and hidden packaged Electron both displayed all four metrics, recalculated after an isolated cash change, and polled a second time without any button click. Both had zero page errors. Electron remained invisible and unfocused.
- Live Wenzhou snapshot: approximately -1.99% year-to-date simulated return, -6.23% maximum drawdown, 6.72% annualized volatility, correlation 0.21; 213 common return intervals, 2025-12-31 through 2026-11-27. These are current-weight historical simulations, not actual account returns.

Deployed application files: `portfolio_research.py` and `ui/portfolio_research_core.js`. The source mirror and mini-program calculation mirror are kept aligned. Production rollback backup: `/var/backups/stock-performance-auto-20261129-224905`. Source-only deployment, no account data migration.
