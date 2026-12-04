"""Cura offline e injetavel de settlements incompletos; nunca acessa rede."""
from __future__ import annotations

import inspect
import logging
import time
from decimal import Decimal, InvalidOperation

from engine.application.forex_settle_trio import derive_settle_trio, settle_digest

CARENCIA_NAO_TERMINAL_S = 900
DURACAO_MAX_S = 900


def inicio_prazo_s(conn, order_id, created_ms) -> int | None:
    expiry = None
    if type(order_id) in (int, str) and order_id:
        try:
            found = conn.execute('SELECT epoch_open FROM orders WHERE id=?', (order_id,)).fetchone()
            if found and type(found[0]) is int and found[0] > 0:
                expiry = found[0]
        except Exception as exc:
            logging.getLogger(__name__).debug('invalid_settlement_heal_fallback fonte=epoch_open erro_tipo=%s contract_id=%s', type(exc).__name__, order_id)
    if expiry is not None:
        return expiry + DURACAO_MAX_S
    if type(created_ms) is int and created_ms > 0:
        return created_ms // 1000 + DURACAO_MAX_S
    return None


def _stake_decimal(valor) -> Decimal | None:
    if type(valor) not in (int, float, str) or type(valor) is bool:
        return None
    try:
        parsed = Decimal(str(valor))
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() and parsed > 0 else None


def heal_incomplete_settlements(conn, *, fetch_contract, log_cycle, ja_logados,
                                timeout_s=2.0, max_falhas=4, falhas=None,
                                now_s=None):
    if type(timeout_s) not in (int, float) or timeout_s <= 0:
        raise ValueError('invalid_timeout')
    if type(max_falhas) is not int or max_falhas <= 0:
        raise ValueError('invalid_max_falhas')
    now = time.time() if now_s is None else now_s
    cache = falhas if falhas is not None else {}
    rows = conn.execute("SELECT idempotency_key,contract_id,settle_profit,settle_epoch,settle_digest,settle_status,state,ask_price,order_id,created_ms FROM order_intents WHERE state IN ('settled','unknown','bought_unrecorded','bought') AND contract_id IS NOT NULL").fetchall()
    result = {'curados': [], 'pendentes': [], 'sem_prova': []}
    incomplete = [(k,cid,profit,epoch,digest,status,state,ask,order_id,created)
                  for k,cid,profit,epoch,digest,status,state,ask,order_id,created in rows
                  if None in (profit,epoch,digest,status) and type(cid) is int and cid > 0]
    if not incomplete:
        return result
    owned = not conn.in_transaction
    if owned:
        conn.execute('BEGIN IMMEDIATE')
    try:
        conn.execute('CREATE TABLE IF NOT EXISTS settle_heal_attempts (contract_id TEXT PRIMARY KEY, falhas INTEGER NOT NULL, ultima_ms INTEGER, ultimo_erro TEXT)')
        for key,cid,profit,epoch,digest,status,state,ask_price,order_id,created_ms in incomplete:
            payload = None
            error = None
            try:
                try:
                    accepts_timeout = 'timeout_s' in inspect.signature(fetch_contract).parameters
                except (TypeError, ValueError):
                    accepts_timeout = False
                payload = fetch_contract(cid, timeout_s=timeout_s) if accepts_timeout else fetch_contract(cid)
            except Exception as exc:
                error = exc

            if error is not None and getattr(error, 'sem_leitura', False) is True:
                result['pendentes'].append(cid)
                continue

            valid_identity = (type(payload) is dict and type(payload.get('contract_id')) is int
                              and payload.get('contract_id') == cid)
            terminal = (valid_identity and type(payload.get('is_sold')) in (int,bool)
                        and payload.get('is_sold') == 1
                        and payload.get('status') in ('won','lost','sold')
                        and type(payload.get('profit')) in (int,float,str)
                        and not isinstance(payload.get('profit'), bool))
            trio = None
            if terminal:
                trio = derive_settle_trio(intent_key=key, contract_id=cid,
                    status=payload.get('status'), is_sold=payload.get('is_sold') == 1,
                    profit=payload.get('profit'), sell_time=payload.get('sell_time'),
                    date_expiry=payload.get('date_expiry'), read_at_ms=payload.get('read_at_ms'))
            if trio is not None:
                value, st, sell_epoch = trio['profit'], trio['status'], trio['epoch']
                proof = settle_digest('heal', intent_key=key, contract_id=cid,
                    status=st, profit=value, epoch=sell_epoch, origin=trio['origin'])
                changed = conn.execute("UPDATE order_intents SET state='settled',settle_profit=?,settle_status=?,settle_epoch=?,settle_digest=? WHERE idempotency_key=? AND contract_id=? AND state=?",
                    (value,st,sell_epoch,proof,key,cid,state)).rowcount
                if changed == 1:
                    conn.execute('DELETE FROM settle_heal_attempts WHERE contract_id=?',(str(cid),))
                    cache[cid] = 0
                    result['curados'].append(cid)
                    continue

            # Valid nonterminal responses are pending throughout their bounded grace period.
            if valid_identity and not terminal and payload.get('status') not in ('won','lost','sold'):
                expiry = payload.get('date_expiry')
                if type(expiry) is not int or expiry <= 0:
                    expiry = inicio_prazo_s(conn, order_id, created_ms)
                if expiry is not None and now <= expiry + CARENCIA_NAO_TERMINAL_S:
                    cache[cid] = 0
                    result['pendentes'].append(cid)
                    continue

            row = conn.execute('SELECT falhas FROM settle_heal_attempts WHERE contract_id=?',(str(cid),)).fetchone()
            count = (row[0] if row else 0) + 1
            now_ms = int(now * 1000)
            error_text = None
            if error is not None:
                error_text = f'{type(error).__name__}: {str(error)[:80]}'
                tipo = type(error).__name__
                dedup = ('erro',cid,tipo)
                if dedup not in ja_logados:
                    logging.getLogger(__name__).debug(
                        'invalid_settlement_heal_erro erro_tipo=%s contract_id=%s', tipo, cid)
                    ja_logados.add(dedup)
            conn.execute('INSERT INTO settle_heal_attempts(contract_id,falhas,ultima_ms,ultimo_erro) VALUES(?,?,?,?) ON CONFLICT(contract_id) DO UPDATE SET falhas=excluded.falhas,ultima_ms=excluded.ultima_ms,ultimo_erro=COALESCE(excluded.ultimo_erro,settle_heal_attempts.ultimo_erro)',
                         (str(cid),count,now_ms,error_text))
            cache[cid] = count
            if count >= max_falhas:
                price = None
                if type(order_id) in (int,str) and order_id:
                    try:
                        found = conn.execute('SELECT buy_price FROM orders WHERE id=?',(order_id,)).fetchone()
                        candidate = found[0] if found else None
                        parsed = Decimal(str(candidate)) if candidate is not None and type(candidate) is not bool else None
                        if parsed is not None and parsed.is_finite() and parsed > 0: price = parsed
                    except Exception as exc:
                        logging.getLogger(__name__).debug('invalid_settlement_heal_fallback fonte=buy_price erro_tipo=%s contract_id=%s', type(exc).__name__, cid)
                if price is None:
                    try:
                        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='contract_stake'").fetchone()
                        if exists:
                            found = conn.execute('SELECT stake FROM contract_stake WHERE contract_id=?',(cid,)).fetchone()
                            candidate = found[0] if found else None
                            price = _stake_decimal(candidate)
                    except Exception as exc:
                        logging.getLogger(__name__).debug('invalid_settlement_heal_fallback fonte=contract_stake erro_tipo=%s contract_id=%s', type(exc).__name__, cid)
                if price is None:
                    try:
                        parsed = Decimal(str(ask_price)) if ask_price is not None and type(ask_price) is not bool else None
                        if parsed is not None and parsed.is_finite() and parsed > 0: price = parsed
                    except Exception as exc:
                        logging.getLogger(__name__).debug('invalid_settlement_heal_fallback fonte=ask_price erro_tipo=%s contract_id=%s', type(exc).__name__, cid)
                if price is None:
                    if 'sem_preco' not in result: result['sem_preco'] = []
                    result['sem_preco'].append(cid)
                    dedup = ('sem_preco',cid)
                    if dedup not in ja_logados:
                        log_cycle(gate_reason='invalid_settlement_sem_preco',contract_id=cid)
                        ja_logados.add(dedup)
                    result['pendentes'].append(cid)
                    continue
                canonical_loss = format((-price).normalize(),'f')
                expiry = payload.get('date_expiry') if type(payload) is dict else None
                loss_epoch = expiry if type(expiry) is int and 0 < expiry < 10**11 else int(now)
                loss_digest = settle_digest('heal',intent_key=key,contract_id=cid,status='lost',profit=canonical_loss,epoch=loss_epoch,origin='sem_prova')
                changed = conn.execute("UPDATE order_intents SET state='settled',settle_status='lost',settle_profit=?,settle_epoch=?,settle_digest=? WHERE idempotency_key=? AND contract_id=? AND state=?",
                    (canonical_loss,loss_epoch,loss_digest,key,cid,state)).rowcount
                if changed == 1:
                    conn.execute('DELETE FROM settle_heal_attempts WHERE contract_id=?',(str(cid),))
                    result['sem_prova'].append(cid)
                if changed == 1 and cid not in ja_logados:
                    log_cycle(gate_reason='invalid_settlement_sem_prova',contract_id=cid)
                    ja_logados.add(cid)
            else:
                result['pendentes'].append(cid)
        current = {int(cid): n for cid,n in conn.execute('SELECT contract_id,falhas FROM settle_heal_attempts').fetchall() if str(cid).isdigit()}
        if current: result['falhas'] = current
        if owned: conn.commit()
    except BaseException:
        if owned and conn.in_transaction: conn.rollback()
        raise
    return result
