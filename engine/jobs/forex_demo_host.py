"""Finite isolated DEMO analysis host. No transport or order implementation."""
from pathlib import Path
from contextlib import closing
import sqlite3
import json
import os
import inspect
from decimal import Decimal, InvalidOperation
from engine.jobs.backup import export_database_report
from engine.ops.durable_json import OwnerLease
from engine.orchestrator import Orchestrator, Mode
from engine.storage.db import connect, log_journal
from engine.data.stake_json import stake_json
from engine.agents.forex_shadow_baselines import plan_baselines, settle_baselines
from engine.jobs.forex_shadow_queue import ForexShadowQueue
from engine.agents.forex_candle_shadow_settlement import VALID_TIE_POLICIES
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112

FOREX_HOST_APP_ID = 0x46444858
# issue 8: host aceita os 25 pares do recibo publico (PAIRS), com
# orchestrator/proposal/transport alinhados ao mesmo universo e o
# risco ja aditivo via forex_symbols. O ciclo default segue nos 3
# majors (MAJORS_PAIRS): custo de votacao por ciclo e a captura
# observada (fontes de noticia mapeadas so pros majors) nao sobem
# sem decisao explicita - quem quer os 25 passa pairs=PAIRS.
PAIRS = tuple(sorted(FOREX_UNIVERSE_20261112))
MAJORS_PAIRS = ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')


def _validate_pairs(pairs):
    # Subconjunto nao-vazio e sem repeticao do universo de 25;
    # fora dele (sintetico/ouro) recusa fail-closed, sem inventar.
    if pairs is None:
        return MAJORS_PAIRS
    if (type(pairs) not in (tuple, list) or not pairs
            or any(type(s) is not str or s not in FOREX_UNIVERSE_20261112
                   for s in pairs)
            or len(set(pairs)) != len(pairs)):
        raise ValueError('pairs must be a non-empty subset of the 25 forex pairs')
    return tuple(pairs)
STAKE = 1
CURRENCY = 'USD'
DURATION_S = 900

# USER APPROVED temporary reference, NOT the threshold (threshold is Settings.forex_min_payout_total)
DEFAULT_PAYOUT_PROXY = '1.75'


class ShadowJsonlLimit(RuntimeError):
    """Raised when JSONL append would exceed configured max bytes."""
    def __init__(self, filename: str, current_bytes: int, batch_bytes: int, max_bytes: int):
        self.filename = filename
        self.current_bytes = current_bytes
        self.batch_bytes = batch_bytes
        self.max_bytes = max_bytes
        super().__init__(f'shadow_jsonl_limit_reached: {filename} ({current_bytes}+{batch_bytes} > {max_bytes})')


class DisabledOrders:
    @property
    def client(self):
        return self

    async def execute(self, *args, **kwargs):
        raise RuntimeError('orders_disabled')

    authorize = proposal = buy = execute


def checked(path):
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('symlink refused')
    return path


def _validate_epoch_ms(value, name: str) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f'{name} must be positive int')
    return value // 1000


def _validate_code_hash(code_hash: str | None) -> str | None:
    if code_hash is None:
        return None
    if type(code_hash) is not str or len(code_hash) != 40 or not all(c in '0123456789abcdef' for c in code_hash):
        raise ValueError('code_hash must be 40 lowercase hex')
    return code_hash


def _validate_payout_config(value):
    if value is None:
        return None  # Explicit None -> PAYOUT_UNAVAILABLE at host level
    if isinstance(value, bool):
        raise ValueError('forex_payout_total_config cannot be boolean')
    try:
        payout_val = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError('forex_payout_total_config must be valid decimal string')
    if not payout_val.is_finite() or payout_val < Decimal('1') or payout_val > Decimal('100'):
        raise ValueError('forex_payout_total_config must be finite and between 1 and 100')
    return payout_val


def _validate_tie_policy(tie_policy: str | None) -> str:
    """Validate candle tie policy. Default 'loss', also accept 'neutral', 'unavailable'."""
    if tie_policy is None:
        return 'loss'
    if type(tie_policy) is not str or tie_policy not in VALID_TIE_POLICIES:
        raise ValueError('candle_tie_policy must be "loss", "neutral", or "unavailable"')
    return tie_policy


def _append_shadow_jsonl(path, records, max_bytes):
    """Append records to JSONL file with cap check. Raises ShadowJsonlLimit if would exceed."""
    # Serialize batch once
    batch_lines = [json.dumps(rec, allow_nan=False) + '\n' for rec in records]
    batch_bytes = sum(len(line.encode('utf-8')) for line in batch_lines)
    # Check existing file size
    current_bytes = path.stat().st_size if path.exists() else 0
    if current_bytes + batch_bytes > max_bytes:
        raise ShadowJsonlLimit(str(path), current_bytes, batch_bytes, max_bytes)
    # Write batch
    with open(path, 'ab') as f:
        for line in batch_lines:
            f.write(line.encode('utf-8'))
        f.flush()
        os.fsync(f.fileno())


def _write_shadow_baselines(root, records, max_bytes):
    """Append baseline records to shadow_baselines.jsonl with fsync and cap check."""
    path = root / 'shadow_baselines.jsonl'
    _append_shadow_jsonl(path, records, max_bytes)


def _write_shadow_settlements(root, records, max_bytes):
    """Append settlement records to shadow_settlements.jsonl with fsync and cap check."""
    path = root / 'shadow_settlements.jsonl'
    _append_shadow_jsonl(path, records, max_bytes)


def _read_existing_settlement_event_ids(root, max_bytes):
    """Read existing shadow_settlements.jsonl, validate lines, return set of event_ids.
    Raises ShadowJsonlLimit if file exceeds max_bytes before reading."""
    path = root / 'shadow_settlements.jsonl'
    if not path.exists():
        return set()
    current_bytes = path.stat().st_size
    if current_bytes > max_bytes:
        raise ShadowJsonlLimit(str(path), current_bytes, 0, max_bytes)
    event_ids = set()
    with open(path, 'r', encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as e:
                raise RuntimeError(f'shadow_settlements.jsonl line {line_num}: invalid JSON: {e}')
            if not isinstance(rec, dict):
                raise RuntimeError(f'shadow_settlements.jsonl line {line_num}: not a JSON object')
            event_id = rec.get('event_id')
            if not isinstance(event_id, str) or not event_id:
                raise RuntimeError(f'shadow_settlements.jsonl line {line_num}: missing or invalid event_id')
            event_ids.add(event_id)
    return event_ids


def _export_outbox(queue, root, existing_event_ids, max_bytes, *, operation_json_enabled=False, operation_json_exporter=None):
    """Export outbox to shadow_settlements.jsonl, ack after successful write.
    Returns (completed_count, updated_existing_event_ids)."""
    if operation_json_enabled:
        operation_json_exporter(queue, root / 'operations')
    outbox = queue.outbox()
    completed = 0
    for entry in outbox:
        event_id = entry['event_id']
        if event_id in existing_event_ids:
            # Already exported in a previous run - ack it
            queue.acknowledge(event_id)
            continue
        # Write new event
        _write_shadow_settlements(root, [entry['payload']], max_bytes)
        # Acknowledge after successful write
        existing_event_ids.add(event_id)
        queue.acknowledge(event_id)
        completed += 1
    return completed, existing_event_ids


def _build_baseline_record(plan, settled):
    """Build a single baseline object for the baselines array."""
    return {
        'identity': plan['kind'],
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
    }


async def run_forex_demo(root, *, agents, packet_provider, max_cycles=1, clock=None, monotonic=None,
                         code_hash: str | None = None, forex_payout_total_config=DEFAULT_PAYOUT_PROXY,
                         forex_proposal_adapter=None,
                         forex_stake_usd=None,
                         candle_tie_policy: str | None = None, shadow_jsonl_max_bytes: int = 10 * 1024 * 1024,
                         operation_json_enabled=False, operation_json_exporter=None,
                         forex_context_roles_enabled=False, forex_context_role_provider=None,
                         forex_atlas_max_adjustment=0.05, memory_account_ref=None,
                         capture_observed_evidence=False,observed_evidence_factory=None,
                         pairs=None):
    pairs = _validate_pairs(pairs)
    if capture_observed_evidence and not set(pairs) <= set(MAJORS_PAIRS):
        # Captura observada mapeia fontes de noticia so pros majors;
        # nao inventar fonte pros outros 22 (issue 8, bloqueio honesto).
        raise ValueError('observed capture supports majors pairs only')
    if type(capture_observed_evidence) is not bool:
        raise ValueError('capture_observed_evidence must be bool')
    if capture_observed_evidence and not callable(observed_evidence_factory):
        raise ValueError('explicit_observed_capture_factory_required')
    # Opaque partition selector only, not authentication or permission to trade.
    if memory_account_ref is not None and (type(memory_account_ref) is not str
            or not 1 <= len(memory_account_ref) <= 128
            or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_:-' for c in memory_account_ref)):
        raise ValueError('opaque memory partition required')
    if type(forex_context_roles_enabled) is not bool:
        raise ValueError('forex_context_roles_enabled must be bool')
    if forex_context_roles_enabled and not callable(forex_context_role_provider):
        raise ValueError('forex_context_role_provider callable required')
    if type(forex_atlas_max_adjustment) not in (int,float) or not 0 <= forex_atlas_max_adjustment <= 0.05:
        raise ValueError('invalid forex_atlas_max_adjustment')
    if type(operation_json_enabled) is not bool:
        raise ValueError('operation_json_enabled must be bool')
    if operation_json_enabled and not callable(operation_json_exporter):
        raise ValueError('operation_json_exporter callable required')
    if forex_proposal_adapter is not None:
        from engine.data.forex_proposal import DerivForexProposal, check_adapter_stake
        if type(forex_proposal_adapter) is not DerivForexProposal:
            raise ValueError('forex_proposal_adapter must be DerivForexProposal instance')
        check_adapter_stake(forex_proposal_adapter, forex_stake_usd)
    if forex_stake_usd is not None and type(forex_stake_usd) is not Decimal:
        raise ValueError('forex_stake_invalid')
    live_quotes_observed = 0
    first_live_payout = None
    # Validate tie policy BEFORE any DB operations
    tie_policy = _validate_tie_policy(candle_tie_policy)

    # Validate shadow_jsonl_max_bytes
    if type(shadow_jsonl_max_bytes) is not int or shadow_jsonl_max_bytes <= 0:
        raise ValueError('shadow_jsonl_max_bytes must be positive int')

    # Use sentinel to detect explicit None vs omitted
    if forex_payout_total_config is None:
        payout_config_value = None
    else:
        payout_config_value = _validate_payout_config(forex_payout_total_config)

    code_hash = _validate_code_hash(code_hash)
    if type(max_cycles) is not int or not 1 <= max_cycles <= 20:
        raise ValueError('bounded cycles required')
    if not callable(packet_provider):
        raise ValueError('packet provider required')

    root = checked(root)
    if not root.is_dir():
        raise ValueError('dedicated root directory required')

    db = checked(root / 'forex_demo.sqlite')
    out = checked(root / 'backups')
    lease = OwnerLease(db)
    checked(lease.path)
    if db.exists() and db.stat().st_nlink != 1:
        raise ValueError('hardlinked database refused')

    # Initialize queue under OwnerLease (before journal init)
    queue = None
    shadow_pending_count = 0
    shadow_completed_count = 0
    conn = None
    cycles = 0
    backup = None
    seen_baselines = set()
    payout_unavailable_keys = set()
    existing_event_ids = set()
    shadow_paused = False
    shadow_pause_reason = None

    with lease:
        if db.exists():
            with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as c:
                if c.execute('PRAGMA application_id').fetchone()[0] != FOREX_HOST_APP_ID:
                    raise ValueError('foreign database refused')
        conn = connect(str(db))
        conn.execute(f'PRAGMA application_id={FOREX_HOST_APP_ID}')
        conn.commit()

        # Initialize queue after connection is ready
        queue = ForexShadowQueue(conn)

        # Compute resumed pending count at startup (under OwnerLease)
        shadow_resumed_pending_count = len(queue.pending())

        # Initialize seen_baselines and payout_unavailable_keys
        seen_baselines = set()
        payout_unavailable_keys = set()
        skipped_pending_count = 0

        try:
            # Startup: read existing settlement event IDs and export outbox
            # Wrap in try/except to catch cap and pause shadow writes (not stop host)
            try:
                existing_event_ids = _read_existing_settlement_event_ids(root, shadow_jsonl_max_bytes)
                completed, existing_event_ids = _export_outbox(queue, root, existing_event_ids, shadow_jsonl_max_bytes, operation_json_enabled=operation_json_enabled, operation_json_exporter=operation_json_exporter)
                shadow_completed_count += completed
            except ShadowJsonlLimit as e:
                shadow_paused = True
                shadow_pause_reason = 'startup_cap'
                log_journal(conn, 'forex_shadow_jsonl_limit', dict(
                    reason='shadow_jsonl_limit_reached',
                    file=e.filename,
                    current_bytes=e.current_bytes,
                    batch_bytes=e.batch_bytes,
                    max_bytes=e.max_bytes,
                    execution_allowed=False,
                    writes_stopped=True,
                    cycle_index=0,
                ))

            capture=None
            if capture_observed_evidence:
                capture=observed_evidence_factory(conn)
                if not callable(capture) or not callable(getattr(capture,'begin',None)):
                    raise ValueError('observed_capture_interface_required')
            # fix #128: payout_provider = ultima cotacao FRESCA ja
            # registrada no adaptador de proposta (TOTAL, sem chamada
            # de rede nova). Sem adaptador = None e o orchestrator cai
            # no piso logado (nunca 0.0).
            payout_provider = None
            if forex_proposal_adapter is not None:
                async def payout_provider(symbol,
                                          _ad=forex_proposal_adapter):
                    return _ad.latest_payout_total(symbol)
            # Always create orchestrator with the config (None or value) - even if paused
            orch = Orchestrator(
                conn=conn,
                mode=Mode.OBSERVE,
                payout_provider=payout_provider,
                symbols=list(pairs),
                agents=agents,
                duration_s=900,
                forex_directional_enabled=True,
                executor=DisabledOrders(),
                clock=clock,
                forex_monotonic=monotonic,
                forex_payout_total_config=payout_config_value,
                forex_proposal_adapter=forex_proposal_adapter,
                forex_stake_usd=forex_stake_usd,
                memory_account_ref=memory_account_ref,
                forex_context_roles_enabled=forex_context_roles_enabled,
                forex_context_role_provider=forex_context_role_provider,
                forex_atlas_max_adjustment=forex_atlas_max_adjustment,
                forex_collection_observer=capture,
            )
            if payout_config_value is None:
                payout_source = 'unavailable'
                filter_mode = 'unavailable'
                profit_is_estimate = False
            else:
                payout_source = 'config'
                filter_mode = 'configured'
                profit_is_estimate = True  # All config values are estimates, never live
            # This flag means the proposal gate is wired, not that a quote was obtained.
            real_payout_filter_active = forex_proposal_adapter is not None
            if real_payout_filter_active:
                payout_source = 'deriv_proposal'
                filter_mode = 'proposal'
                profit_is_estimate = False

            log_journal(conn, 'forex_demo_host_start', dict(
            currency=CURRENCY, stake=(STAKE if forex_stake_usd is None else stake_json(forex_stake_usd)), duration_s=DURATION_S, pairs=pairs, orders=False,
                context_roles_enabled=forex_context_roles_enabled,
                atlas_max_adjustment=forex_atlas_max_adjustment,
                payout_source=payout_source,
                payout_is_live=False,
                skipped_pending_count=skipped_pending_count,
                profit_is_estimate=profit_is_estimate,
                real_payout_filter_active=real_payout_filter_active,
                filter_mode=filter_mode,
                configured_payout=str(payout_config_value) if payout_config_value is not None else None,
                tie_policy=tie_policy,
                shadow_jsonl_max_bytes=shadow_jsonl_max_bytes,
                shadow_resumed_pending_count=shadow_resumed_pending_count,
            ))
            for _ in range(max_cycles):
                for symbol in pairs:
                    packet = packet_provider(symbol)
                    if inspect.isawaitable(packet):
                        packet = await packet
                    if packet is not None:
                        scope = packet.get('trusted_scope', {})
                        if (scope.get('environment') != 'demo' or scope.get('symbol') != symbol
                                or scope.get('duration_s') != 900):
                            raise ValueError('demo pair scope required')
                        if capture is not None:
                            packet=capture.begin(packet,now_ms=int(orch._utc_now().timestamp()*1000),
                                now_mono=orch.forex_monotonic())
                            scope=packet['trusted_scope']
                        signal_id = scope.get('signal_id')
                        timing = packet.get('timing', {})
                        next_entry_ms = timing.get('next_entry_ms')
                        candle_asof_ms = timing.get('candle_asof_ms')
                        if signal_id is None or next_entry_ms is None or candle_asof_ms is None:
                            raise ValueError('missing signal_id or timing in packet')
                        entry_epoch = _validate_epoch_ms(next_entry_ms, 'next_entry_ms')
                        candle_epoch = _validate_epoch_ms(candle_asof_ms, 'candle_asof_ms')
                        expiry_epoch = entry_epoch + DURATION_S
                        key = (signal_id, symbol, entry_epoch)
                        record = None
                        if forex_proposal_adapter is None and key not in seen_baselines:
                            plans = plan_baselines(signal_id, symbol, entry_epoch, seed=19)
                            evidence = packet.get('shadow_baseline_evidence')
                            prices = evidence.get('prices') if evidence else None
                            payouts = evidence.get('payouts') if evidence else None
                            settled = settle_baselines(plans, prices=prices, payouts=payouts)
                            record = {
                                'schema_version': 1,
                                'record_type': 'signal_observation',
                                'signal_id': signal_id,
                                'commit_hash': code_hash,
                                'symbol': symbol,
                                'candle_close_utc_ms': candle_asof_ms,
                                'candle_close_utc_epoch': candle_epoch,
                                'entry_utc_ms': next_entry_ms,
                                'entry_epoch': entry_epoch,
                                'expiry_epoch': expiry_epoch,
                                'execution_allowed': False,
                                'hypothetical': True,
                                'currency': CURRENCY,
                                'stake': str(STAKE if forex_stake_usd is None else forex_stake_usd.quantize(Decimal("0.01"))),
                                'duration_s': DURATION_S,
                                'environment': 'demo',
                                'baselines': [
                                    _build_baseline_record(plans[0], settled[0]),
                                    _build_baseline_record(plans[1], settled[1]),
                                ],
                                'source_provenance': 'caller_supplied',
                                'code_hash_verified': False,
                                'payout_is_live': False,
                                'payout_gate_reference_config': str(payout_config_value) if payout_config_value is not None else None,
                                'profit_is_estimate': profit_is_estimate,
                                'real_payout_filter_active': real_payout_filter_active,
                                'filter_mode': filter_mode,
                                'tie_policy': tie_policy,
                            }

                        # ===== CANDLE SHADOW EVIDENCE PROCESSING (runs for ALL packets with evidence, even payout None) =====
                        # Extract candle_shadow_evidence before passing to orchestrator
                        candle_evidence = packet.get('candle_shadow_evidence')
                        has_candle_evidence = False
                        candles = []
                        if candle_evidence is not None:
                            if not isinstance(candle_evidence, dict):
                                raise ValueError('candle_shadow_evidence must be dict')
                            candles = candle_evidence.get('candles', [])
                            if not isinstance(candles, list):
                                raise ValueError('candle_shadow_evidence.candles must be list')
                            has_candle_evidence = True

                        # Shadow path: only process if not paused
                        if not shadow_paused and has_candle_evidence:
                            # Advance queue with current candles BEFORE new decision
                            # Use host-trusted as_of_ms from orch._utc_now() (decision time, not candle time)
                            as_of_ms = int(orch._utc_now().timestamp() * 1000)
                            try:
                                queue.advance(symbol, as_of_ms, candles)
                            except ShadowJsonlLimit as e:
                                shadow_paused = True
                                shadow_pause_reason = 'advance_cap'
                                log_journal(conn, 'forex_shadow_jsonl_limit', dict(
                                    reason='shadow_jsonl_limit_reached',
                                    file=e.filename,
                                    current_bytes=e.current_bytes,
                                    batch_bytes=e.batch_bytes,
                                    max_bytes=e.max_bytes,
                                    execution_allowed=False,
                                    writes_stopped=True,
                                    cycle_index=cycles,
                                ))

                            # Export outbox to shadow_settlements.jsonl
                            if not shadow_paused:
                                try:
                                    completed, existing_event_ids = _export_outbox(queue, root, existing_event_ids, shadow_jsonl_max_bytes, operation_json_enabled=operation_json_enabled, operation_json_exporter=operation_json_exporter)
                                    shadow_completed_count += completed
                                except ShadowJsonlLimit as e:
                                    shadow_paused = True
                                    shadow_pause_reason = 'export_cap'
                                    log_journal(conn, 'forex_shadow_jsonl_limit', dict(
                                        reason='shadow_jsonl_limit_reached',
                                        file=e.filename,
                                        current_bytes=e.current_bytes,
                                        batch_bytes=e.batch_bytes,
                                        max_bytes=e.max_bytes,
                                        execution_allowed=False,
                                        writes_stopped=True,
                                        cycle_index=cycles,
                                    ))
                        # ===== END CANDLE SHADOW EVIDENCE PROCESSING =====

                        # ===== SKIPPED_PENDING AUDIT (runs for ALL packets with evidence, even payout None) =====
                        # Check if there's a pending for this pair that blocks this signal
                        if not shadow_paused and has_candle_evidence:
                            pending = queue.pending()
                            pair_pending = [p for p in pending if p['pair'] == symbol]
                            if pair_pending:
                                # There's a pending for this pair
                                p = pair_pending[0]
                                # Check if this signal is different from the pending one
                                different_signal = (p.get('signal_id') != signal_id)
                                different_entry = (p.get('entry_ms') != next_entry_ms)
                                if (different_signal or different_entry) and record is not None:
                                    # This is a new signal that can't be queued because pair is busy
                                    record['status'] = 'skipped_pending'
                                    record['reason'] = 'pair_has_pending'
                                    record['observed_utc_ms'] = int(orch._utc_now().timestamp() * 1000)
                                    record['blocked_entry_ms'] = p['entry_ms']
                                    record['blocked_signal_id'] = p.get('signal_id')
                                    skipped_pending_count += 1
                        # ===== END SKIPPED_PENDING AUDIT =====

                        # PAYOUT_UNAVAILABLE: when config is explicit None, block at host level with zero LLM calls
                        if forex_proposal_adapter is None and payout_config_value is None:
                            if key not in payout_unavailable_keys:
                                payout_unavailable_keys.add(key)
                                orch.forex_payout_filtered_signals += 1
                            log_journal(conn, 'forex_directional_hold', dict(
                                result='HOLD',
                                reason='PAYOUT_UNAVAILABLE',
                                phase='prep',
                                decision_id=scope['decision_id'],
                                symbol=symbol,
                                payout_total=None,
                                min_payout_total=str(orch.forex_min_payout_total) if orch.forex_min_payout_total else 'unknown',
                                payout_source='unavailable',
                                payout_is_live=False,
                                profit_is_estimate=False,
                                real_payout_filter_active=False,
                                filter_mode='unavailable',
                                filtered_signals_count=orch.forex_payout_filtered_signals,
                                execution_allowed=False,
                            ))
                            # Skip orch.run_cycle - zero LLM calls
                        else:
                            # Extract evidence before passing to orchestrator (orchestrator doesn't accept extra keys)
                            cycle_packet = {k: v for k, v in packet.items() if k not in ('shadow_baseline_evidence', 'candle_shadow_evidence')}
                            orch.forex_cycle_input = cycle_packet

                            # Read journal rowid BEFORE orch.run_cycle to detect new HOLD rows
                            before_rowid = conn.execute('SELECT MAX(rowid) FROM journal').fetchone()[0] or 0

                            await orch.run_cycle()

                            # Check for NEW forex_directional_hold rows with phase='final' and reason in (CALL, PUT)
                            # Use REASON not selector_result (stale can have selector_result=CALL but reason=stale)
                            new_holds = conn.execute("SELECT rowid, payload FROM journal WHERE kind='forex_directional_hold' AND rowid > ? ORDER BY rowid", (before_rowid,)).fetchall()

                            if forex_proposal_adapter is not None:
                                for _, payload_json in new_holds:
                                    observed = json.loads(payload_json)
                                    if observed.get('payout_is_live') is True:
                                        live_quotes_observed += 1
                                        if first_live_payout is None:
                                            first_live_payout = {k: observed.get(k) for k in (
                                                'symbol','decision_id','selected_side','raw_payout','ask_price',
                                                'payout_total','min_payout_total','opposite_side','opposite_payout',
                                                'opposite_ask','opposite_ratio','opposite_status','latency_s','reason')}
                            team_side = None
                            team_reason = None
                            eligible_final = False
                            for rowid, payload_json in new_holds:
                                payload = json.loads(payload_json)
                                reason = payload.get('reason')
                                phase = payload.get('phase')
                                decision_id = payload.get('decision_id')
                                if phase == 'final' and decision_id == scope.get('decision_id'):
                                    if reason in ('CALL', 'PUT'):
                                        team_side = reason
                                        team_reason = None
                                        eligible_final = True
                                        break
                                    elif reason in ('NO_TRADE_QUORUM', 'NO_TRADE_MARGIN', 'NO_TRADE_TIE'):
                                        team_side = None
                                        team_reason = reason
                                        eligible_final = True
                                        break

                            # Enqueue if eligible_final AND evidence present AND config present
                            # Also need: 0 < next_entry_ms - post_now_ms <= 60000 (final window)
                            # Use post-model time, not candle time
                            post_now_ms = int(orch._utc_now().timestamp() * 1000)
                            in_final_window = 0 < next_entry_ms - post_now_ms <= 60000

                            if forex_proposal_adapter is None and not shadow_paused and eligible_final and has_candle_evidence and payout_config_value is not None and in_final_window:
                                # Check if already pending for this pair
                                pending = queue.pending()
                                pair_pending = [p for p in pending if p['pair'] == symbol]
                                if not pair_pending:
                                    # No pending for this pair - enqueue
                                    queue.enqueue(
                                        signal_id=signal_id,
                                        pair=symbol,
                                        entry_ms=next_entry_ms,
                                        team_side=team_side,
                                        team_reason=team_reason,
                                        payout_total_config=payout_config_value,
                                        tie_policy=tie_policy,
                                        code_hash=code_hash,
                                        open_asof_ms=post_now_ms  # FIX: use post_now_ms not candle_asof_ms
                                    )
                                # else: busy, no enqueue (step 2 will audit)
                            # else: not eligible or no evidence or no config or not in final window -> don't enqueue

                        # Write baseline record (shadow path - guarded by pause)
                        if record is not None and not shadow_paused:
                            try:
                                _write_shadow_baselines(root, [record], shadow_jsonl_max_bytes)
                                seen_baselines.add(key)
                            except ShadowJsonlLimit as e:
                                shadow_paused = True
                                shadow_pause_reason = 'baseline_cap'
                                log_journal(conn, 'forex_shadow_jsonl_limit', dict(
                                    reason='shadow_jsonl_limit_reached',
                                    file=e.filename,
                                    current_bytes=e.current_bytes,
                                    batch_bytes=e.batch_bytes,
                                    max_bytes=e.max_bytes,
                                    execution_allowed=False,
                                    writes_stopped=True,
                                    cycle_index=cycles,
                                ))
                    else:
                        # Missing packet: existing orchestrator handles input_missing
                        orch.forex_cycle_input = packet
                        await orch.run_cycle()
                cycles += 1
            log_journal(conn, 'forex_demo_host_stop', dict(
                cycles_completed=cycles, execution_allowed=False))
        finally:
            # Get final pending count from queue BEFORE closing connection
            shadow_pending_count = len(queue.pending()) if queue else 0
            if conn is not None:
                conn.close()
                backup = export_database_report(str(db), str(out), format='db', keep=7)
    # fix #128: rejeicoes de registro paper do processo, visiveis no
    # report (conta + alerta; 0 = nenhuma). Via Orchestrator: o host
    # nao ganha import novo (guarda estatica de imports).
    return dict(db_path=str(db), backup=backup, cycles_completed=cycles, execution_allowed=False,
            paper_record_rejeicoes=Orchestrator.paper_record_rejeicoes(),
            filtered_signals_count=orch.forex_payout_filtered_signals,
            payout_source=payout_source,
            payout_is_live=live_quotes_observed > 0,
            live_quotes_observed=live_quotes_observed,
            first_live_payout=first_live_payout,
            skipped_pending_count=skipped_pending_count,
            profit_is_estimate=profit_is_estimate,
            real_payout_filter_active=real_payout_filter_active,
            filter_mode=filter_mode,
            configured_payout=str(payout_config_value) if payout_config_value is not None else None,
            tie_policy=tie_policy,
            shadow_jsonl_max_bytes=shadow_jsonl_max_bytes,
            shadow_pending_count=shadow_pending_count,
            shadow_completed_count=shadow_completed_count,
            operation_json_enabled=operation_json_enabled,
            operation_json_path=str(root / 'operations') if operation_json_enabled else None,
            shadow_settlements_path=str(root / 'shadow_settlements.jsonl'),
            shadow_paused=shadow_paused,
            shadow_pause_reason=shadow_pause_reason,
            shadow_resumed_pending_count=shadow_resumed_pending_count)
