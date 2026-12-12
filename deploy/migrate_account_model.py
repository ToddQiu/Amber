"""Offline, backed-up migration of the confirmed GS book into Todd's workspace."""
from pathlib import Path
from contextlib import closing
import json
import os
import shutil
import sqlite3


def migrate(root, backup):
    root, backup = Path(root), Path(backup)
    backup.mkdir(parents=True, exist_ok=False)
    accounts_path = root / 'accounts.sqlite3'
    with closing(sqlite3.connect(accounts_path)) as accounts:
        member = accounts.execute("SELECT id FROM members WHERE name='todd'").fetchone()
        if not member:
            raise ValueError('Todd account is missing')
        member = member[0]
    destination = root / 'members' / member
    source_path, target_path = root / 'config.json', destination / 'config.json'
    source = json.loads(source_path.read_text(encoding='utf-8'))
    target = json.loads(target_path.read_text(encoding='utf-8'))
    matches = [b for b in source.get('portfolios', []) if b.get('name', '').casefold() == 'todd'
               and any(p.get('symbol') == 'GS' for p in b.get('positions', []))]
    if len(matches) != 1:
        raise ValueError('Expected exactly one original Todd book containing GS')
    book = matches[0]
    if any(p.get('symbol') == 'BUG' for p in book['positions']):
        raise ValueError('Chosen Todd book unexpectedly contains BUG')
    if any(b.get('id') == book['id'] for b in target.get('portfolios', [])):
        raise ValueError('Destination already has this portfolio ID')
    shutil.copy2(source_path, backup / 'admin-config.json')
    shutil.copy2(target_path, backup / 'todd-old-config.json')
    for path, name in [(accounts_path, 'accounts.sqlite3'), (destination / 'data/research.db', 'todd-research.db')]:
        with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(backup / name)) as dst:
            src.backup(dst)

    # Keep the canonical book ID so versioned plans, research and performance remain attached.
    source_db = sqlite3.connect((root / 'data/research.db').as_uri() + '?mode=ro', uri=True)
    target_db = sqlite3.connect(destination / 'data/research.db')
    cache_rows = []
    try:
        rows = source_db.execute('SELECT id,kind,identity,version,observed_at,published_at,payload,sha256 '
                                 'FROM input_versions WHERE kind LIKE ? ORDER BY id', ('%:' + book['id'],)).fetchall()
        has_src_cache = source_db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='rolling_cache'"
        ).fetchone() is not None
        if has_src_cache:
            cache_rows = source_db.execute(
                'SELECT kind,identity,version,observed_at,published_at,payload,sha256,first_received_at '
                'FROM rolling_cache WHERE kind LIKE ?',
                ('%:' + book['id'],),
            ).fetchall()
        with target_db:
            for row in rows:
                new_id = target_db.execute('INSERT INTO input_versions(kind,identity,version,observed_at,published_at,payload,sha256) '
                                          'VALUES(?,?,?,?,?,?,?)', row[1:]).lastrowid
                for analysis in source_db.execute('SELECT * FROM analysis_records WHERE input_id=?', (row[0],)):
                    target_db.execute('INSERT INTO analysis_records VALUES(?,?,?,?,?,?,?,?,?)', (analysis[0], new_id, *analysis[2:]))
                for forecast in source_db.execute('SELECT * FROM forecasts WHERE input_id=?', (row[0],)):
                    target_db.execute('INSERT INTO forecasts VALUES(?,?,?,?,?,?,?,?)', (*forecast[:3], new_id, *forecast[4:]))
                    for table in ('forecast_entries', 'forecast_outcomes'):
                        for dependent in source_db.execute(f'SELECT * FROM {table} WHERE forecast_id=?', (forecast[0],)):
                            target_db.execute(f'INSERT INTO {table} VALUES({",".join("?" for _ in dependent)})', dependent)
            for crow in cache_rows:
                target_db.execute(
                    'INSERT OR REPLACE INTO rolling_cache(kind,identity,version,observed_at,published_at,payload,sha256,first_received_at) '
                    'VALUES(?,?,?,?,?,?,?,?)',
                    crow,
                )
    finally:
        source_db.close()
        target_db.close()

    # The old BUG book stays in the backup, not as a second live Todd portfolio.
    target['portfolio'] = {'deleted': True, 'positions': []}
    target['portfolios'] = [*target.get('portfolios', []), book]
    held = {(p['market'], p['symbol']) for p in book['positions']}
    watched = {(p['market'], p['symbol']) for p in target.get('watchlist', [])}
    for row in source.get('watchlist', []):
        key = (row['market'], row['symbol'])
        if key in held and key not in watched:
            target.setdefault('watchlist', []).append(row)
            watched.add(key)
    source['portfolios'] = [b for b in source['portfolios'] if b['id'] != book['id']]
    for path, raw in ((source_path, source), (target_path, target)):
        temporary = path.with_suffix('.migration.tmp')
        temporary.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        previous = path.stat()
        temporary.chmod(previous.st_mode & 0o777)
        if hasattr(os, 'chown'):
            os.chown(temporary, previous.st_uid, previous.st_gid)
        temporary.replace(path)
    with closing(sqlite3.connect(accounts_path)) as accounts, accounts:
        group = accounts.execute("SELECT id FROM account_groups WHERE name='公用群组'").fetchone()
        group = group[0] if group else accounts.execute("INSERT INTO account_groups(name) VALUES('公用群组')").lastrowid
        accounts.execute("UPDATE enrollments SET group_id=? WHERE name='todd'", (group,))
        accounts.execute('DELETE FROM book_grants WHERE book=?', (book['id'],))
        accounts.execute('DELETE FROM group_books WHERE book=?', (book['id'],))
        # Administrator login is renamed; existing member sessions remain valid.
        accounts.execute("DELETE FROM sessions WHERE member='stock'")
    result = {'book_id': book['id'], 'member_id': member, 'positions': len(book['positions']),
              'trades': len(book.get('trades', [])), 'research_versions': len(rows) + len(cache_rows), 'backup': str(backup)}
    (backup / 'migration.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    return result
