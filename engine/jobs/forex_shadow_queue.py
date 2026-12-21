"""Durable SQLite queue for forex candle shadow settlements. No I/O, network, or orders."""
from __future__ import annotations

import json
import hashlib
import sqlite3
from decimal import Decimal, InvalidOperation
from typing import Optional

from engine.agents.forex_shadow_baselines import (
    plan_baselines, VALID_PAIRS, SCOPE_DURATION, DEFAULT_SEED,
    MAX_EPOCH, SIGNAL_ID_RE, STAKE,
)
from engine.agents.forex_candle_shadow_settlement import (
    settle_candle_shadow, settle_candle_comparison, MAX_CANDLES, VALID_TIE_POLICIES,
)

ALLOWED_PAIRS = VALID_PAIRS
_PAIRS_SQL = ', '.join(repr(p) for p in ALLOWED_PAIRS)
DURATION_MS = SCOPE_DURATION * 1000
WATERMARK_MAX_AGE_MS = 60_000  # final window: 0 < entry_ms - open_asof_ms <= 60000
MAX_OUTBOX_LIMIT = 1000


class ForexShadowQueue:
    """Durable queue for pending candle shadow settlements.

    Uses the caller's SQLite connection. Requires conn not in transaction
    before public mutations (caller owns transaction boundaries).
    """

    def __init__(self, conn: sqlite3.Connection):
        # Check transaction state BEFORE any DB operation
        if conn.in_transaction:
            raise RuntimeError('caller must not be in transaction')
        self.conn = conn
        self._init_tables()

    def _init_tables(self) -> None:
        """Create narrowly-named tables for the shadow queue."""
        # Use explicit cursor with row_factory for own queries only
        cur = self.conn.cursor()
        cur.row_factory = sqlite3.Row
        # issue 8: banco antigo tem CHECK de 3 pares; renomeia p/ recriar
        # com os 25 e copiar as linhas (nada apagado).
        _legadas = []
        for _t in ('forex_shadow_pending', 'forex_shadow_watermark',
                   'forex_shadow_outbox'):
            _row = cur.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                (_t,)).fetchone()
            if _row and 'frxAUDCAD' not in (_row[0] or ''):
                cur.execute(f'ALTER TABLE {_t} RENAME TO {_t}_legado3')
                _legadas.append(_t)
        cur.executescript(f"""
            CREATE TABLE IF NOT EXISTS forex_shadow_pending (
                pair TEXT NOT NULL PRIMARY KEY,
                signal_id TEXT NOT NULL,
                entry_ms INTEGER NOT NULL,
                expiry_ms INTEGER NOT NULL,
                team_side TEXT,          -- 'CALL', 'PUT', or NULL (HOLD/no quorum)
                team_reason TEXT,        -- reason when team_side is NULL
                payout_total_config TEXT NOT NULL,  -- Decimal as string
                tie_policy TEXT NOT NULL, -- 'loss', 'unavailable', 'neutral'
                code_hash TEXT,          -- optional 40 hex
                open_asof_ms INTEGER NOT NULL,  -- as_of_ms when opened
                last_asof_ms INTEGER NOT NULL,  -- last advance as_of_ms
                entry_price_str TEXT,    -- snapshot of entry price (first seen, Decimal str)
                status TEXT NOT NULL DEFAULT 'pending',  -- 'pending', 'settled', 'unavailable'
                created_ts INTEGER NOT NULL,  -- time.time_ns() // 1_000_000
                CHECK (pair IN ({_PAIRS_SQL})),
                CHECK (team_side IS NULL OR team_side IN ('CALL', 'PUT')),
                CHECK (tie_policy IN ('loss', 'unavailable', 'neutral')),
                CHECK (status IN ('pending', 'settled', 'unavailable'))
            );

            -- Terminal watermark per pair: highest entry_ms ever finalized
            CREATE TABLE IF NOT EXISTS forex_shadow_watermark (
                pair TEXT NOT NULL PRIMARY KEY,
                max_entry_ms INTEGER NOT NULL,
                updated_ts INTEGER NOT NULL,
                CHECK (pair IN ({_PAIRS_SQL}))
            );

            -- Outbox: completed settlements ready for JSONL export
            CREATE TABLE IF NOT EXISTS forex_shadow_outbox (
                event_id TEXT NOT NULL PRIMARY KEY,
                pair TEXT NOT NULL,
                signal_id TEXT NOT NULL,
                entry_ms INTEGER NOT NULL,
                payload TEXT NOT NULL,  -- JSON of settlement record
                delivered INTEGER NOT NULL DEFAULT 0,
                created_ts INTEGER NOT NULL,
                CHECK (pair IN ({_PAIRS_SQL}))
            );

            CREATE INDEX IF NOT EXISTS idx_forex_shadow_outbox_undelivered
                ON forex_shadow_outbox (delivered, created_ts);
        """)
        for _t in _legadas:
            _cols = [r[1] for r in cur.execute(f'PRAGMA table_info({_t})')]
            _lista = ', '.join(_cols)
            cur.execute(f'INSERT OR IGNORE INTO {_t} ({_lista}) '
                        f'SELECT {_lista} FROM {_t}_legado3')
            cur.execute(f'DROP TABLE {_t}_legado3')
        self.conn.commit()

    def _validate_not_in_transaction(self) -> None:
        """Ensure caller is not in a transaction before public mutations."""
        if self.conn.in_transaction:
            raise RuntimeError('caller must not be in transaction')

    def _now_ms(self) -> int:
        import time
        return time.time_ns() // 1_000_000

    def _validate_signal_id(self, signal_id: str) -> None:
        if type(signal_id) is not str or not SIGNAL_ID_RE.fullmatch(signal_id):
            raise ValueError('signal_id must be 1-96 alnum _:.-')

    def _validate_pair(self, pair: str) -> None:
        if type(pair) is not str or pair not in ALLOWED_PAIRS:
            raise ValueError(f'invalid pair: {pair}')

    def _validate_entry_ms(self, entry_ms: int) -> None:
        if type(entry_ms) is not int or entry_ms <= 0 or entry_ms > MAX_EPOCH * 1000:
            raise ValueError('entry_ms must be positive int within epoch bounds')

    def _validate_payout_config(self, payout_total_config: Decimal | str) -> Decimal:
        if isinstance(payout_total_config, bool):
            raise ValueError('payout_total_config cannot be boolean')
        try:
            val = Decimal(str(payout_total_config))
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError('payout_total_config must be valid decimal string')
        if not val.is_finite() or val < STAKE or val > Decimal('100'):
            raise ValueError('payout_total_config must be finite Decimal >=1 <=100')
        return val

    def _validate_tie_policy(self, tie_policy: Optional[str]) -> str:
        if tie_policy is None:
            return 'loss'
        if type(tie_policy) is not str or tie_policy not in VALID_TIE_POLICIES:
            raise ValueError('tie_policy must be "loss", "unavailable", or "neutral"')
        return tie_policy

    def _validate_team_side(self, team_side: Optional[str]) -> Optional[str]:
        if team_side is None:
            return None
        if type(team_side) is not str or team_side not in ('CALL', 'PUT'):
            raise ValueError('team_side must be CALL, PUT, or None')
        return team_side

    def _validate_code_hash(self, code_hash: Optional[str]) -> Optional[str]:
        if code_hash is None:
            return None
        if type(code_hash) is not str or len(code_hash) != 40 or not all(c in '0123456789abcdef' for c in code_hash):
            raise ValueError('code_hash must be 40 lowercase hex')
        return code_hash

    def _validate_open_asof_ms(self, open_asof_ms: int, entry_ms: int) -> None:
        """Validate as_of_ms at open: positive, < entry_ms, and within final window."""
        if type(open_asof_ms) is not int or open_asof_ms <= 0:
            raise ValueError('open_asof_ms must be positive int')
        if open_asof_ms >= entry_ms:
            raise ValueError('open_asof_ms must be < entry_ms')
        if entry_ms - open_asof_ms > WATERMARK_MAX_AGE_MS:
            raise ValueError('open_asof_ms too old: entry_ms - open_asof_ms must be <= 60000')

    def _compute_event_id(self, pair: str, entry_ms: int) -> str:
        """Deterministic event ID from pair + exact entry_ms ONLY."""
        data = f'{pair}|{entry_ms}'.encode()
        return hashlib.sha256(data).hexdigest()[:32]

    def _check_watermark(self, pair: str, entry_ms: int) -> bool:
        """Check if entry_ms is allowed (greater than watermark)."""
        cur = self.conn.cursor()
        cur.row_factory = sqlite3.Row
        row = cur.execute(
            'SELECT max_entry_ms FROM forex_shadow_watermark WHERE pair = ?',
            (pair,)
        ).fetchone()
        if row is None:
            return True
        return entry_ms > row['max_entry_ms']

    def _update_watermark(self, pair: str, entry_ms: int) -> None:
        """Update watermark to new max entry_ms."""
        now = self._now_ms()
        cur = self.conn.cursor()
        cur.execute(
            '''INSERT INTO forex_shadow_watermark (pair, max_entry_ms, updated_ts)
               VALUES (?, ?, ?)
               ON CONFLICT(pair) DO UPDATE SET
                   max_entry_ms = excluded.max_entry_ms,
                   updated_ts = excluded.updated_ts
               WHERE excluded.max_entry_ms > forex_shadow_watermark.max_entry_ms''',
            (pair, entry_ms, now)
        )

    def _validate_candles(self, candles: list[dict], pair: str, entry_ms: int, expiry_ms: int, as_of_ms: int) -> dict:
        """Validate and select boundary-close candles. Returns dict {entry_ms: close, expiry_ms: close}."""
        if not isinstance(candles, list) or len(candles) > MAX_CANDLES:
            raise ValueError('candles must be list with <= 1024 items')

        selected = {}
        seen_boundary = set()

        for c in candles:
            if not isinstance(c, dict):
                raise ValueError('candle must be dict')
            symbol = c.get('symbol')
            open_epoch = c.get('epoch')
            # Ignore non-boundary candles first (by epoch)
            if type(open_epoch) is not int or open_epoch <= 0:
                continue
            close_epoch = open_epoch + 60
            close_ms = close_epoch * 1000
            if close_ms not in (entry_ms, expiry_ms):
                continue
            # Then check symbol at boundary
            if symbol != pair:
                raise ValueError('foreign symbol at selected boundary')
            if close_ms > as_of_ms:
                continue  # Ignore future-close candles
            if close_ms in seen_boundary:
                raise ValueError('duplicate candle epoch at boundary')
            seen_boundary.add(close_ms)
            close = c.get('close')
            if close is None:
                selected[close_ms] = None
                continue
            # Reject bool explicitly
            if isinstance(close, bool):
                raise ValueError('candle close must be valid decimal')
            try:
                close_dec = Decimal(str(close))
            except (InvalidOperation, ValueError, TypeError):
                raise ValueError('candle close must be valid decimal')
            if not close_dec.is_finite() or close_dec <= 0:
                raise ValueError('candle close must be finite positive')
            selected[close_ms] = close_dec

        return selected

    def _build_comparisons(self, signal_id: str, pair: str, entry_epoch: int, expiry_epoch: int, as_of_epoch: int,
                           team_side: Optional[str], team_reason: Optional[str],
                           payout_total_config: Decimal, tie_policy: str,
                           entry_close: Optional[Decimal], expiry_close: Optional[Decimal],
                           code_hash: Optional[str]) -> list[dict]:
        """Build comparisons array for payload."""
        settle_candles = []
        if entry_close is not None:
            settle_candles.append({
                'symbol': pair,
                'epoch': entry_epoch - 60,
                'close': str(entry_close),
            })
        if expiry_close is not None:
            settle_candles.append({
                'symbol': pair,
                'epoch': expiry_epoch - 60,
                'close': str(expiry_close),
            })

        comparisons = []

        if team_side is None:
            # TEAM unavailable
            team_result = {
                'identity': 'team',
                'seed': DEFAULT_SEED,
                'side': None,
                'entry_price': str(entry_close) if entry_close is not None else None,
                'exit_price': str(expiry_close) if expiry_close is not None else None,
                'payout_total': str(payout_total_config),
                'profit': None,
                'result': 'unavailable',
                'reason': team_reason or 'team_hold_no_quorum',
                'price_ref': None,
                'payout_ref': None,
                'kind': 'team',
                'profit_is_estimate': True,
                'tie_policy': tie_policy,
            }
            comparisons.append(team_result)
            plans = plan_baselines(signal_id, pair, entry_epoch, seed=DEFAULT_SEED)
            for kind, plan in (('always_call', plans[0]), ('seeded_coin', plans[1])):
                settled = settle_candle_shadow(
                    signal_id=signal_id, symbol=pair, entry_epoch=entry_epoch,
                    side=plan['side'], candles=settle_candles,
                    payout_total_config=payout_total_config, as_of_epoch=as_of_epoch,
                    tie_policy=tie_policy
                )
                comparisons.append({
                    'identity': kind,
                    'seed': plan['seed'],
                    'side': plan['side'],
                    'entry_price': settled['entry_price'],
                    'exit_price': settled['exit_price'],
                    'payout_total': settled['payout_total'],
                    'profit': settled['profit'],
                    'result': settled['result'],
                    'reason': settled['reason'],
                    'price_ref': settled.get('price_ref'),
                    'payout_ref': settled.get('payout_ref'),
                    'kind': kind,
                    'profit_is_estimate': True,
                    'tie_policy': tie_policy,
                })
        else:
            results = settle_candle_comparison(
                signal_id=signal_id, symbol=pair, entry_epoch=entry_epoch,
                team_side=team_side, candles=settle_candles,
                payout_total_config=payout_total_config, as_of_epoch=as_of_epoch,
                seed=DEFAULT_SEED, tie_policy=tie_policy
            )
            for kind in ('team', 'always_call', 'seeded_coin'):
                r = results[kind]
                comparisons.append({
                    'identity': kind,
                    'seed': r.get('seed', DEFAULT_SEED),
                    'side': r['side'],
                    'entry_price': r['entry_price'],
                    'exit_price': r['exit_price'],
                    'payout_total': r['payout_total'],
                    'profit': r['profit'],
                    'result': r['result'],
                    'reason': r['reason'],
                    'price_ref': r.get('price_ref'),
                    'payout_ref': r.get('payout_ref'),
                    'kind': kind,
                    'profit_is_estimate': True,
                    'tie_policy': tie_policy,
                })
        return comparisons

    # ============================================================
    # Public API
    # ============================================================

    def enqueue(self, *, signal_id: str, pair: str, entry_ms: int,
                team_side: Optional[str], team_reason: Optional[str],
                payout_total_config: Decimal | str,
                tie_policy: Optional[str] = None,
                code_hash: Optional[str] = None,
                open_asof_ms: int) -> bool:
        """Enqueue a new pending settlement.

        Returns True if enqueued, False if pair already has pending (busy).
        Validates all inputs. Atomic with transaction.
        """
        self._validate_not_in_transaction()

        self._validate_signal_id(signal_id)
        self._validate_pair(pair)
        self._validate_entry_ms(entry_ms)
        team_side = self._validate_team_side(team_side)
        if team_side is None and not team_reason:
            raise ValueError('team_reason required when team_side is None')
        if team_side is not None and team_reason:
            raise ValueError('team_reason only allowed when team_side is None')
        payout_val = self._validate_payout_config(payout_total_config)
        tie_policy = self._validate_tie_policy(tie_policy)
        code_hash = self._validate_code_hash(code_hash)
        self._validate_open_asof_ms(open_asof_ms, entry_ms)

        expiry_ms = entry_ms + DURATION_MS
        if expiry_ms > MAX_EPOCH * 1000:
            raise ValueError('expiry_ms exceeds max epoch bounds')

        # Check watermark: reject same or regressed entry across restart
        if not self._check_watermark(pair, entry_ms):
            return False  # Rejected by watermark

        # Atomic transaction: check busy + insert
        with self.conn:
            cur = self.conn.cursor()
            cur.row_factory = sqlite3.Row
            existing = cur.execute(
                'SELECT 1 FROM forex_shadow_pending WHERE pair = ? AND status = ?',
                (pair, 'pending')
            ).fetchone()
            if existing:
                return False  # Busy, no side effects

            now = self._now_ms()
            cur.execute(
                '''INSERT INTO forex_shadow_pending
                   (pair, signal_id, entry_ms, expiry_ms, team_side, team_reason,
                    payout_total_config, tie_policy, code_hash, open_asof_ms, last_asof_ms,
                    entry_price_str, status, created_ts)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 'pending', ?)''',
                (pair, signal_id, entry_ms, expiry_ms, team_side, team_reason,
                 str(payout_val), tie_policy, code_hash, open_asof_ms, open_asof_ms, now)
            )
        return True

    def pending(self) -> list[dict]:
        """Return all pending settlements as list of dicts."""
        cur = self.conn.cursor()
        cur.row_factory = sqlite3.Row
        rows = cur.execute(
            '''SELECT pair, signal_id, entry_ms, expiry_ms, team_side, team_reason,
                      payout_total_config, tie_policy, code_hash, open_asof_ms,
                      last_asof_ms, entry_price_str, status, created_ts
               FROM forex_shadow_pending
               WHERE status = 'pending'
               ORDER BY created_ts'''
        ).fetchall()
        return [dict(r) for r in rows]

    def advance(self, pair: str, as_of_ms: int, candles: list[dict]) -> None:
        """Advance a pending settlement with new candles and as_of_ms.

        Validates candles, updates entry_price_str on first sight.
        If as_of_ms >= expiry_ms: settles, moves to outbox, updates watermark.
        Atomic transaction with rollback on any error.
        """
        self._validate_not_in_transaction()
        self._validate_pair(pair)
        if type(as_of_ms) is not int or as_of_ms <= 0:
            raise ValueError('as_of_ms must be positive int')

        # Build everything FIRST, then single atomic write
        # Fetch pending (read-only, ok in transaction check)
        cur = self.conn.cursor()
        cur.row_factory = sqlite3.Row
        row = cur.execute(
            '''SELECT signal_id, entry_ms, expiry_ms, team_side, team_reason,
                      payout_total_config, tie_policy, code_hash, open_asof_ms,
                      last_asof_ms, entry_price_str, status
               FROM forex_shadow_pending
               WHERE pair = ? AND status = 'pending'
               LIMIT 1''',
            (pair,)
        ).fetchone()
        if row is None:
            return  # No pending for this pair

        signal_id = row['signal_id']
        entry_ms = row['entry_ms']
        expiry_ms = row['expiry_ms']
        team_side = row['team_side']
        team_reason = row['team_reason']
        payout_total_config = Decimal(row['payout_total_config'])
        tie_policy = row['tie_policy']
        code_hash = row['code_hash']
        open_asof_ms = row['open_asof_ms']
        last_asof_ms = row['last_asof_ms']
        entry_price_str = row['entry_price_str']

        # Monotonic as_of_ms per pending (against LAST advance)
        if as_of_ms < last_asof_ms:
            raise ValueError('as_of_ms must be >= last advance as_of_ms')

        # Validate and select candles
        selected = self._validate_candles(candles, pair, entry_ms, expiry_ms, as_of_ms)

        # Snapshot entry_price on first sight, reject conflicting revisions (numeric compare)
        entry_close = selected.get(entry_ms)
        if entry_close is not None:
            if entry_price_str is not None:
                # Compare numerically, not string
                if Decimal(entry_price_str) != entry_close:
                    raise ValueError('conflicting entry candle close for same boundary')
            entry_price_str = str(entry_close)
        else:
            # No new entry candle in this advance; use persisted snapshot if available
            if entry_price_str is not None:
                try:
                    entry_close = Decimal(entry_price_str)
                except (InvalidOperation, ValueError, TypeError):
                    pass  # Leave entry_close as None

        # Check if horizon reached
        horizon_reached = as_of_ms >= expiry_ms

        # Build comparisons if horizon reached
        comparisons = None
        payload = None
        event_id = None
        status = None

        if horizon_reached:
            expiry_close = selected.get(expiry_ms)

            entry_epoch = entry_ms // 1000
            expiry_epoch = expiry_ms // 1000
            as_of_epoch = as_of_ms // 1000

            # Exact minute alignment check for ALL comparisons
            if entry_ms % 60000 != 0:
                # Off-minute: all comparisons unavailable
                comparisons = []
                plans = plan_baselines(signal_id, pair, entry_epoch, seed=DEFAULT_SEED)
                for kind, plan in (('team', {'side': team_side, 'kind': 'team', 'seed': DEFAULT_SEED}),
                                   ('always_call', plans[0]), ('seeded_coin', plans[1])):
                    comparisons.append({
                        'identity': kind,
                        'seed': plan['seed'] if kind != 'team' else DEFAULT_SEED,
                        'side': plan['side'] if kind != 'team' else None,
                        'entry_price': None,
                        'exit_price': None,
                        'payout_total': str(payout_total_config),
                        'profit': None,
                        'result': 'unavailable',
                        'reason': 'boundary_not_on_candle_close',
                        'price_ref': None,
                        'payout_ref': None,
                        'kind': kind,
                        'profit_is_estimate': True,
                        'tie_policy': tie_policy,
                    })
            else:
                comparisons = self._build_comparisons(
                    signal_id, pair, entry_epoch, expiry_epoch, as_of_epoch,
                    team_side, team_reason, payout_total_config, tie_policy,
                    entry_close, expiry_close, code_hash
                )

            # Build outbox payload
            payload = {
                'schema_version': 1,
                'record_type': 'candle_settlement',
                'signal_id': signal_id,
                'pair': pair,
                'entry_ms': entry_ms,
                'entry_epoch': entry_epoch,
                'expiry_ms': expiry_ms,
                'expiry_epoch': expiry_epoch,
                'code_hash': code_hash,
                'mode': 'hypothetical',
                'source': 'closed_candle_proxy',
                'execution_allowed': False,
                'hypothetical': True,
                'duration_s': SCOPE_DURATION,
                'stake': '1',
                'currency': 'USD',
                'environment': 'demo',
                'payout_source': 'config',
                'payout_is_live': False,
                'profit_is_estimate': True,
                'real_payout_filter_active': False,
                'filter_mode': 'configured',
                'tie_policy': tie_policy,
                'event_id': self._compute_event_id(pair, entry_ms),
                'comparisons': comparisons,
            }

            event_id = payload['event_id']
            has_missing = any(c['result'] == 'unavailable' and c['reason'] in ('missing_entry_candle', 'missing_expiry_candle', 'boundary_not_on_candle_close') for c in comparisons)
            status = 'unavailable' if has_missing else 'settled'

        # Single atomic transaction
        with self.conn:
            cur = self.conn.cursor()
            if horizon_reached:
                # DELETE pending row (not UPDATE status)
                cur.execute('DELETE FROM forex_shadow_pending WHERE pair = ?', (pair,))
                self._update_watermark(pair, entry_ms)
                cur.execute(
                    '''INSERT INTO forex_shadow_outbox (event_id, pair, signal_id, entry_ms, payload, delivered, created_ts)
                       VALUES (?, ?, ?, ?, ?, 0, ?)''',
                    (event_id, pair, signal_id, entry_ms, json.dumps(payload, allow_nan=False), self._now_ms())
                )
            else:
                # Update entry_price_str and last_asof_ms
                cur.execute(
                    'UPDATE forex_shadow_pending SET entry_price_str = ?, last_asof_ms = ? WHERE pair = ?',
                    (entry_price_str, as_of_ms, pair)
                )

    def outbox(self, limit: int = 100) -> list[dict]:
        """Return undelivered outbox events as list of dicts with parsed payload. Bounded query."""
        if type(limit) is not int or limit <= 0:
            limit = 100
        if limit > MAX_OUTBOX_LIMIT:
            limit = MAX_OUTBOX_LIMIT
        cur = self.conn.cursor()
        cur.row_factory = sqlite3.Row
        rows = cur.execute(
            '''SELECT event_id, pair, signal_id, entry_ms, payload, created_ts
               FROM forex_shadow_outbox
               WHERE delivered = 0
               ORDER BY created_ts
               LIMIT ?''',
            (limit,)
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d['payload'] = json.loads(d['payload'])
            result.append(d)
        return result

    def acknowledge(self, event_id: str) -> None:
        """Mark outbox event as delivered. Atomic transaction."""
        self._validate_not_in_transaction()
        if type(event_id) is not str or not event_id:
            raise ValueError('event_id required')
        with self.conn:
            self.conn.execute(
                'UPDATE forex_shadow_outbox SET delivered = 1 WHERE event_id = ?',
                (event_id,)
            )
