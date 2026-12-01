"""Tests for forex_shadow_queue: durable pending settlement queue."""
from decimal import Decimal
import json
import sqlite3
import pytest
from engine.jobs.forex_shadow_queue import ForexShadowQueue

PAIRS = ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')
DURATION_MS = 900_000
SIGNAL = 'sig-123'
# Minute-aligned: 1700000880000 // 1000 = 1700000880, % 60 = 0
ENTRY_MS = 1_700_000_880_000
EXPIRY_MS = ENTRY_MS + DURATION_MS
OPEN_ASOF_MS = ENTRY_MS - 30_000  # within 60s window


def _make_candle(pair: str, open_epoch: int, close_price: str) -> dict:
    return {'symbol': pair, 'epoch': open_epoch, 'close': close_price}


def _candles_for(pair: str, entry_close: str, expiry_close: str) -> list[dict]:
    """Candles with exact boundary matches for entry and expiry."""
    return [
        _make_candle(pair, ENTRY_MS // 1000 - 60, entry_close),   # open at entry-60, close at entry
        _make_candle(pair, EXPIRY_MS // 1000 - 60, expiry_close), # open at expiry-60, close at expiry
    ]


@pytest.fixture
def db_conn():
    """Create a fresh in-memory SQLite connection for each test."""
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


@pytest.fixture
def queue(db_conn):
    """Create a ForexShadowQueue instance."""
    return ForexShadowQueue(db_conn)


class TestEnqueue:
    def test_enqueue_basic(self, queue):
        """Basic enqueue with all valid params."""
        ok = queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            tie_policy='loss',
            code_hash='a' * 40,
            open_asof_ms=OPEN_ASOF_MS
        )
        assert ok is True
        pending = queue.pending()
        assert len(pending) == 1
        p = pending[0]
        assert p['pair'] == 'frxEURUSD'
        assert p['signal_id'] == SIGNAL
        assert p['entry_ms'] == ENTRY_MS
        assert p['expiry_ms'] == EXPIRY_MS
        assert p['team_side'] == 'CALL'
        assert p['team_reason'] is None
        assert p['payout_total_config'] == '1.85'
        assert p['tie_policy'] == 'loss'
        assert p['code_hash'] == 'a' * 40
        assert p['open_asof_ms'] == OPEN_ASOF_MS
        assert p['last_asof_ms'] == OPEN_ASOF_MS
        assert p['status'] == 'pending'

    def test_enqueue_team_none_requires_reason(self, queue):
        """team_side=None requires team_reason."""
        with pytest.raises(ValueError, match='team_reason required'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side=None, team_reason=None,
                payout_total_config=Decimal('1.85'),
                open_asof_ms=OPEN_ASOF_MS
            )

    def test_enqueue_team_with_reason_invalid(self, queue):
        """team_reason not allowed when team_side is CALL/PUT."""
        with pytest.raises(ValueError, match='team_reason only allowed when team_side is None'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason='some reason',
                payout_total_config=Decimal('1.85'),
                open_asof_ms=OPEN_ASOF_MS
            )

    def test_enqueue_invalid_pair(self, queue):
        """Invalid pair rejected."""
        with pytest.raises(ValueError, match='invalid pair'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxINVALID', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('1.85'),
                open_asof_ms=OPEN_ASOF_MS
            )

    def test_enqueue_invalid_signal_id(self, queue):
        """Invalid signal_id rejected."""
        with pytest.raises(ValueError, match='signal_id must be 1-96'):
            queue.enqueue(
                signal_id='', pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('1.85'),
                open_asof_ms=OPEN_ASOF_MS
            )

    def test_enqueue_invalid_payout(self, queue):
        """Invalid payout rejected."""
        with pytest.raises(ValueError, match='payout_total_config must be finite'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('0.5'),
                open_asof_ms=OPEN_ASOF_MS
            )
        with pytest.raises(ValueError, match='payout_total_config must be finite'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('101'),
                open_asof_ms=OPEN_ASOF_MS
            )
        with pytest.raises(ValueError, match='boolean'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason=None,
                payout_total_config=True,
                open_asof_ms=OPEN_ASOF_MS
            )

    def test_enqueue_invalid_tie_policy(self, queue):
        """Invalid tie_policy rejected."""
        with pytest.raises(ValueError, match='tie_policy must be'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('1.85'),
                tie_policy='invalid',
                open_asof_ms=OPEN_ASOF_MS
            )

    def test_enqueue_invalid_code_hash(self, queue):
        """Invalid code_hash rejected."""
        with pytest.raises(ValueError, match='code_hash must be 40 lowercase hex'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('1.85'),
                code_hash='zzzz',  # invalid hex
                open_asof_ms=OPEN_ASOF_MS
            )

    def test_enqueue_open_asof_validation(self, queue):
        """open_asof_ms must be < entry_ms and within 60s window."""
        # open_asof >= entry_ms
        with pytest.raises(ValueError, match='open_asof_ms must be < entry_ms'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('1.85'),
                open_asof_ms=ENTRY_MS
            )
        # open_asof too old (>60s)
        with pytest.raises(ValueError, match='too old'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('1.85'),
                open_asof_ms=ENTRY_MS - 70_000
            )
        # open_asof negative
        with pytest.raises(ValueError, match='positive int'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('1.85'),
                open_asof_ms=-1
            )

    def test_enqueue_max_one_pending_per_pair(self, queue):
        """Second enqueue for same pair returns False (busy)."""
        ok1 = queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        assert ok1 is True

        ok2 = queue.enqueue(
            signal_id='sig-456', pair='frxEURUSD', entry_ms=ENTRY_MS + 1000,
            team_side='PUT', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS + 1000
        )
        assert ok2 is False
        pending = queue.pending()
        assert len(pending) == 1
        assert pending[0]['signal_id'] == SIGNAL  # Original unchanged

    def test_enqueue_all_three_pairs_concurrent(self, queue):
        """All three pairs can have concurrent pending."""
        for i, pair in enumerate(PAIRS):
            ok = queue.enqueue(
                signal_id=f'sig-{i}', pair=pair, entry_ms=ENTRY_MS + i * 1000,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('1.85'),
                open_asof_ms=OPEN_ASOF_MS + i * 1000
            )
            assert ok is True
        pending = queue.pending()
        assert len(pending) == 3

    def test_enqueue_watermark_rejects_same_entry_after_restart(self, db_conn):
        """Same entry_ms rejected by watermark after reopen."""
        queue1 = ForexShadowQueue(db_conn)
        ok = queue1.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        assert ok is True

        # Simulate settle to set watermark
        queue1.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))

        # New connection (restart)
        queue2 = ForexShadowQueue(db_conn)
        ok = queue2.enqueue(
            signal_id='sig-new', pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        assert ok is False  # Rejected by watermark

    def test_enqueue_watermark_allows_newer_after_close(self, db_conn):
        """Newer entry_ms allowed after previous settled."""
        queue1 = ForexShadowQueue(db_conn)
        ok = queue1.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        assert ok is True
        queue1.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))

        queue2 = ForexShadowQueue(db_conn)
        ok = queue2.enqueue(
            signal_id='sig-new', pair='frxEURUSD', entry_ms=ENTRY_MS + 10_000,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS + 10_000
        )
        assert ok is True  # Newer entry allowed


class TestAdvance:
    def test_advance_before_horizon_pending(self, queue):
        """Before horizon: stays pending, no outbox."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        # Advance with as_of before expiry
        queue.advance('frxEURUSD', EXPIRY_MS - 1000, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        pending = queue.pending()
        assert len(pending) == 1
        assert pending[0]['status'] == 'pending'
        assert queue.outbox() == []

    def test_advance_at_horizon_settles(self, queue):
        """At horizon: settles, creates outbox, updates watermark."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        pending = queue.pending()
        assert len(pending) == 0  # Moved to settled (deleted)
        outbox = queue.outbox()
        assert len(outbox) == 1
        event = outbox[0]
        assert event['pair'] == 'frxEURUSD'
        assert event['signal_id'] == SIGNAL
        assert event['entry_ms'] == ENTRY_MS
        payload = event['payload']
        assert payload['schema_version'] == 1
        assert payload['record_type'] == 'candle_settlement'
        assert len(payload['comparisons']) == 3
        kinds = {c['identity'] for c in payload['comparisons']}
        assert kinds == {'team', 'always_call', 'seeded_coin'}

    def test_advance_team_side_none_unavailable(self, queue):
        """team_side=None -> team result unavailable, baselines still measured."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side=None, team_reason='no_quorum',
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue.outbox()
        payload = outbox[0]['payload']
        team = next(c for c in payload['comparisons'] if c['identity'] == 'team')
        assert team['result'] == 'unavailable'
        assert team['reason'] == 'no_quorum'
        assert team['side'] is None
        assert team['profit'] is None
        # Baselines still have results
        for c in payload['comparisons']:
            if c['identity'] in ('always_call', 'seeded_coin'):
                assert c['result'] in ('win', 'loss')

    def test_advance_missing_entry_candle_unavailable(self, queue):
        """Missing entry candle -> unavailable."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        # Only expiry candle
        candles = [_make_candle('frxEURUSD', EXPIRY_MS // 1000 - 60, '1.10010')]
        queue.advance('frxEURUSD', EXPIRY_MS, candles)
        outbox = queue.outbox()
        payload = outbox[0]['payload']
        for c in payload['comparisons']:
            assert c['result'] == 'unavailable'
            assert c['reason'] == 'missing_entry_candle'

    def test_advance_missing_expiry_candle_unavailable(self, queue):
        """Missing expiry candle -> unavailable."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        # Only entry candle
        candles = [_make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000')]
        queue.advance('frxEURUSD', EXPIRY_MS, candles)
        outbox = queue.outbox()
        payload = outbox[0]['payload']
        for c in payload['comparisons']:
            assert c['result'] == 'unavailable'
            assert c['reason'] == 'missing_expiry_candle'

    def test_advance_off_minute_entry_unavailable(self, queue):
        """Entry not minute-aligned -> unavailable."""
        off_minute_ms = ENTRY_MS + 30_000  # 30 seconds off
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=off_minute_ms,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', off_minute_ms + DURATION_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue.outbox()
        payload = outbox[0]['payload']
        for c in payload['comparisons']:
            assert c['result'] == 'unavailable'
            assert c['reason'] == 'boundary_not_on_candle_close'

    def test_advance_future_candle_ignored(self, queue):
        """Candles with close > as_of_ms are ignored."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        # Add a future-close candle (close after as_of)
        candles = _candles_for('frxEURUSD', '1.10000', '1.10010')
        candles.append(_make_candle('frxEURUSD', EXPIRY_MS // 1000 + 100, '1.10020'))  # Future open
        queue.advance('frxEURUSD', EXPIRY_MS, candles)
        outbox = queue.outbox()
        payload = outbox[0]['payload']
        # Should still settle correctly using valid candles
        for c in payload['comparisons']:
            assert c['result'] == ('win' if c['side'] == 'CALL' else 'loss')

    def test_advance_foreign_symbol_at_boundary_raises(self, queue):
        """Foreign symbol at selected boundary -> ValueError."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        candles = [
            _make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000'),
            _make_candle('frxGBPUSD', ENTRY_MS // 1000 - 60, '1.20000'),  # Foreign at boundary
            _make_candle('frxEURUSD', EXPIRY_MS // 1000 - 60, '1.10010'),
        ]
        with pytest.raises(ValueError, match='foreign symbol at selected boundary'):
            queue.advance('frxEURUSD', EXPIRY_MS, candles)

    def test_advance_duplicate_boundary_rejected(self, queue):
        """Duplicate boundary epoch -> ValueError."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        candles = [
            _make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000'),
            _make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000'),  # Duplicate
            _make_candle('frxEURUSD', EXPIRY_MS // 1000 - 60, '1.10010'),
        ]
        with pytest.raises(ValueError, match='duplicate candle epoch'):
            queue.advance('frxEURUSD', EXPIRY_MS, candles)

    def test_advance_conflicting_entry_candle_rejected(self, queue):
        """Conflicting entry candle close -> ValueError."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        # First advance with one entry price
        queue.advance('frxEURUSD', EXPIRY_MS - 1000, [_make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000')])
        # Second advance with conflicting entry price
        with pytest.raises(ValueError, match='conflicting entry candle close'):
            queue.advance('frxEURUSD', EXPIRY_MS, [
                _make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10005'),  # Different!
                _make_candle('frxEURUSD', EXPIRY_MS // 1000 - 60, '1.10010'),
            ])

    def test_advance_numerically_equal_entry_ok(self, queue):
        """Numerically equal entry price (1.10000 vs 1.100) accepted."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        # First advance with '1.10000'
        queue.advance('frxEURUSD', EXPIRY_MS - 1000, [_make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000')])
        # Second advance with '1.100' (numerically equal)
        queue.advance('frxEURUSD', EXPIRY_MS, [
            _make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.100'),
            _make_candle('frxEURUSD', EXPIRY_MS // 1000 - 60, '1.10010'),
        ])
        outbox = queue.outbox()
        assert len(outbox) == 1

    def test_advance_nan_inf_close_rejected(self, queue):
        """NaN/Inf/negative close -> ValueError."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        candles = [
            {'symbol': 'frxEURUSD', 'epoch': ENTRY_MS // 1000 - 60, 'close': 'nan'},
            _make_candle('frxEURUSD', EXPIRY_MS // 1000 - 60, '1.10010'),
        ]
        with pytest.raises(ValueError, match='candle close must be finite positive'):
            queue.advance('frxEURUSD', EXPIRY_MS, candles)

    def test_advance_bool_close_rejected(self, queue):
        """Boolean close -> ValueError."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        candles = [
            {'symbol': 'frxEURUSD', 'epoch': ENTRY_MS // 1000 - 60, 'close': True},
            _make_candle('frxEURUSD', EXPIRY_MS // 1000 - 60, '1.10010'),
        ]
        with pytest.raises(ValueError, match='candle close must be valid decimal'):
            queue.advance('frxEURUSD', EXPIRY_MS, candles)

    def test_advance_asof_monotonic(self, queue):
        """as_of_ms must be monotonic per pending (against LAST advance)."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', OPEN_ASOF_MS + 1000, [])
        with pytest.raises(ValueError, match='as_of_ms must be >='):
            queue.advance('frxEURUSD', OPEN_ASOF_MS - 1000, [])

    def test_advance_no_pending_returns_quietly(self, queue):
        """Advance on pair with no pending returns quietly."""
        queue.advance('frxEURUSD', EXPIRY_MS, [])  # No error


class TestOutbox:
    def test_outbox_returns_parsed_payload(self, queue):
        """Outbox returns list of dicts with parsed JSON payload."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue.outbox()
        assert len(outbox) == 1
        event = outbox[0]
        assert 'payload' in event
        assert isinstance(event['payload'], dict)
        assert event['payload']['schema_version'] == 1

    def test_acknowledge_marks_delivered(self, queue):
        """Acknowledge marks event as delivered."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue.outbox()
        event_id = outbox[0]['event_id']
        queue.acknowledge(event_id)
        assert queue.outbox() == []  # No more undelivered

    def test_acknowledge_invalid_event_id(self, queue):
        """Invalid event_id rejected."""
        with pytest.raises(ValueError, match='event_id required'):
            queue.acknowledge('')
        with pytest.raises(ValueError, match='event_id required'):
            queue.acknowledge(None)

    def test_outbox_retained_after_acknowledge(self, db_conn):
        """Outbox history retained after acknowledge (delivered=1)."""
        queue1 = ForexShadowQueue(db_conn)
        queue1.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue1.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue1.outbox()
        event_id = outbox[0]['event_id']
        queue1.acknowledge(event_id)

        # New connection - check history retained
        queue2 = ForexShadowQueue(db_conn)
        rows = db_conn.execute('SELECT * FROM forex_shadow_outbox WHERE event_id = ?', (event_id,)).fetchall()
        assert len(rows) == 1
        assert rows[0]['delivered'] == 1

    def test_outbox_limit_bounded(self, queue):
        """Outbox query respects limit parameter."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        # Default limit 100
        outbox = queue.outbox()
        assert len(outbox) == 1
        # Explicit limit
        outbox = queue.outbox(limit=1)
        assert len(outbox) == 1


class TestTiePolicy:
    @pytest.mark.parametrize('tie_policy,expected_result,expected_profit', [
        (None, 'loss', '-1'),          # default -> loss
        ('loss', 'loss', '-1'),
        ('neutral', 'neutral', '0'),
        ('unavailable', 'unavailable', None),
    ])
    def test_tie_policy_matrix(self, queue, tie_policy, expected_result, expected_profit):
        """All tie policies work for both CALL and PUT."""
        for side in ('CALL', 'PUT'):
            q = ForexShadowQueue(sqlite3.connect(':memory:'))
            q.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side=side, team_reason=None,
                payout_total_config=Decimal('1.85'),
                tie_policy=tie_policy,
                open_asof_ms=OPEN_ASOF_MS
            )
            # Tie candles
            q.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10000'))
            outbox = q.outbox()
            payload = outbox[0]['payload']
            team = next(c for c in payload['comparisons'] if c['identity'] == 'team')
            assert team['result'] == expected_result, f"side={side} policy={tie_policy}"
            assert team['profit'] == expected_profit, f"side={side} policy={tie_policy}"


class TestBaselineDirections:
    def test_always_call_always_call(self, queue):
        """always_call identity always has side CALL."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='PUT', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue.outbox()
        payload = outbox[0]['payload']
        ac = next(c for c in payload['comparisons'] if c['identity'] == 'always_call')
        assert ac['side'] == 'CALL'

    def test_seeded_coin_deterministic(self, queue):
        """seeded_coin deterministic per signal+pair+entry+seed."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue.outbox()
        payload = outbox[0]['payload']
        sc = next(c for c in payload['comparisons'] if c['identity'] == 'seeded_coin')
        assert sc['seed'] == 19
        assert sc['side'] in ('CALL', 'PUT')


class TestRestartRecovery:
    def test_pending_reconstructed_on_reopen(self, db_conn):
        """Pending queue reconstructed from DB on reopen."""
        queue1 = ForexShadowQueue(db_conn)
        queue1.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue1.enqueue(
            signal_id='sig-2', pair='frxGBPUSD', entry_ms=ENTRY_MS + 1000,
            team_side='PUT', team_reason=None,
            payout_total_config=Decimal('1.75'),
            open_asof_ms=OPEN_ASOF_MS + 1000
        )

        queue2 = ForexShadowQueue(db_conn)
        pending = queue2.pending()
        assert len(pending) == 2
        pairs = {p['pair'] for p in pending}
        assert pairs == {'frxEURUSD', 'frxGBPUSD'}

    def test_watermark_persists_on_reopen(self, db_conn):
        """Watermark persists across reopen."""
        queue1 = ForexShadowQueue(db_conn)
        queue1.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue1.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))

        queue2 = ForexShadowQueue(db_conn)
        # Watermark should block same entry_ms
        ok = queue2.enqueue(
            signal_id='sig-new', pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        assert ok is False

    def test_outbox_persists_on_reopen(self, db_conn):
        """Outbox persists across reopen."""
        queue1 = ForexShadowQueue(db_conn)
        queue1.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue1.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))

        queue2 = ForexShadowQueue(db_conn)
        outbox = queue2.outbox()
        assert len(outbox) == 1
        assert outbox[0]['signal_id'] == SIGNAL

    def test_acknowledge_persists_on_reopen(self, db_conn):
        """Acknowledge persists across reopen."""
        queue1 = ForexShadowQueue(db_conn)
        queue1.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue1.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue1.outbox()
        event_id = outbox[0]['event_id']
        queue1.acknowledge(event_id)

        queue2 = ForexShadowQueue(db_conn)
        assert queue2.outbox() == []


class TestTransactionContract:
    def test_enqueue_requires_no_transaction(self, db_conn):
        """enqueue raises if caller in transaction."""
        queue = ForexShadowQueue(db_conn)
        db_conn.execute('BEGIN')
        try:
            with pytest.raises(RuntimeError, match='caller must not be in transaction'):
                queue.enqueue(
                    signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                    team_side='CALL', team_reason=None,
                    payout_total_config=Decimal('1.85'),
                    open_asof_ms=OPEN_ASOF_MS
                )
        finally:
            db_conn.rollback()

    def test_advance_requires_no_transaction(self, db_conn):
        """advance raises if caller in transaction."""
        queue = ForexShadowQueue(db_conn)
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        db_conn.execute('BEGIN')
        try:
            with pytest.raises(RuntimeError, match='caller must not be in transaction'):
                queue.advance('frxEURUSD', EXPIRY_MS, [])
        finally:
            db_conn.rollback()

    def test_acknowledge_requires_no_transaction(self, db_conn):
        """acknowledge raises if caller in transaction."""
        queue = ForexShadowQueue(db_conn)
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox =queue.outbox()
        event_id = outbox[0]['event_id']
        db_conn.execute('BEGIN')
        try:
            with pytest.raises(RuntimeError, match='caller must not be in transaction'):
                queue.acknowledge(event_id)
        finally:
            db_conn.rollback()

    def test_pending_outbox_no_transaction_required(self, db_conn):
        """pending() and outbox() work in transaction."""
        queue = ForexShadowQueue(db_conn)
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        db_conn.execute('BEGIN')
        try:
            pending = queue.pending()
            assert len(pending) == 1
            # outbox empty before settle
            assert queue.outbox() == []
        finally:
            db_conn.rollback()


class TestCandleValidation:
    def test_candle_limit_1024(self, queue):
        """Candle list limited to 1024 items."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        candles = [_make_candle('frxEURUSD', ENTRY_MS // 1000 - 60 + i, '1.10000') for i in range(1025)]
        with pytest.raises(ValueError, match='candles must be list with <= 1024 items'):
            queue.advance('frxEURUSD', EXPIRY_MS, candles)

    def test_candle_not_dict_rejected(self, queue):
        """Non-dict candle -> ValueError."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        candles = [_make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000'), 'not a dict']
        with pytest.raises(ValueError, match='candle must be dict'):
            queue.advance('frxEURUSD', EXPIRY_MS, candles)

    def test_candle_invalid_epoch_skipped(self, queue):
        """Candle with invalid epoch skipped silently."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        candles = [
            _make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000'),
            {'symbol': 'frxEURUSD', 'epoch': 'not-int', 'close': '1.10010'},
            _make_candle('frxEURUSD', EXPIRY_MS // 1000 - 60, '1.10010'),
        ]
        queue.advance('frxEURUSD', EXPIRY_MS, candles)
        outbox = queue.outbox()
        assert len(outbox) == 1


class TestPayloadSchema:
    def test_outbox_payload_has_required_fields(self, queue):
        """Outbox payload has all required schema fields."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            tie_policy='loss',
            code_hash='a' * 40,
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue.outbox()
        payload = outbox[0]['payload']
        required = [
            'schema_version', 'record_type', 'signal_id', 'pair', 'entry_ms',
            'entry_epoch', 'expiry_ms', 'expiry_epoch', 'code_hash', 'mode',
            'source', 'execution_allowed', 'hypothetical', 'duration_s',
            'stake', 'currency', 'environment', 'payout_source',
            'payout_is_live', 'profit_is_estimate', 'real_payout_filter_active',
            'filter_mode', 'tie_policy', 'event_id', 'comparisons'
        ]
        for field in required:
            assert field in payload, f'missing {field}'
        assert payload['schema_version'] == 1
        assert payload['record_type'] == 'candle_settlement'
        assert payload['mode'] == 'hypothetical'
        assert payload['source'] == 'closed_candle_proxy'
        assert payload['execution_allowed'] is False
        assert payload['hypothetical'] is True
        assert payload['duration_s'] == 900
        assert payload['stake'] == '1'
        assert payload['currency'] == 'USD'
        assert payload['environment'] == 'demo'
        assert payload['payout_source'] == 'config'
        assert payload['payout_is_live'] is False
        assert payload['profit_is_estimate'] is True
        assert payload['real_payout_filter_active'] is False
        assert payload['tie_policy'] == 'loss'
        assert 'event_id' in payload

    def test_comparison_has_required_fields(self, queue):
        """Each comparison has required fields."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue.outbox()
        payload = outbox[0]['payload']
        for c in payload['comparisons']:
            for field in ['identity', 'seed', 'side', 'entry_price', 'exit_price',
                          'payout_total', 'profit', 'result', 'reason',
                          'price_ref', 'payout_ref', 'kind', 'profit_is_estimate', 'tie_policy']:
                assert field in c, f'missing {field} in {c["identity"]}'

    def test_json_serializable_no_nan(self, queue):
        """Payload is JSON serializable with allow_nan=False."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue.outbox()
        json.dumps(outbox[0]['payload'], allow_nan=False)


class TestAtomicityAndCrash:
    def test_advance_atomic_rollback_on_error(self, db_conn):
        """If advance fails after partial work, nothing is committed."""
        queue = ForexShadowQueue(db_conn)
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        # First advance to capture entry
        queue.advance('frxEURUSD', EXPIRY_MS - 1000, [_make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000')])

        # Second advance with conflicting entry price (should fail)
        with pytest.raises(ValueError, match='conflicting entry candle close'):
            queue.advance('frxEURUSD', EXPIRY_MS, [
                _make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10005'),
                _make_candle('frxEURUSD', EXPIRY_MS // 1000 - 60, '1.10010'),
            ])

        # Pending should still exist with original entry_price
        pending = queue.pending()
        assert len(pending) == 1
        assert pending[0]['entry_price_str'] == '1.10000'
        # Outbox should be empty
        assert queue.outbox() == []

    def test_advance_atomic_settle_all_or_nothing(self, db_conn):
        """Settle is atomic: pending deleted, watermark set, outbox inserted all or nothing."""
        queue = ForexShadowQueue(db_conn)
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))

        # Verify all three happened
        pending = queue.pending()
        assert len(pending) == 0

        # Watermark set
        row = db_conn.execute('SELECT max_entry_ms FROM forex_shadow_watermark WHERE pair = ?', ('frxEURUSD',)).fetchone()
        assert row[0] == ENTRY_MS

        # Outbox has event
        outbox = queue.outbox()
        assert len(outbox) == 1

    def test_outbox_persists_after_ack_restart(self, db_conn):
        """Outbox event available after restart before acknowledge."""
        queue1 = ForexShadowQueue(db_conn)
        queue1.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue1.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))
        outbox = queue1.outbox()
        event_id = outbox[0]['event_id']

        # Restart WITHOUT acknowledge
        queue2 = ForexShadowQueue(db_conn)
        outbox2 = queue2.outbox()
        assert len(outbox2) == 1
        assert outbox2[0]['event_id'] == event_id


class TestEntrySnapshotUsage:
    def test_entry_captured_first_then_expiry_only_advance(self, queue):
        """Entry captured on first advance, then expiry-only advance uses snapshot."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        # First advance: only entry candle
        queue.advance('frxEURUSD', EXPIRY_MS - 1000, [_make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000')])

        # Second advance: only expiry candle, entry snapshot should be used
        queue.advance('frxEURUSD', EXPIRY_MS, [_make_candle('frxEURUSD', EXPIRY_MS // 1000 - 60, '1.10010')])

        outbox = queue.outbox()
        payload = outbox[0]['payload']
        for c in payload['comparisons']:
            assert c['entry_price'] == '1.10000'
            assert c['exit_price'] == '1.10010'

    def test_all_three_identities_same_prices(self, queue):
        """Team, always_call, seeded_coin all use same entry/exit prices."""
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))

        outbox = queue.outbox()
        payload = outbox[0]['payload']
        entry_prices = {c['entry_price'] for c in payload['comparisons']}
        exit_prices = {c['exit_price'] for c in payload['comparisons']}
        assert len(entry_prices) == 1
        assert len(exit_prices) == 1
        assert '1.10000' in entry_prices
        assert '1.10010' in exit_prices


class TestMinuteAlignment:
    def test_minute_plus_500ms_entry_unavailable(self, queue):
        """Entry at minute+500ms (not minute-aligned) -> all unavailable."""
        ms = 1_700_000_880_500  # minute + 500ms
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ms,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=ms - 30_000
        )
        queue.advance('frxEURUSD', ms + DURATION_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))

        outbox = queue.outbox()
        payload = outbox[0]['payload']
        for c in payload['comparisons']:
            assert c['result'] == 'unavailable'
            assert c['reason'] == 'boundary_not_on_candle_close'

    def test_epoch_plus_30s_entry_unavailable(self, queue):
        """Entry at epoch+30s -> all unavailable."""
        ms = ENTRY_MS + 30_000
        queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ms,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=ms - 30_000
        )
        queue.advance('frxEURUSD', ms + DURATION_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))

        outbox = queue.outbox()
        payload = outbox[0]['payload']
        for c in payload['comparisons']:
            assert c['result'] == 'unavailable'
            assert c['reason'] == 'boundary_not_on_candle_close'

    def test_production_entry_not_aligned_in_code(self):
        """Verify production code doesn't floor entry_ms to minute."""
        from engine.jobs.forex_shadow_queue import ForexShadowQueue
        import sqlite3
        conn = sqlite3.connect(':memory:')
        queue = ForexShadowQueue(conn)
        # The code should use entry_ms as-is, not floor it
        # This is verified by the above tests


class TestMaxBounds:
    def test_max_3_pending(self, queue):
        """Max 3 pending (one per pair)."""
        for i, pair in enumerate(PAIRS):
            ok = queue.enqueue(
                signal_id=f'sig-{i}', pair=pair, entry_ms=ENTRY_MS + i * 1000,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('1.85'),
                open_asof_ms=OPEN_ASOF_MS + i * 1000
            )
            assert ok is True
        pending = queue.pending()
        assert len(pending) == 3

    def test_watermark_max_3(self, db_conn):
        """Max 3 watermarks (one per pair)."""
        queue1 = ForexShadowQueue(db_conn)
        for i, pair in enumerate(PAIRS):
            ok = queue1.enqueue(
                signal_id=f'sig-{i}', pair=pair, entry_ms=ENTRY_MS + i * 1000,
                team_side='CALL', team_reason=None,
                payout_total_config=Decimal('1.85'),
                open_asof_ms=OPEN_ASOF_MS + i * 1000
            )
            assert ok is True
            queue1.advance(pair, ENTRY_MS + i * 1000 + DURATION_MS, _candles_for(pair, '1.10000', '1.10010'))

        # Check all 3 watermarks
        rows = db_conn.execute('SELECT pair, max_entry_ms FROM forex_shadow_watermark').fetchall()
        assert len(rows) == 3


class TestTeamReasonType:
    def test_team_reason_nonempty_string(self, queue):
        """team_reason must be non-empty string when team_side=None."""
        with pytest.raises(ValueError, match='team_reason required'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side=None, team_reason='',
                payout_total_config=Decimal('1.85'),
                open_asof_ms=OPEN_ASOF_MS
            )
        # Valid non-empty
        ok = queue.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side=None, team_reason='no_quorum',
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        assert ok is True

    def test_team_known_reason_none(self, queue):
        """When team_side is known, team_reason must be None."""
        with pytest.raises(ValueError, match='team_reason only allowed'):
            queue.enqueue(
                signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
                team_side='CALL', team_reason='some reason',
                payout_total_config=Decimal('1.85'),
                open_asof_ms=OPEN_ASOF_MS
            )




class TestCrashRollback:
    def test_rollback_crash_reopen_retry_ack_cycle(self, tmp_path):
        """Single test: trigger rollback, close/reopen, retry settle, outbox persists, ack, reopen empty."""
        import sqlite3
        db_path = tmp_path / "crash_test.db"
        conn1 = sqlite3.connect(str(db_path))
        conn1.row_factory = sqlite3.Row
        queue1 = ForexShadowQueue(conn1)

        queue1.enqueue(
            signal_id=SIGNAL, pair='frxEURUSD', entry_ms=ENTRY_MS,
            team_side='CALL', team_reason=None,
            payout_total_config=Decimal('1.85'),
            open_asof_ms=OPEN_ASOF_MS
        )
        # First advance: capture entry price
        queue1.advance('frxEURUSD', EXPIRY_MS - 1000, [_make_candle('frxEURUSD', ENTRY_MS // 1000 - 60, '1.10000')])
        pending_before = queue1.pending()
        assert len(pending_before) == 1
        assert pending_before[0]['entry_price_str'] == '1.10000'

        # Create TEMP trigger to abort on outbox insert
        conn1.execute("""
            CREATE TEMP TRIGGER fail_outbox
            BEFORE INSERT ON forex_shadow_outbox
            BEGIN
                SELECT RAISE(ABORT, 'injected');
            END;
        """)
        conn1.commit()

        # Attempt advance at horizon - should raise IntegrityError and rollback
        with pytest.raises(sqlite3.IntegrityError, match='injected'):
            queue1.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))

        # Verify connection not in transaction
        assert not conn1.in_transaction

        # Verify pending/watermark/outbox unchanged
        assert queue1.pending() == pending_before
        assert conn1.execute('SELECT count(*) FROM forex_shadow_watermark').fetchone()[0] == 0
        assert conn1.execute('SELECT count(*) FROM forex_shadow_outbox').fetchone()[0] == 0

        # Drop trigger and retry - should settle now
        conn1.execute("DROP TRIGGER fail_outbox")
        conn1.commit()

        queue1.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.10000', '1.10010'))

        # Now settled - verify outbox has event
        assert queue1.pending() == []
        outbox1 = queue1.outbox()
        assert len(outbox1) == 1
        event_id = outbox1[0]['event_id']
        payload = outbox1[0]['payload']
        for c in payload['comparisons']:
            assert c['entry_price'] == '1.10000'
            assert c['exit_price'] == '1.10010'

        # Close and reopen - outbox should persist (not acknowledged)
        conn1.close()

        conn2 = sqlite3.connect(str(db_path))
        conn2.row_factory = sqlite3.Row
        queue2 = ForexShadowQueue(conn2)

        outbox2 = queue2.outbox()
        assert len(outbox2) == 1
        assert outbox2[0]['event_id'] == event_id

        # Acknowledge
        queue2.acknowledge(event_id)

        # Close and reopen again - outbox should be empty after ack
        conn2.close()

        conn3 = sqlite3.connect(str(db_path))
        conn3.row_factory = sqlite3.Row
        queue3 = ForexShadowQueue(conn3)

        outbox3 = queue3.outbox()
        assert outbox3 == []

        conn3.close()
