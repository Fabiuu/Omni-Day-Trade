'''Snapshot JSON atomico da memoria DEMO (recusas e stats do supervisor); espelho local, nao substitui ledger nem autoriza ordens.'''

import json
import os
import re
import tempfile
import time
from pathlib import Path

from engine.application.forex_demo_refusal_log import DemoRefusalLog, create_demo_refusal_log
from engine.ops.linkguard import is_link


def normalize_memory_snapshot(record):
    if type(record) is not dict:
        raise ValueError('invalid_memory_fields')
    
    required_keys = {'schema_version', 'kind', 'conta', 'reasons', 'stats'}
    if set(record.keys()) != required_keys:
        raise ValueError('invalid_memory_fields')
    
    sv = record['schema_version']
    if type(sv) is not int or sv != 1:
        raise ValueError('invalid_schema')
    
    k = record['kind']
    if k not in ('refusals', 'stream_stats'):
        raise ValueError('invalid_kind')
    
    c = record['conta']
    if c != 'DEMO':
        raise ValueError('invalid_conta')
    
    if k == 'refusals':
        reasons = record['reasons']
        stats = record['stats']
        
        if stats is not None:
            raise ValueError('invalid_stats')
        
        if type(reasons) is not dict:
            raise ValueError('invalid_reasons')
        
        for key in reasons:
            if type(key) is not str or re.fullmatch(r'[a-z0-9_]{1,64}', key) is None:
                raise ValueError('invalid_reasons')
        
        total = 0
        for key, value in reasons.items():
            if type(value) is not int:
                raise ValueError('invalid_reasons')
            # v22x4 (decisão registrada): com a rotacao do log, contagens e
            # total acumulados passam de 4096 (teto antigo do snapshot);
            # o teto agora e int32 (segue auditavel e limitado).
            if value < 1 or value > 2147483647:
                raise ValueError('invalid_reasons')
            total += value
        
        if total > 2147483647:
            raise ValueError('invalid_reasons')
        
        if len(reasons) > 64:
            raise ValueError('invalid_reasons')
    
    elif k == 'stream_stats':
        reasons = record['reasons']
        stats = record['stats']
        
        if reasons is not None:
            raise ValueError('invalid_reasons')
        
        if type(stats) is not dict:
            raise ValueError('invalid_stats')
        
        expected_keys = {'frames', 'rejected', 'reconnects'}
        if set(stats.keys()) != expected_keys:
            raise ValueError('invalid_stats')
        
        for key, value in stats.items():
            if type(value) is not int:
                raise ValueError('invalid_stats')
            if value < 0 or value > 2**53:
                raise ValueError('invalid_stats')
    
    return json.loads(json.dumps(record, allow_nan=False))


def save_memory_snapshot(directory, record):
    normalized = normalize_memory_snapshot(record)
    root = Path(directory)
    conta = normalized['conta']
    part = root / conta
    
    if is_link(root) or is_link(part):
        raise ValueError('symlink_forbidden')
    
    part.mkdir(parents=True, exist_ok=True)
    
    path = part / (normalized['kind'] + '.memory.json')
    
    payload = (json.dumps(normalized, sort_keys=True, ensure_ascii=False, allow_nan=False) + '\n').encode('utf-8')
    
    fd, temp = tempfile.mkstemp(prefix='.memory-', suffix='.tmp', dir=part)
    try:
        with os.fdopen(fd, 'wb') as target:
            target.write(payload)
            target.flush()
            os.fsync(target.fileno())
        # Windows: Defender/indexador/outro handle pode segurar o destino;
        # retenta 3x (100/200/300ms) antes de propagar o PermissionError.
        last = None
        for delay in (0, 0.1, 0.2, 0.3):
            if delay:
                time.sleep(delay)
            try:
                os.replace(temp, path)
                last = None
                break
            except PermissionError as exc:
                last = exc
        if last is not None:
            raise last
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass
    
    if os.name != 'nt':
        dir_fd = os.open(part, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    
    return path


def load_memory_snapshot(directory, *, conta, kind):
    if not isinstance(conta, str) or conta != 'DEMO':
        raise ValueError('invalid_conta')
    
    if kind not in ('refusals', 'stream_stats'):
        raise ValueError('invalid_kind')
    
    root = Path(directory)
    part = root / conta
    path = part / (kind + '.memory.json')
    
    if is_link(root) or is_link(part) or is_link(path):
        raise ValueError('symlink_forbidden')
    
    try:
        with open(path, 'rb') as f:
            data = f.read(32769)
    except FileNotFoundError:
        return None
    
    if len(data) > 32768:
        raise ValueError('memory_too_large')
    
    record = json.loads(data.decode('utf-8'))
    normalized = normalize_memory_snapshot(record)
    
    if normalized['kind'] != kind or normalized['conta'] != conta:
        raise ValueError('memory_identity_mismatch')
    
    return normalized


def snapshot_refusal_log(log):
    if type(log) is not DemoRefusalLog:
        raise ValueError('demo_refusal_log_required')
    
    return normalize_memory_snapshot({'schema_version': 1, 'kind': 'refusals', 'conta': 'DEMO', 'reasons': log.summary(), 'stats': None})


def restore_refusal_log(snapshot):
    normalized = normalize_memory_snapshot(snapshot)
    
    if normalized['kind'] != 'refusals':
        raise ValueError('memory_identity_mismatch')
    
    log = create_demo_refusal_log(enabled=True)
    
    for reason in sorted(normalized['reasons']):
        for _ in range(normalized['reasons'][reason]):
            log.record(reason=reason)
    
    return log


def snapshot_stream_stats(stats):
    if type(stats) is not dict:
        raise ValueError('invalid_stats')
    
    picked = {k: stats.get(k, 0) for k in ('frames', 'rejected', 'reconnects')}
    
    return normalize_memory_snapshot({'schema_version': 1, 'kind': 'stream_stats', 'conta': 'DEMO', 'reasons': None, 'stats': picked})


def stats_from_snapshot(snapshot):
    normalized = normalize_memory_snapshot(snapshot)
    
    if normalized['kind'] != 'stream_stats':
        raise ValueError('memory_identity_mismatch')
    
    return dict(normalized['stats'])


class DemoJsonRefusalMemoryContext:
    """Provedor de contexto de memoria do modo demo_json_v1 (ensaio 4, opt-in).

    v18 (registro:55): a flag --e4-memory-enabled liga memory_enabled nos
    agentes, mas o runner cria Orchestrator(conn=None) sem memory_context e o
    orchestrator BLOQUEIA todo agente com memoria ativa (orchestrator.py:268).
    Este provedor ocupa o MESMO atributo (orch.memory_context) com a mesma
    interface de MemoryContextBuilder.package, tendo como fonte de verdade o
    snapshot JSON persistido (pre-kill) mais as recusas vivas da sessao. O
    builder SQL nao se aplica ao runner: o ledger SQL nao existe nesse caminho
    (conn=None por desenho) e a memoria de referencia do ensaio e o snapshot
    demo_json_v1.

    Garantias: deterministico (mesmas entradas -> mesmo pacote), bounded com
    JSON SEMPRE VALIDO (reducao por campos, nunca corte de char cru),
    fail-closed em qualquer entrada invalida, sem relogio proprio (as_of vem
    do chamador). Conteudo e DADO de prompt (JSON sob guard), NUNCA instrucao
    nem ordem. Registra as entregas (delivered_roles) para o runner marcar
    memory_context_used por agente no cycle-log (decisão registrada, prova 3)."""

    VERSION = 'demo_json_v1'
    MAX_PACKAGE_BYTES = 4096

    def __init__(self, *, pre_snapshot, snapshot_sha256, live_summary,
                 results_summary=None):
        if pre_snapshot is not None:
            normalized = normalize_memory_snapshot(pre_snapshot)
            if normalized['kind'] != 'refusals':
                raise ValueError('memory_identity_mismatch')
            pre = normalized['reasons']
        else:
            pre = {}
        if snapshot_sha256 is not None:
            if (type(snapshot_sha256) is not str or
                    re.fullmatch(r'[0-9a-f]{64}', snapshot_sha256) is None):
                raise ValueError('invalid_memory_sha256')
        if not callable(live_summary):
            raise ValueError('live_summary_callable_required')
        # v22x36f (decisão registrada item 4): memoria de contexto com
        # RESULTADOS, nao so recusas. Kwarg ADITIVO: None = pacote
        # byte-identico ao contrato demo_json_v1.
        if results_summary is not None and not callable(results_summary):
            raise ValueError('results_summary_callable_required')
        self._pre = dict(sorted(pre.items()))
        self._sha = snapshot_sha256
        self._live_summary = live_summary
        self._results_summary = results_summary
        self._delivered = []

    @property
    def delivered_roles(self):
        return frozenset(role for role, _ in self._delivered)

    def package(self, *, role, scope, decision_id, as_of):
        if type(role) is not str or not role or len(role) > 60:
            raise ValueError('invalid_role')
        if type(scope) is not dict:
            raise ValueError('invalid_scope')
        if type(as_of) is not int:
            raise ValueError('invalid_as_of')
        live = self._live_summary()
        if type(live) is not dict:
            raise ValueError('invalid_live_summary')
        session = {}
        for key in live:
            value = live[key]
            if (type(key) is not str or
                    re.fullmatch(r'[a-z0-9_]{1,64}', key) is None or
                    type(value) is not int or value < 0):
                raise ValueError('invalid_live_summary')
            session[key] = value
        pkg = {
            'memory_version': self.VERSION,
            'conta': 'DEMO',
            'kind': 'refusals',
            'snapshot_sha256': self._sha,
            'snapshot_refusals': dict(self._pre),
            'session_refusals': dict(sorted(session.items())),
            'symbol': scope.get('symbol'),
            'duration_s': scope.get('duration_s'),
            'decision_id': str(decision_id),
            'as_of': as_of,
            'role': role,
        }
        # v22x36f (decisão registrada item 4): resultados reais liquidados
        # (DADOS JSON, nunca instrucao); entra so quando o chamador
        # fornece o resumo; invalido = fail-closed sem o campo.
        if self._results_summary is not None:
            res = self._results_summary()
            if type(res) is dict:
                try:
                    pkg['results'] = json.loads(json.dumps(
                        res, ensure_ascii=False, allow_nan=False,
                        sort_keys=True))
                except (TypeError, ValueError):
                    pass
        blob = json.dumps(pkg, ensure_ascii=False, allow_nan=False,
                          sort_keys=True, separators=(',', ':'))
        if (len(blob.encode('utf-8')) > self.MAX_PACKAGE_BYTES
                and type(pkg.get('results')) is dict
                and 'consolidado_diario' in pkg['results']):
            # O consolidado diario (opt-in) e o primeiro a sair: nunca
            # derruba os resultados que ja existiam no pacote.
            pkg['results'].pop('consolidado_diario', None)
            blob = json.dumps(pkg, ensure_ascii=False, allow_nan=False,
                              sort_keys=True, separators=(',', ':'))
        if len(blob.encode('utf-8')) > self.MAX_PACKAGE_BYTES:
            pkg.pop('results', None)
            blob = json.dumps(pkg, ensure_ascii=False, allow_nan=False,
                              sort_keys=True, separators=(',', ':'))
        if len(blob.encode('utf-8')) > self.MAX_PACKAGE_BYTES:
            pkg['session_refusals'] = {}
            blob = json.dumps(pkg, ensure_ascii=False, allow_nan=False,
                              sort_keys=True, separators=(',', ':'))
        if len(blob.encode('utf-8')) > self.MAX_PACKAGE_BYTES:
            pkg['snapshot_refusals'] = {}
            blob = json.dumps(pkg, ensure_ascii=False, allow_nan=False,
                              sort_keys=True, separators=(',', ':'))
        if len(blob.encode('utf-8')) > self.MAX_PACKAGE_BYTES:
            raise ValueError('memory_package_overflow')
        self._delivered.append((role, str(decision_id)))
        return pkg


def ler_recusas(work_root, *, dias_max=7):
    """Leitura somente-leitura das recusas DEMO para o painel: total e
    contagens por motivo (snapshot canonico) mais as fotos dos ultimos
    dias. Sem arquivo devolve total 0. Sem escrita, sem autoridade."""
    import json as _json
    base = Path(work_root) / 'refusals'
    snap = load_memory_snapshot(base, conta='DEMO', kind='refusals')
    motivos = dict(snap['reasons']) if snap else {}
    dias = {}
    pasta = base / 'DEMO' / 'dias'
    if pasta.is_dir() and not is_link(pasta):
        for arq in sorted(pasta.glob('????-??-??.json'))[-int(dias_max):]:
            try:
                d = _json.loads(arq.read_bytes()[:32768].decode('utf-8'))
                r = d.get('reasons')
                if type(r) is dict:
                    dias[arq.stem] = {k: v for k, v in r.items()
                                      if type(k) is str and type(v) is int}
            except (OSError, ValueError):
                continue
    return {'total': sum(motivos.values()), 'motivos': motivos,
            'dias': dias, 'authority': 'none'}
