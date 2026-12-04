"""Consulta POC e cura sincronizada."""
from __future__ import annotations

import asyncio
import logging
import json
import time
from decimal import Decimal, InvalidOperation

from engine.application.forex_settlement_heal import (
    CARENCIA_NAO_TERMINAL_S, DURACAO_MAX_S, heal_incomplete_settlements, inicio_prazo_s,
)
from engine.application.forex_settle_trio import derive_settle_trio
from engine.data.deriv_demo_reconciliation import parse_demo_poc_settlement, DemoSettlementEvidence
from engine.data.deriv_demo_readonly import DemoReadOnlyError
from engine.application.forex_cure_session import CureSessaoIndisponivel, CureOrcamentoEsgotado, CureLeituraIndisponivel

SEM_LEITURA_ESCALADA_S = 7200


async def run_cure(conn, session, *, account_ref_fn, stake_kw_fn, log_cycle,
                   ja_logados, falhas=None, now_s=None, timeout_s=2.0,
                   total_timeout_s=None):
    if type(timeout_s) not in (int, float) or type(timeout_s) is bool or timeout_s <= 0:
        raise ValueError('invalid_timeout')
    if total_timeout_s is not None and (type(total_timeout_s) not in (int, float) or type(total_timeout_s) is bool or total_timeout_s <= 0):
        raise ValueError('invalid_timeout')
    rows = conn.execute("SELECT idempotency_key,contract_id,settle_profit,settle_epoch,settle_digest,settle_status FROM order_intents WHERE state IN ('settled','unknown','bought_unrecorded','bought') AND contract_id IS NOT NULL").fetchall()
    candidates = [row[1] for row in rows if None in row[2:] and type(row[1]) is int and row[1] > 0]
    collected = {}
    sem_leitura_ciclo = set()
    pending_notices = {}
    intent_keys = {row[1]: row[0] for row in rows if type(row[1]) is int and row[1] > 0}
    observed = int((time.time() if now_s is None else now_s) * 1000)
    if not candidates:
        return {'curados': [], 'pendentes': [], 'sem_prova': []}
    due_candidates = []
    for cid in candidates:
        row = conn.execute('SELECT created_ms FROM order_intents WHERE contract_id=?', (cid,)).fetchone()
        created_ms = row[0] if row else None
        if type(created_ms) is int and created_ms > 0 and observed - created_ms < DURACAO_MAX_S * 1000:
            collected[cid] = dict(contract_id=cid, status='open', is_sold=0,
                date_expiry=created_ms // 1000 + DURACAO_MAX_S, read_at_ms=observed)
        else:
            due_candidates.append(cid)
    if not due_candidates:
        return {'curados': [], 'pendentes': sorted(candidates), 'sem_prova': []}
    t0 = time.monotonic()
    for cid in due_candidates:
        if total_timeout_s is not None and time.monotonic() - t0 >= total_timeout_s:
            row = conn.execute('SELECT created_ms FROM order_intents WHERE contract_id=?', (cid,)).fetchone()
            created_ms = row[0] if row and type(row[0]) is int and row[0] > 0 else 0
            collected[cid] = dict(contract_id=cid, status='open', is_sold=0,
                date_expiry=created_ms // 1000 + DURACAO_MAX_S, read_at_ms=observed)
            continue
        try:
            wait_timeout = timeout_s
            if total_timeout_s is not None:
                remaining = total_timeout_s - (time.monotonic() - t0)
                wait_timeout = min(timeout_s, max(0.001, remaining))
            raw, request_id = await asyncio.wait_for(session._proposal_open_contract_message(cid), timeout=wait_timeout)
            created = conn.execute('SELECT created_ms,order_id,ask_price FROM order_intents WHERE contract_id=?', (cid,)).fetchone()
            reserved_ms = created[0]
            stake = stake_kw_fn(cid)
            try:
                parsed = parse_demo_poc_settlement(raw, request_id=request_id, contract_id=cid,
                    account_ref=account_ref_fn(), reserved_ms=reserved_ms, observed_ms=observed,
                    **({} if stake is None else {'stake': stake}))
            except ValueError as exc:
                if str(exc) != 'settlement_not_due':
                    raise
                collected[cid] = dict(contract_id=cid, status='open', is_sold=0,
                    date_expiry=reserved_ms // 1000 + 900, read_at_ms=observed)
                continue
            if type(parsed) is DemoSettlementEvidence:
                poc = json.loads(raw)['proposal_open_contract']
                status = poc['status']
                if type(status) is not str or status not in ('won', 'lost', 'sold'):
                    raise ValueError('invalid_settlement_status')
                profit_bruto = poc.get('profit')
                if 'profit' not in poc or profit_bruto is None:
                    profit_text = str(parsed.profit)
                    dedup = ('profit_fallback', cid)
                    if dedup not in ja_logados:
                        pending_notices.setdefault(cid, []).append((dedup, dict(
                            gate_reason='invalid_settlement_profit_fallback', contract_id=cid)))
                else:
                    try:
                        if type(profit_bruto) not in (int, float, str):
                            raise ValueError('invalid')
                        profit_decimal = Decimal(str(profit_bruto))
                        if not profit_decimal.is_finite():
                            raise ValueError('invalid')
                    except (InvalidOperation, ValueError, TypeError):
                        raise ValueError('poc_profit_invalido')
                    profit_text = str(profit_bruto)
                    if abs(profit_decimal - parsed.profit) > Decimal('0.01'):
                        dedup = ('profit_divergente', cid)
                        if dedup not in ja_logados:
                            pending_notices.setdefault(cid, []).append((dedup, dict(
                                gate_reason='profit_divergente', contract_id=cid,
                                profit_corretora=profit_text, profit_calculado=str(parsed.profit))))
                if status in ('won', 'lost'):
                    trio = derive_settle_trio(intent_key=intent_keys.get(cid), contract_id=cid,
                        status=status, is_sold=True, profit=profit_text, sell_time=parsed.sell_time)
                    if trio is not None and trio['status'] != status:
                        dedup = ('status_profit_contraditorio', cid)
                        if dedup not in ja_logados:
                            pending_notices.setdefault(cid, []).append((dedup, dict(
                                gate_reason='status_profit_contraditorio', contract_id=cid,
                                status_bruto=status, status_derivado=trio['status'])))
                collected[cid] = dict(contract_id=cid, status=status, is_sold=1,
                    profit=profit_text, sell_time=parsed.sell_time,
                    date_expiry=parsed.sell_time, read_at_ms=observed)
            else:
                collected[cid] = dict(contract_id=cid, status='open', is_sold=0,
                    date_expiry=created[0] // 1000 + 900, read_at_ms=observed)
        except Exception as exc:
            if isinstance(exc, (CureSessaoIndisponivel, CureOrcamentoEsgotado, asyncio.TimeoutError, DemoReadOnlyError, OSError)):
                collected[cid] = CureLeituraIndisponivel(type(exc).__name__)
                sem_leitura_ciclo.add(cid)
                dedup = ('sem_leitura', cid)
                if dedup not in ja_logados:
                    pending_notices.setdefault(cid, []).append((dedup, dict(
                        gate_reason='invalid_settlement_cura_sem_leitura', contract_id=cid,
                        erro_tipo=type(exc).__name__)))
                continue
            logging.getLogger(__name__).debug('invalid_settlement_cure_erro erro_tipo=%s contract_id=%s', type(exc).__name__, cid)
            collected[cid] = exc

    def fetch_contract(cid, **_kwargs):
        value = collected.get(cid)
        if isinstance(value, BaseException):
            raise value
        return value

    result = heal_incomplete_settlements(conn, fetch_contract=fetch_contract, log_cycle=log_cycle,
        ja_logados=ja_logados, timeout_s=timeout_s, falhas=falhas, now_s=now_s)
    now = time.time() if now_s is None else now_s
    for cid in result.get('pendentes', []):
        if cid in sem_leitura_ciclo:
            intent = conn.execute('SELECT order_id,created_ms FROM order_intents WHERE contract_id=?', (cid,)).fetchone()
            order_id, created_ms = intent if intent else (None, None)
            inicio = inicio_prazo_s(conn, order_id, created_ms)
            if inicio is not None:
                elapsed = now - (inicio + CARENCIA_NAO_TERMINAL_S)
                if elapsed > SEM_LEITURA_ESCALADA_S:
                    elapsed_s = int(elapsed)
                    dedup = ('sem_leitura_prolongada', cid, int(elapsed // SEM_LEITURA_ESCALADA_S))
                    if dedup not in ja_logados:
                        log_cycle(gate_reason='invalid_settlement_sem_leitura_prolongada',
                            contract_id=cid, sem_leitura_ha_s=elapsed_s)
                        ja_logados.add(dedup)
        for dedup, notice in pending_notices.get(cid, []):
            if dedup not in ja_logados:
                log_cycle(**notice)
                ja_logados.add(dedup)
    for cid in result.get('curados', []):
        for dedup, notice in pending_notices.get(cid, []):
            if dedup not in ja_logados:
                log_cycle(**notice)
                ja_logados.add(dedup)
    for cid, count in result.get('falhas', {}).items():
        if 1 <= count <= 3:
            dedup = ('cura_falha', cid, count)
            if dedup not in ja_logados:
                log_cycle(gate_reason='invalid_settlement_cura_falha', contract_id=cid, falhas=count)
                ja_logados.add(dedup)
    return result


class CureRunner:
    """Executor sem bloqueio para uma rotina de cura assincrona."""
    def __init__(self, cure_coro_fn):
        self.cure_coro_fn = cure_coro_fn
        self.task = None
        self.skipped = 0
        self.last_error = None

    def launch(self):
        if self.task is not None and not self.task.done():
            self.skipped += 1
            return None
        async def guarded():
            try:
                await self.cure_coro_fn()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = f'{type(exc).__name__}: {exc}'
                logging.getLogger(__name__).debug('invalid_settlement_cure_runner_erro erro_tipo=%s', type(exc).__name__)
        task = asyncio.ensure_future(guarded())
        self.task = task
        return task
