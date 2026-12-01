"""Per-agent settlement memory mirror; never fabricates votes or outcomes.

One JSON record per (contract, agent): the REAL exported vote/control of the
cycle that opened the contract, joined with the verified DEMO settlement
(profit_table evidence already applied to the ledger). Deterministic identity
'op:<cid>:<agent>' makes reconcile replay idempotent; a changed payload for
the same identity is a conflict, never a silent overwrite.

Records are learning data for later cycles, not proof of orders and never an
input to dispatch. Controls (entry_timer, analyst_context_score) are stored
as agent_kind='control' with their real exported reading, never as votes.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile

from engine.storage.forex_operation_json import _FOREX_SYMBOLS, _valid_extra_symbols
from engine.ops.linkguard import is_link

# v22x32 (registro): 'input_refs' entrou no export do agente
# (280ccee, decisão registrada) e a allowlist rejeitava - o settlement
# financeiro aplicava e a persistencia das memorias morria com
# invalid_vote_key DEPOIS (RC 1). A chave acompanha a regra ja
# aprovada do export; o tamanho segue limitado por _bounded_json.
_VOTE_KEYS = frozenset((
    'direction', 'confidence', 'rationale', 'model', 'latency_s',
    'status', 'reason_code', 'reason_detail', 'input_snapshot',
    'input_refs',
    # decisão registrada: chaves aditivas que o export de votos ja emite
    # (rota real, uso do provedor, diagnostico de voto invalido ou
    # truncado). Chave fora desta lista segue fail-closed.
    'rota_real', 'uso_provedor', 'rationale_truncada_de',
    'invalid_class', 'invalid_motivo', 'invalid_origem',
    'invalid_provedor', 'falha_clara',
    # update1 (causa PROVADA pelo Driver 30/11: agent_memory_persist_failed
    # em TODO settlement do instalado): o perfil do launcher liga
    # ODT_MOTIVO_VOTO=1 e ODT_VOTOS_LOG_REAL=1, e o export emite 'motivo'
    # (vocabulario fechado de motivo_voto) e 'model_configurado' (modelo
    # configurado quando 'model' vira a rota real). A allowlist ficou
    # para tras do export - mesmo padrao das aditivas acima. Ambas
    # seguem passando pelo _bounded_json.
    'motivo', 'model_configurado'))
_MAX_PAYLOAD_BYTES = 16384


def _bounded_json(value, label):
    try:
        payload = json.dumps(value, sort_keys=True, ensure_ascii=False,
                             allow_nan=False).encode('utf-8')
    except (TypeError, ValueError):
        raise ValueError('invalid_' + label)
    if len(payload) > _MAX_PAYLOAD_BYTES:
        raise ValueError(label + '_too_large')
    return json.loads(payload.decode('utf-8'))


def normalize_agent_settlement(record, *, extra_symbols=None):
    fields = {'schema_version', 'memory_id', 'conta', 'operation_id',
              'contract_id', 'cycle_id', 'symbol', 'direction',
              'decided_at', 'settled_at', 'result', 'profit', 'agent',
              'agent_kind', 'vote', 'control', 'provenance', 'code_hash'}
    # v22x36f-2 (decisão registrada): 'regime' e 'indicators' (Kairo) sao
    # campos ADITIVOS opcionais - memorias antigas sem eles seguem
    # validas; a semelhanca usa par+direcao+regime quando ha amostra.
    # v22x36f grafico 2/4: 'chart_signals'/'chart_last_candle' tambem
    # sao ADITIVOS opcionais (so existem com ODT_GRAFICO=1).
    # decisão registrada: 'troca_payout' (de->para) marca a memoria de um voto
    # dado em outro par e liquidado no par comprado pela troca por payout.
    optional = {'regime', 'indicators', 'chart_signals',
                'chart_last_candle', 'troca_payout'}
    if (type(record) is not dict or not fields <= set(record)
            or set(record) - fields - optional):
        raise ValueError('invalid_agent_memory_fields')
    r = dict(record)
    if type(r['schema_version']) is not int or r['schema_version'] != 1:
        raise ValueError('invalid_schema')
    if (type(r['memory_id']) is not str
            or re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', r['memory_id']) is None):
        raise ValueError('invalid_memory_id')
    # v22x37zl (decisão registrada, A): conta REAL so com proveniencia propria
    # real_verified; REAL com demo_verified segue recusado (demo_only).
    if r['conta'] == 'REAL' and r.get('provenance') == 'real_verified':
        pass
    elif r['conta'] != 'DEMO':
        raise ValueError('demo_only')
    if (type(r['operation_id']) is not str
            or re.fullmatch(r'op:[0-9]{1,20}', r['operation_id']) is None):
        raise ValueError('invalid_operation_id')
    if r['memory_id'] != r['operation_id'] + ':' + str(r['agent']):
        raise ValueError('memory_identity_mismatch')
    if type(r['contract_id']) is not int or r['contract_id'] <= 0:
        raise ValueError('invalid_contract_id')
    if r['operation_id'] != 'op:' + str(r['contract_id']):
        raise ValueError('operation_contract_mismatch')
    if type(r['cycle_id']) is not str or not 3 <= len(r['cycle_id']) <= 96:
        raise ValueError('invalid_cycle_id')
    if not _valid_extra_symbols(extra_symbols):
        raise ValueError('invalid_extra_symbols')
    if (r['symbol'] not in _FOREX_SYMBOLS
            and not (type(extra_symbols) is frozenset
                     and r['symbol'] in extra_symbols)):
        raise ValueError('invalid_symbol')
    if r['direction'] not in ('CALL', 'PUT'):
        raise ValueError('invalid_direction')
    for key in ('decided_at', 'settled_at'):
        if type(r[key]) is not int or not 0 < r[key] <= 2**53:
            raise ValueError('invalid_' + key)
    if r['settled_at'] < r['decided_at']:
        raise ValueError('settled_before_decided')
    if r['result'] not in ('win', 'loss', 'neutral'):
        raise ValueError('invalid_result')
    if (type(r['profit']) not in (int, float) or isinstance(r['profit'], bool)
            or not math.isfinite(r['profit'])
            or not -1000000 <= r['profit'] <= 1000000):
        raise ValueError('invalid_profit')
    r['profit'] = float(r['profit'])
    # Campos aditivos opcionais (decisão registrada): ausentes ou None =
    # sem dado (nunca inventado); presentes = validados e bounded.
    if 'regime' in r:
        if r['regime'] is None:
            r.pop('regime')
        elif (type(r['regime']) is not str
                or not 1 <= len(r['regime']) <= 64
                or re.fullmatch(r'[A-Za-z0-9_.:-]{1,64}', r['regime'])
                is None):
            raise ValueError('invalid_regime')
    if 'indicators' in r:
        if r['indicators'] is None:
            r.pop('indicators')
        elif type(r['indicators']) is not dict:
            raise ValueError('invalid_indicators')
        else:
            r['indicators'] = _bounded_json(r['indicators'], 'indicators')
    # v22x36f grafico 2/4: mesma disciplina dos indicators.
    for _campo in ('chart_signals', 'chart_last_candle'):
        if _campo in r:
            if r[_campo] is None:
                r.pop(_campo)
            elif type(r[_campo]) is not dict:
                raise ValueError('invalid_' + _campo)
            else:
                r[_campo] = _bounded_json(r[_campo], _campo)
    if 'troca_payout' in r:
        if r['troca_payout'] is None:
            r.pop('troca_payout')
        elif (type(r['troca_payout']) is not str
                or re.fullmatch(r'[A-Za-z0-9_]{1,32}->[A-Za-z0-9_]{1,32}',
                                r['troca_payout']) is None):
            raise ValueError('invalid_troca_payout')
    if type(r['agent']) is not str or not 1 <= len(r['agent']) <= 64:
        raise ValueError('invalid_agent')
    if r['agent_kind'] not in ('vote', 'control'):
        raise ValueError('invalid_agent_kind')
    if r['agent_kind'] == 'vote':
        if r['control'] is not None or type(r['vote']) is not dict:
            raise ValueError('vote_payload_required')
        if not set(r['vote']) <= _VOTE_KEYS:
            raise ValueError('invalid_vote_keys')
        r['vote'] = _bounded_json(r['vote'], 'vote')
    else:
        if r['vote'] is not None or type(r['control']) is not dict:
            raise ValueError('control_payload_required')
        r['control'] = _bounded_json(r['control'], 'control')
    if r['provenance'] != ('real_verified' if r['conta'] == 'REAL'
                           else 'demo_verified'):
        raise ValueError('invalid_provenance')
    if (type(r['code_hash']) is not str
            or re.fullmatch(r'[0-9a-f]{40}', r['code_hash']) is None):
        raise ValueError('invalid_code_hash')
    return json.loads(json.dumps(r, allow_nan=False))


def _path_for(directory, memory_id, conta='DEMO'):
    return (Path(directory) / conta
            / (hashlib.sha256(memory_id.encode('utf-8')).hexdigest() + '.json'))


def load_agent_settlement(directory, *, memory_id, extra_symbols=None,
                          conta='DEMO'):
    if (type(memory_id) is not str
            or re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', memory_id) is None):
        raise ValueError('invalid_memory_id')
    if conta not in ('DEMO', 'REAL'):
        raise ValueError('invalid_conta')
    root = Path(directory)
    part = root / conta
    path = part / (hashlib.sha256(memory_id.encode('utf-8')).hexdigest() + '.json')
    if is_link(root) or is_link(part) or is_link(path):
        raise ValueError('symlink_forbidden')
    try:
        with path.open('rb') as source:
            data = source.read(32769)
    except FileNotFoundError:
        return None
    if len(data) > 32768:
        raise ValueError('agent_memory_too_large')
    record = normalize_agent_settlement(json.loads(data),
                                        extra_symbols=extra_symbols)
    if record['memory_id'] != memory_id or record['conta'] != conta:
        raise ValueError('memory_identity_mismatch')
    return record


def save_agent_settlement(directory, record, *, extra_symbols=None):
    normalized = normalize_agent_settlement(record, extra_symbols=extra_symbols)
    root = Path(directory)
    part = root / normalized['conta']
    if is_link(root) or is_link(part):
        raise ValueError('symlink_forbidden')
    part.mkdir(parents=True, exist_ok=True)
    path = part / (hashlib.sha256(normalized['memory_id'].encode('utf-8')).hexdigest() + '.json')
    existing = load_agent_settlement(root, memory_id=normalized['memory_id'],
                                     extra_symbols=extra_symbols,
                                     conta=normalized['conta'])
    if existing is not None:
        if existing != normalized:
            raise ValueError('agent_memory_conflict')
        return path
    payload = (json.dumps(normalized, sort_keys=True, ensure_ascii=False,
                          allow_nan=False) + '\n').encode('utf-8')
    fd, temp = tempfile.mkstemp(prefix='.agentmem-', suffix='.tmp', dir=part)
    try:
        with os.fdopen(fd, 'wb') as target:
            target.write(payload)
            target.flush()
            os.fsync(target.fileno())
        try:
            os.link(temp, path)
        except FileExistsError:
            winner = load_agent_settlement(root, memory_id=normalized['memory_id'],
                                           extra_symbols=extra_symbols,
                                           conta=normalized['conta'])
            if winner != normalized:
                raise ValueError('agent_memory_conflict')
        if os.name != 'nt':
            directory_fd = os.open(part, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass
    return path
