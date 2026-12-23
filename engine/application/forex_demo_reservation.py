"""Default-OFF local intent reservation rehearsal, not an execution bridge.

Reuses atomic Forex controls. No buy, dispatch, scheduler or authority grant.
Input provider must recover current source observations, not copied old receipts.
"""
import json
import time
from decimal import Decimal
from engine.application.forex_decision_evidence import bind_decision_evidence
from engine.application.forex_demo_dispatch_ledger import stake_de_valor
from engine.data.deriv_demo_readonly import DemoReadOnlySession
from engine.risk.manager import RiskManager


class ReservationPreparationError(ValueError):
    pass


async def prepare_demo_reservation(*,enabled=False,conn=None,quote_port=None,risk=None,
        evidence_provider=None,local_key=None,session_start_ms=None,control_session_id=None,
        min_payout_total=Decimal('1.75'),persistent_risk=False,extra_symbols=None,
        forex_symbols=None):
    base=dict(environment='demo',execution_allowed=False,purchase_allowed=False,orders_sent=0)
    if type(enabled) is not bool:
        raise ReservationPreparationError('strict_boolean_required')
    if not enabled:
        return dict(base,status='disabled')
    if type(persistent_risk) is not bool:
        raise ReservationPreparationError('strict_persistent_risk_flag_required')
    if persistent_risk and (session_start_ms is not None or control_session_id is not None):
        raise ReservationPreparationError('persistent_risk_rejects_caller_window')
    if (type(quote_port) is not DemoReadOnlySession or type(risk) is not RiskManager
            or not callable(evidence_provider) or type(local_key) is not bytes or len(local_key)<16):
        raise ReservationPreparationError('verified_local_reservation_dependencies_required')
    if type(min_payout_total) is not Decimal or not min_payout_total.is_finite() or not 1<=min_payout_total<=100:
        raise ReservationPreparationError('configured_payout_minimum_required')
    # Opt-in Driver v15 (ensaios em sintetico 24/7): extra_symbols ADITIVO,
    # propagado ao risk context e a reserva; default None = forex-only.
    if not (extra_symbols is None or (type(extra_symbols) is frozenset
            and all(type(s) is str for s in extra_symbols))):
        raise ReservationPreparationError('invalid_extra_symbols')
    # v22x37b (decisão registrada): forex_symbols ADITIVO sobre o
    # namespace frx (universo de 25); default None = 3 majors legado.
    if not (forex_symbols is None or (type(forex_symbols) is frozenset
            and all(type(s) is str and s.startswith('frx')
                    for s in forex_symbols))):
        raise ReservationPreparationError('invalid_forex_symbols')
    def bind():
        args=evidence_provider()
        if type(args) is not dict or 'conn' in args:
            raise ReservationPreparationError('current_evidence_provider_required')
        dec_id=args.get('decision_id')
        row_stake=conn.execute('SELECT stake FROM decisions WHERE id=?',(dec_id,)).fetchone() if type(dec_id) is int else None
        if row_stake is None:
            raise ReservationPreparationError('persisted_decision_missing')
        try:
            stake=stake_de_valor(row_stake[0])
        except ValueError:
            raise ReservationPreparationError('invalid_stake')
        cfg=getattr(risk,'forex_cfg',None)
        if cfg is not None:
            try:
                cfg_stake=stake_de_valor(cfg.stake_usd)
            except ValueError:
                raise ReservationPreparationError('invalid_stake')
            if cfg_stake!=stake:
                raise ReservationPreparationError('stake_cfg_diverge_decisao')
        args=dict(args,stake_usd=stake)
        return bind_decision_evidence(conn=conn,extra_symbols=extra_symbols,
                                      forex_symbols=forex_symbols,**args)
    before=bind()
    handle=await quote_port._prepare_reservation_quote(symbol=before.symbol,direction=before.direction)
    after=bind()
    if (before.decision_id,before.signal_id,before.decision_digest,before.entry_ms)!=(
            after.decision_id,after.signal_id,after.decision_digest,after.entry_ms):
        raise ReservationPreparationError('binding_changed_during_quote')
    row=tuple(json.loads(after.canonical_json)['persisted_row'])
    _ctx_box={}
    def reserve(pid,scopes):
        # No await between final session check and this atomic local reservation.
        context=None
        start=session_start_ms;sid=control_session_id
        if persistent_risk:
            from engine.risk.forex_persistent_session import load_or_create_risk_context
            context=load_or_create_risk_context(conn,pair_scopes=scopes,now_ms=after.checked_ms,
                extra_symbols=extra_symbols,forex_symbols=forex_symbols)
            start=context.session_start_ms;sid=context.control_session_id
            _ctx_box['context']=context
        extra={'expected_risk_context':context} if context is not None else {}
        return risk.reserve_forex_intent(conn,pair_scopes=scopes,session_start_ms=start,
            day_start_ms=after.checked_ms//86400000*86400000,symbol=after.symbol,
            decision_id=after.decision_id,proposal_id=pid,created_ms=after.checked_ms,
            control_session_id=sid,expected_decision_row=row,extra_symbols=extra_symbols,
            forex_symbols=forex_symbols,**extra)
    quote_port._consume_reservation_quote(handle,symbol=after.symbol,direction=after.direction,
        local_key=local_key,reserve=reserve,min_payout_total=min_payout_total)
    # v22x36f (DRY 1149): o risk context DA RESERVA volta no resultado
    # (chave aditiva; None sem persistent_risk) para o dispatch da borda
    # NAO recarregar DDL/PRAGMA dentro da janela de frescor de 2s da
    # intent - corrida da virada 11:59:59-12:00 (fresh_exact_intent).
    return dict(base,status='local_intent_reserved_no_dispatch',decision_id=after.decision_id,
        evidence_digest=after.evidence_digest,needs_dispatch_and_reconciliation=True,
        risk_context=_ctx_box.get('context'))


def _bind_multi(conn, risk, evidence_provider, extra_symbols, forex_symbols,
                evidencia_timeout_s=None):
    """Aditivo (item 8): mesma montagem do bind() de prepare_demo_reservation."""
    args=evidence_provider()
    if type(args) is not dict or 'conn' in args:
        raise ReservationPreparationError('current_evidence_provider_required')
    dec_id=args.get('decision_id')
    row_stake=conn.execute('SELECT stake FROM decisions WHERE id=?',(dec_id,)).fetchone() if type(dec_id) is int else None
    if row_stake is None:
        raise ReservationPreparationError('persisted_decision_missing')
    try:
        stake=stake_de_valor(row_stake[0])
    except ValueError:
        raise ReservationPreparationError('invalid_stake')
    cfg=getattr(risk,'forex_cfg',None)
    if cfg is not None:
        try:
            cfg_stake=stake_de_valor(cfg.stake_usd)
        except ValueError:
            raise ReservationPreparationError('invalid_stake')
        if cfg_stake!=stake:
            raise ReservationPreparationError('stake_cfg_diverge_decisao')
    args=dict(args,stake_usd=stake)
    # Bug 25: evidencia com deadline medido. O bind e sincrono sobre
    # a conexao compartilhada (abandonar em thread corromperia o
    # estado); o teto duro aqui e de DECISAO: bind que estourou
    # descarta a cotacao/reserva (fail-closed, sem intent) em vez de
    # seguir com evidencia velha. busy_timeout curto da conexao
    # limita a espera de lock dentro do bind.
    try:
        import asyncio as _aio
        _t0=_aio.get_running_loop().time()
        _agora=lambda: _aio.get_running_loop().time()
    except RuntimeError:
        _t0=time.monotonic()
        _agora=time.monotonic
    bound=bind_decision_evidence(conn=conn,extra_symbols=extra_symbols,
                                  forex_symbols=forex_symbols,**args)
    if evidencia_timeout_s is not None and (
            _agora()-_t0>float(evidencia_timeout_s)):
        raise ReservationPreparationError('evidence_deadline')
    return bound


async def prepare_quote_multi(*,conn=None,quote_port=None,risk=None,evidence_provider=None,
        extra_symbols=None,forex_symbols=None,evidencia_timeout_s=None,
        quote_timeout_s=None):
    """Aditivo (item 8), fase A0 da borda multi: SO a cotacao (rede) guardada no
    dicionario de recibos por handle. NAO reserva nada, NAO cria intent. Devolve
    dict(handle, recebido_mono, ident) onde ident identifica a decisao vinculada."""
    if (type(quote_port) is not DemoReadOnlySession or type(risk) is not RiskManager
            or not callable(evidence_provider)):
        raise ReservationPreparationError('verified_local_reservation_dependencies_required')
    before=_bind_multi(conn,risk,evidence_provider,extra_symbols,forex_symbols,
                       evidencia_timeout_s=evidencia_timeout_s)
    _quote=quote_port._prepare_reservation_quote_multi(symbol=before.symbol,direction=before.direction)
    if quote_timeout_s is not None:
        from engine.application.ciclo_deadline import (
            aguardar_com_deadline_duro)
        handle,recebido=await aguardar_com_deadline_duro(
            _quote,timeout_s=float(quote_timeout_s))
    else:
        handle,recebido=await _quote
    return dict(handle=handle,recebido_mono=recebido,
                ident=(before.decision_id,before.signal_id,before.decision_digest,before.entry_ms),
                symbol=before.symbol,direction=before.direction)


def reserve_from_quote_multi(*,conn=None,quote_port=None,risk=None,evidence_provider=None,
        local_key=None,cotacao=None,min_payout_total=Decimal('1.75'),
        extra_symbols=None,forex_symbols=None,evidencia_timeout_s=None):
    """Aditivo (item 8), fase A1 da borda multi: bind NOVO (checked_ms fresco, o
    created_ms da intent nasce aqui) + consume do recibo deste handle + reserva
    local atomica, tudo sincrono (sem await). Mesmo retorno de
    prepare_demo_reservation com persistent_risk=True."""
    if (type(quote_port) is not DemoReadOnlySession or type(risk) is not RiskManager
            or not callable(evidence_provider) or type(local_key) is not bytes or len(local_key)<16):
        raise ReservationPreparationError('verified_local_reservation_dependencies_required')
    if type(min_payout_total) is not Decimal or not min_payout_total.is_finite() or not 1<=min_payout_total<=100:
        raise ReservationPreparationError('configured_payout_minimum_required')
    if type(cotacao) is not dict or 'handle' not in cotacao or 'ident' not in cotacao:
        raise ReservationPreparationError('cotacao_multi_required')
    after=_bind_multi(conn,risk,evidence_provider,extra_symbols,forex_symbols,
                      evidencia_timeout_s=evidencia_timeout_s)
    if cotacao['ident']!=(after.decision_id,after.signal_id,after.decision_digest,after.entry_ms):
        raise ReservationPreparationError('binding_changed_during_quote')
    row=tuple(json.loads(after.canonical_json)['persisted_row'])
    _ctx_box={}
    def reserve(pid,scopes):
        from engine.risk.forex_persistent_session import load_or_create_risk_context
        context=load_or_create_risk_context(conn,pair_scopes=scopes,now_ms=after.checked_ms,
            extra_symbols=extra_symbols,forex_symbols=forex_symbols)
        _ctx_box['context']=context
        return risk.reserve_forex_intent(conn,pair_scopes=scopes,session_start_ms=context.session_start_ms,
            day_start_ms=after.checked_ms//86400000*86400000,symbol=after.symbol,
            decision_id=after.decision_id,proposal_id=pid,created_ms=after.checked_ms,
            control_session_id=context.control_session_id,expected_decision_row=row,
            extra_symbols=extra_symbols,forex_symbols=forex_symbols,
            expected_risk_context=context)
    quote_port._consume_reservation_quote_multi(cotacao['handle'],symbol=after.symbol,direction=after.direction,
        local_key=local_key,reserve=reserve,min_payout_total=min_payout_total)
    return dict(environment='demo',execution_allowed=False,purchase_allowed=False,orders_sent=0,
        status='local_intent_reserved_no_dispatch',decision_id=after.decision_id,
        evidence_digest=after.evidence_digest,needs_dispatch_and_reconciliation=True,
        risk_context=_ctx_box.get('context'))

