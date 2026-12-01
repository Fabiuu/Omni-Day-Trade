"""Read-only restored DEMO host history, not live broker state or prompt memory."""
import json
import sqlite3
from pathlib import Path
from urllib.parse import quote
from engine.storage.forex_operation_json import normalize_operation
from engine.ops.linkguard import is_link


def read_forex_demo_state(root, *, limit=50):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('invalid_limit')
    root = Path(root).absolute()
    db = root / 'forex_demo.sqlite'
    if any(is_link(p) for p in (db, *db.parents)):
        raise ValueError('symlink_forbidden')
    if not db.is_file():
        raise ValueError('host_database_required')
    uri = 'file:' + quote(str(db), safe='/') + '?mode=ro'
    conn = sqlite3.connect(uri, uri=True, timeout=2)
    try:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        if conn.execute('PRAGMA application_id').fetchone()[0] != 0x46444858:
            raise ValueError('foreign_database')
        pending_count = conn.execute('SELECT count(*) FROM forex_shadow_pending').fetchone()[0]
        settled_count = conn.execute('SELECT count(*) FROM forex_shadow_outbox').fetchone()[0]
        pending = []
        for pair, entry, expiry, side in conn.execute(
                'SELECT pair,entry_ms,expiry_ms,team_side FROM forex_shadow_pending ORDER BY entry_ms DESC LIMIT ?', (limit,)):
            if pair not in ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY') or side not in ('CALL', 'PUT', None):
                raise ValueError('invalid_pending')
            if type(entry) is not int or type(expiry) is not int or entry <= 0 or expiry != entry + 900000:
                raise ValueError('invalid_pending')
            pending.append(dict(symbol=pair, direction=side, entry_ms=entry, expiry_ms=expiry,
                                conta='DEMO', status='pending', provenance='hypothetical'))
        settled = []
        for event_id, raw in conn.execute(
                'SELECT event_id,payload FROM forex_shadow_outbox ORDER BY entry_ms DESC,event_id DESC LIMIT ?', (limit,)):
            if type(raw) is not str or len(raw.encode('utf-8')) > 32768:
                raise ValueError('invalid_settlement')
            payload = json.loads(raw)
            if (payload.get('environment') != 'demo' or payload.get('hypothetical') is not True
                    or payload.get('execution_allowed') is not False or payload.get('record_type') != 'candle_settlement'):
                raise ValueError('demo_shadow_only')
            team = [r for r in payload['comparisons'] if r.get('kind') == 'team']
            if len(team) != 1:
                raise ValueError('team_result_required')
            row = team[0]
            if row.get('side') not in ('CALL', 'PUT'):
                continue
            settled.append(normalize_operation(dict(schema_version=1, operation_id=event_id+':team',
                conta='DEMO', symbol=payload['pair'], direction=row['side'], decided_at=payload['entry_epoch'],
                result=row['result'], profit=None if row['profit'] is None else float(row['profit']),
                confidence=None, provenance='hypothetical', code_hash=payload['code_hash'])))
        return dict(schema_version=1, conta='DEMO', restored=True, live=False, read_only=True,
                    execution_allowed=False, source='local_shadow_history',
                    pending_count=pending_count, settlement_event_count=settled_count,
                    pending=pending, operations=settled, limit=limit,
                    truncated=pending_count > limit or settled_count > limit)
    finally:
        conn.close()
