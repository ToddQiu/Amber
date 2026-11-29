"""Opt-in public-network smoke check; never loads the user's config or ledger."""
import sys
import time
import json
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from test_webapp import make_config
from quant_news_monitor.webapp import AppState

with TemporaryDirectory(prefix='stock-public-research-smoke-') as root:
    app = AppState(make_config(Path(root)), start_asset_monitor=False)
    try:
        target = sys.argv[1] if len(sys.argv) > 1 else 'US:AAPL'
        app.portfolio_research.refresh(target)
        deadline = time.monotonic() + 150
        while app.portfolio_research.busy and time.monotonic() < deadline:
            time.sleep(0.5)
        result = app.portfolio_research.snapshot()
        print(json.dumps({'busy': result['busy'], 'error': result['error'],
            'peers': len(result.get('peers', [])), 'events': len(result.get('events', [])),
            'histories': {key: len(row['points']) for key, row in result.get('histories', {}).items()},
            'source_errors': result.get('errors', [])}, ensure_ascii=True), flush=True)
        assert not result['busy'] and not result['error'], 'Refresh did not complete'
        assert result.get('peers'), 'Public peer metrics unavailable'
        assert len(result.get('histories', {}).get(target, {}).get('points', [])) >= 8, 'Public history unavailable'
    finally:
        app.shutdown()
