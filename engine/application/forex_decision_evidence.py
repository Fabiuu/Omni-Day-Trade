"""Preparatory evidence binding only. No client, reservation or execution grant.

Source receipts and policy TTLs are caller-grounded observations, not provider
identity/authenticity proof. A frozen binding never sets purchase_allowed=True.
"""
from dataclasses import dataclass,field
from decimal import Decimal
import hashlib
import json
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.directional_selection import select
from engine.agents.forex_role_pipeline import prepare_role_readings,apply_role_confidence
from engine.application.forex_decision_quote import _decision

# frente 1: os 11 agentes votam; nenhum papel e so controle.
VOTERS=tuple(AGENT_IDS)


class EvidenceBindingError(ValueError):
    pass


def _int(value):
    return type(value) is int and 0<value<=2**53


def _mono(value):
    import math
    return type(value) in (int,float) and not isinstance(value,bool) and math.isfinite(value)


@dataclass(frozen=True)
class SourceStamp:
    role: str
    source_ref: str
    as_of_ms: int
    expires_ms: int


@dataclass(frozen=True)
class BoundDecisionEvidence:
    decision_id: int
    signal_id: int
    symbol: str
    direction: str
    checked_ms: int
    entry_ms: int
    decision_digest: str
    evidence_digest: str
    canonical_json: str
    execution_allowed: bool = field(default=False,init=False)
    purchase_allowed: bool = field(default=False,init=False)


def _forced_entry_persistida(conn, row, prova):
    # v22x4 hotfix 9b (Driver, hipotese confirmada; dono
    # 03:17:22): a entrada FORCADA do perfil DEMO 96 nao reproduz no
    # select normal (no_quorum). Aceita a decisao persistida SO com:
    # prova do caller {'conta':'DEMO','lado':CALL|PUT} (runner
    # verificou account_type=demo na API + flag), lado declarado ==
    # lado persistido e reasons da PROPRIA linha com "quorum=nao"
    # (auto-prova do banco; SELECT separado para nao tocar o contrato
    # de 9 colunas do dispatch ledger). Qualquer falha = False.
    try:
        if type(prova) is not dict:
            return False
        if prova.get('conta') != 'DEMO':
            return False
        lado = prova.get('lado')
        if lado not in ('CALL', 'PUT') or lado != row[4]:
            return False
        rows = conn.execute('SELECT reasons FROM decisions WHERE id=?',
                            (row[0],)).fetchall()
        if len(rows) != 1:
            return False
        # decisão registrada: as marcas vem da PROPRIA decisao gravada -
        # quorum=nao E a regra de desempate que escolheu o lado.
        _r = str(rows[0][0])
        return '"quorum=nao"' in _r and '"desempate=' in _r
    except Exception:
        return False


def _bind_decision_evidence(*,conn,decision_id,scope,records,received_mono,now_mono,
        source_stamps,role_inputs,now_ms,entry_ms,candle_asof_ms,dispatch_window,
        extra_symbols=None,cycle_anchor_mono=None,cycle_context=None,
        forced_quorum_demo96=None,forex_symbols=None,official_gate=None,
        vol_gate=None, tokei_factor=1.0, stake_usd):
    """No I/O except exact DB SELECT. Validate again at every later boundary.

    Timing reproduces existing runner's final60s/candle60s limits only.
    Does not prove previous prep/settlement history, source authenticity or
    grant permission. Existing selector owns quorum/margin; no policy copied.
    """
    # Opt-in Driver v15 (sintetico 24/7): extra_symbols ADITIVO, propagado a
    # decisao persistida, ao tokei e a selecao; default None = forex-only.
    if not (extra_symbols is None or (type(extra_symbols) is frozenset
            and all(type(s) is str for s in extra_symbols))):
        raise EvidenceBindingError('invalid_extra_symbols')
    # v22x37b (decisão registrada): forex_symbols ADITIVO sobre o
    # namespace frx (universo de 25); default None = contrato legado.
    if not (forex_symbols is None or (type(forex_symbols) is frozenset
            and all(type(s) is str and s.startswith('frx')
                    for s in forex_symbols))):
        raise EvidenceBindingError('invalid_forex_symbols')
    if type(stake_usd) is not Decimal or not stake_usd.is_finite() or stake_usd<=0:
        raise EvidenceBindingError('invalid_stake')
    valid_times=all(_int(v) for v in (now_ms,entry_ms,candle_asof_ms))
    # v22d (decisão registrada, opcao B; registro:19; dono
    # 09:31:29/09:31:47): com cycle_context o DISPATCH vale na borda
    # planejada E ate E+5s INCLUSIVE (Driver reproduziu CALL aceito em
    # E+20s); o runner passa cycle_context em TODOS os perfis. Sem
    # cycle_context o default legado de 60s fica intacto. Reserva
    # pre-entry intacta (60s).
    in_window=valid_times and (((entry_ms<=now_ms<=entry_ms+5000) if cycle_context is not None else (entry_ms<=now_ms<entry_ms+60000)) if dispatch_window else (0<entry_ms-now_ms<=60000))
    if not in_window or not 0<=now_ms-candle_asof_ms<=60000:
        raise EvidenceBindingError('final_timing_invalid')
    row=_decision(conn,decision_id,extra_symbols=extra_symbols,
                  forex_symbols=forex_symbols,stake_usd=stake_usd)
    if (type(scope) is not dict or scope.get('decision_id')!=str(row[0])
            or scope.get('signal_id')!=str(row[1]) or scope.get('symbol')!=row[2]
            or not _int(scope.get('evidence_asof_ms')) or scope['evidence_asof_ms']>now_ms):
        raise EvidenceBindingError('exact_persisted_scope_mismatch')
    if type(records) is not dict or set(records)-set(VOTERS):
        raise EvidenceBindingError('unknown_voter_role')
    if type(source_stamps) is not tuple or not all(type(s) is SourceStamp for s in source_stamps):
        raise EvidenceBindingError('typed_source_receipts_required')
    stamps={s.role:s for s in source_stamps}
    available={k for k,v in records.items() if type(v) is dict and v.get('status')=='available'}
    if len(stamps)!=len(source_stamps) or set(stamps)!=available:
        raise EvidenceBindingError('source_receipt_roles_mismatch')
    for s in source_stamps:
        if (type(s.source_ref) is not str or not s.source_ref or len(s.source_ref)>256
                or not _int(s.as_of_ms) or not _int(s.expires_ms)
                or not s.as_of_ms<=now_ms<=s.expires_ms):
            raise EvidenceBindingError('source_receipt_unavailable_or_expired')
    if (type(role_inputs) is not dict or set(role_inputs)!={'events','broker_market_open','usd_context','max_age_s'}):
        raise EvidenceBindingError('current_context_readings_required')
    readings=prepare_role_readings(enabled=True,symbol=row[2],as_of_epoch=now_ms/1000,extra_symbols=extra_symbols,official_gate=official_gate,vol_gate=vol_gate,tokei_factor=tokei_factor,conta={'demo':'DEMO','real':'REAL'}.get(scope.get('environment') if type(scope) is dict else None),**role_inputs)
    if readings['block_new_entries']:
        _err=EvidenceBindingError('tokei_blocked')
        _err.guard_reason_code=(readings.get('readings',{})
            .get('entry_timer',{}).get('reason_code'))
        raise _err
    if cycle_context is not None:
        # v22d (registro:19 achado 2 + contrato): identidade de ciclo
        # VINCULADA a esta evidencia — compara de verdade no dispatch.
        if type(cycle_context) is not dict:
            raise EvidenceBindingError('invalid_cycle_context')
        cid=cycle_context.get('cycle_id');cur=cycle_context.get('current_cycle_id')
        if (type(cid) is not str or not cid or cid!=cur):
            raise EvidenceBindingError('cycle_id_mismatch')
        if cycle_context.get('planned_entry_ms')!=entry_ms:
            raise EvidenceBindingError('cycle_entry_mismatch')
        ep=cycle_context.get('anchor_candle_close_epoch')
        if not _int(ep) or ep<=0:
            raise EvidenceBindingError('cycle_anchor_epoch_required')
        am=cycle_context.get('anchor_mono');bm=cycle_context.get('boundary_mono')
        if (not _mono(am) or not _mono(bm) or am>bm):
            raise EvidenceBindingError('invalid_cycle_clock')
        vci=cycle_context.get('vote_cycle_ids')
        if type(vci) is not dict:
            raise EvidenceBindingError('invalid_cycle_context')
        for role,rec in records.items():
            if type(rec) is dict and rec.get('status')=='available' and vci.get(role)!=cid:
                raise EvidenceBindingError('cycle_id_mismatch')
    # v22x4 hotfix 9b-4 (decisão registrada): na entrada forcada DEMO 96
    # o binder NAO refaz a selecao - valida contra a decisao gravada
    # (perfil demo96 + quorum=nao/desempate nas reasons da propria
    # linha + DEMO autenticado provado pelo caller). Demais decisoes:
    # re-selecao de conferencia intacta.
    _forced = _forced_entry_persistida(conn, row, forced_quorum_demo96)
    if _forced:
        selection = None
    else:
        args=dict(trusted_scope=scope,eligible_symbols=frozenset({row[2]}),received_mono=received_mono,
            now_mono=now_mono,policy_weights=tuple((a,'1') for a in AGENT_IDS),profile='forex_v1',trusted_stake=stake_usd,
            extra_symbols=extra_symbols,cycle_anchor_mono=cycle_anchor_mono,
            **{k:scope.get(k) for k in ('weight_version','config_version','memory_version')})
        selection=select(records,**args)
        if selection.result not in {'CALL','PUT'} or selection.result!=row[4]:
            raise EvidenceBindingError('persisted_direction_selection_mismatch')
    _direcao_efetiva = row[4] if _forced else selection.result
    # Atlas remains non-directional. Unavailable USD context stays explicitly unavailable.
    winning=[v['confidence'] for v in records.values()
        if v.get('status')=='available' and v.get('action')==_direcao_efetiva]
    confidence=(sum(winning)/len(winning)) if winning else None
    if confidence is None:
        # forcada sem nenhum voto no lado: ajuste atlas pulado (None)
        adjusted = None
    else:
        adjusted=apply_role_confidence(enabled=True,usd_context=role_inputs['usd_context'],symbol=row[2],
            direction=_direcao_efetiva,confidence=confidence,max_adjustment=.05,
            as_of_epoch=now_ms/1000,max_age_s=role_inputs['max_age_s'])
    payload=dict(scope=scope,persisted_row=row,records=records,received_mono=received_mono,
        cycle_id=(cycle_context or {}).get('cycle_id'),
        checked_mono=now_mono,checked_ms=now_ms,entry_ms=entry_ms,candle_asof_ms=candle_asof_ms,
        sources=[dict(role=s.role,source_ref=s.source_ref,as_of_ms=s.as_of_ms,expires_ms=s.expires_ms)
            for s in sorted(source_stamps,key=lambda s:s.role)],role_inputs=role_inputs,
        readings=readings,atlas=adjusted,selector_result=_direcao_efetiva,
        quorum_forcado=_forced,
        selector_version=(None if _forced else selection.version),execution_allowed=False,purchase_allowed=False)
    if dispatch_window:payload['phase']='dispatch'
    canonical=json.dumps(payload,allow_nan=False,sort_keys=True,separators=(',',':'))
    digest=hashlib.sha256(json.dumps(row,allow_nan=False,separators=(',',':')).encode()).hexdigest()
    return BoundDecisionEvidence(row[0],row[1],row[2],row[4],now_ms,entry_ms,digest,
        hashlib.sha256(canonical.encode()).hexdigest(),canonical)


def bind_decision_evidence(**kwargs):
    """Original preparatory final60s window, NEVER dispatch timing."""
    return _bind_decision_evidence(**kwargs,dispatch_window=False)


def bind_dispatch_evidence(**kwargs):
    """Separate post-boundary60s gate from existing host entry rule.

    Revalidates current sources/votes/readings and exact persisted decision.
    Does not prove prep15min, quote freshness, risk or authority by itself.
    No early write and no late catch-up. This function sends nothing.
    """
    return _bind_decision_evidence(**kwargs,dispatch_window=True)
