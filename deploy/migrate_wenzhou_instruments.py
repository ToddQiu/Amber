"""Promote the two confirmed Wenzhou statement records without new executions.

Run with the service stopped and a config backup: python ... CONFIG BOOK_ID
"""
import copy
import sys
from datetime import datetime, timezone
from decimal import Decimal

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_book import get_portfolio
from quant_news_monitor.security_master import cached_identity


def migrate(data, book_id):
    data = copy.deepcopy(data)
    book = get_portfolio(data, book_id)
    for field, symbol, name, quantity, cost, sector in (
        ('receivable_positions', '204007.SS', 'GC007', 15000, 100, '现金管理'),
        ('unresolved_positions', '518850.SS', '黄金9999', 5900, 10.1986, '贵金属'),
    ):
        candidates = [r for r in book.get(field, []) if name in r.get('name', '')]
        if not candidates:
            continue  # Already migrated; never restore a subsequently closed holding.
        if len(candidates) != 1 or any(p['symbol'] == symbol for p in book.get('positions', [])):
            raise ValueError('Duplicate instrument; reconcile before migration')
        original = candidates[0]
        if original.get('quantity') != quantity or original.get('displayed_cost') != cost:
            raise ValueError('Statement balance changed; inspect before migration')
        imports = [r for r in book.get('position_imports', []) if name in r.get('name', '')]
        if len(imports) != 1:
            raise ValueError('Expected one existing opening import')
        initial = imports[0]
        identity = cached_identity('CN', symbol)
        now = datetime.now(timezone.utc).isoformat()
        position = dict(market='CN', symbol=symbol, name=identity['name'], currency='CNY',
            quantity=quantity, average_cost=cost, original_cost=cost, cost_currency='CNY',
            cost_display_currency='CNY', cost_fx_rate=1.0, asset_type=identity['asset_type'],
            identity_source=identity['source'], created_at=initial['recorded_at'], updated_at=now,
            import_batch=book.get('import_batch'), source_registration=copy.deepcopy(original),
            plan=dict(strategy='其他实盘', sector=sector, account_name=book.get('name', ''),
                      asset_class='国债逆回购' if field == 'receivable_positions' else '黄金ETF'))
        book.setdefault('positions', []).append(position)
        book[field].remove(original)
        initial.setdefault('original_symbol', initial.get('symbol'))
        initial['symbol'] = symbol
        initial['name'] = identity['name']
        initial['identity_confirmed_at'] = now
        if field == 'receivable_positions':
            balance = Decimal(str(book.get('receivable_balances', {}).get('CNY', 0)))
            principal = Decimal(str(original['market_value_cny']))
            if principal != Decimal(quantity) * Decimal(cost) or balance < principal:
                raise ValueError('Reverse-repo principal does not match receivable')
            book['receivable_balances']['CNY'] = float(balance - principal)
        ConfigStore._ensure_position_in_watchlist(data, position)
    return data


if __name__ == '__main__':
    store = ConfigStore(sys.argv[1])
    before = store.read()
    after = migrate(before, sys.argv[2])
    if after != before:
        store.write(after)
    book = get_portfolio(after, sys.argv[2])
    print({'positions': len(book['positions']), 'initial_records': len(book.get('position_imports', [])),
           'remaining_recorded': len(book.get('receivable_positions', [])) + len(book.get('unresolved_positions', []))})
