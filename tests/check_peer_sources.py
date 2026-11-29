"""Opt-in public-source smoke test. No portfolio information leaves the machine."""
import json
import sys
from pathlib import Path

from quant_news_monitor.portfolio_research import fetch_peers

rows = {}
for symbol, exchange in [('HOOD', 'NASDAQ'), ('MP', 'NYSE'), ('MSFT', 'NASDAQ')]:
    own = fetch_peers([dict(symbol=symbol, exchange=exchange)])[0]
    others = fetch_peers([], 'US', own['industry'])
    rows.update({r['target']: r for r in [*others, own]})
    print(symbol, own['industry'], 'public candidates:', len(others), flush=True)
path = Path(sys.argv[1])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(list(rows.values()), ensure_ascii=False, indent=2), encoding='utf-8')
print('Public-only evidence saved:', path)
