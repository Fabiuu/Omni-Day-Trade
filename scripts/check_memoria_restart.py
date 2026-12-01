#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v22m2f7/f7b — teste 4 de aceitacao (decisão registrada; reforcos do
Driver + decisão registrada): verificador SOMENTE LEITURA da memoria DEMO
entre reaberturas do app.

Confere, sem NUNCA escrever/apagar/podar nada:
  1. SQLite integro (PRAGMA integrity_check) — inclusive depois de
     kill -9 (WAL quente: leitura mode=ro);
  2. linhas PRESERVADAS: contagem por tabela nunca diminui vs o
     snapshot da fase anterior (--expect-min) e, nas tabelas
     append-only, TODA linha pre-existente segue presente e IDENTICA
     (hash por linha — nao so contagem, decisão registrada);
  3. estado dos agentes preservado: chaves (agent_name, regime) nunca
     somem e wins+losses nunca diminuem; chaves de engine_state nunca
     somem;
  4. tag conta=DEMO: todo payload do journal que carrega 'conta' tem
     'DEMO' (--require-memory);
  5. baseline NAO vazio (--require-memory): memoria habilitada de
     verdade — snapshot DEMO de recusas valido (stream_stats so e
     validado se presente: este runner nao tem supervisor de stream),
     todas as tabelas presentes e pelo menos --min-signals/--min-votes
     linhas (default 1/1: um ciclo real avaliado gera no minimo 1
     signal e 1 vote do painel; N maior dependeria de trade aprovado,
     que o gate pode vetar).

f7c (decisão registrada): baseline lida com o runner VIVO pede snapshot
consistente. O run.sqlite do runner NAO esta em WAL (abre com
isolation_level=None + PRAGMA synchronous=FULL, journal de rollback
padrao), entao o equivalente ao BEGIN imediato/backup API pedido e:
TODAS as leituras dentro de UMA unica transacao BEGIN...END na
conexao mode=ro (SHARED, visao consistente entre tabelas, sem ler
meio-escrito) com busy timeout + tentativas, para nunca colidir com
o COMMIT do ciclo nem derrubar o runner.

Saida: UMA linha JSON (status memory_ok | memory_corrupt |
memory_regressed) + rc 0/4/5. Sem segredos, sem valores de sessao.
"""
import argparse
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TABELAS = ('signals', 'votes', 'decisions', 'orders', 'agent_scores',
           'journal', 'engine_state')
# AUTOINCREMENT id: so crescem; toda linha antiga deve seguir identica.
APPEND_ONLY = ('signals', 'votes', 'decisions', 'orders', 'journal')
# Atualizadas in-place: chaves preservadas, valores monotonicos.
SNAPSHOT_KINDS = ('refusals', 'stream_stats')


def _sha(linha):
    return hashlib.sha256(repr(tuple(linha)).encode('utf-8')).hexdigest()


def _contagens(conn):
    out = {}
    for t in TABELAS:
        try:
            out[t] = conn.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0]
        except sqlite3.Error:
            out[t] = None  # tabela ainda nao criada neste work_root
    return out


def _row_hashes(conn):
    out = {}
    for t in APPEND_ONLY:
        try:
            linhas = conn.execute('SELECT * FROM ' + t).fetchall()
            out[t] = sorted(_sha(l) for l in linhas)
        except sqlite3.Error:
            out[t] = None
    return out


def _keyed(conn):
    out = {'agent_scores': None, 'engine_state': None}
    try:
        out['agent_scores'] = {
            '%s|%s' % (a, r): w + l
            for a, r, w, l in conn.execute(
                'SELECT agent_name, regime, wins, losses '
                'FROM agent_scores')}
    except sqlite3.Error:
        pass
    try:
        out['engine_state'] = sorted(
            k for (k,) in conn.execute('SELECT key FROM engine_state'))
    except sqlite3.Error:
        pass
    return out


def _conta_demo_ok(conn):
    """Todo payload do journal com chave 'conta' tem valor 'DEMO'.
    Detalhe so com contagens (nunca conteudo de payload)."""
    try:
        linhas = conn.execute(
            "SELECT payload FROM journal WHERE payload LIKE '%conta%'"
        ).fetchall()
    except sqlite3.Error:
        return None
    conferidos = 0
    for (payload,) in linhas:
        try:
            obj = json.loads(payload)
        except (ValueError, TypeError):
            continue
        if type(obj) is dict and 'conta' in obj:
            conferidos += 1
            if obj.get('conta') != 'DEMO':
                return False
    return True


def verificar(db_path, work_root, expect_min, require_memory=False,
              min_signals=1, min_votes=1):
    """Retorna (status, detalhe). NUNCA escreve no DB nem no work_root."""
    det = {'db_path': str(db_path), 'work_root': str(work_root)}
    conn = None
    ultimo_erro = None
    for _tentativa in range(3):  # busy transitario: commit do ciclo
        try:
            conn = sqlite3.connect('file:%s?mode=ro' % db_path,
                                   uri=True, timeout=10)
            break
        except sqlite3.Error as exc:
            ultimo_erro = exc
            time.sleep(1)
    if conn is None:
        return 'memory_corrupt', dict(det, integrity='open_failed',
                                      error_class=type(
                                          ultimo_erro).__name__)
    try:
        # UMA transacao de leitura: snapshot consistente entre tabelas
        # mesmo com o runner vivo (f7c, decisão registrada).
        conn.execute('BEGIN')
        try:
            try:
                r = conn.execute('PRAGMA integrity_check').fetchone()
                det['integrity'] = 'ok' if r and r[0] == 'ok' else 'failed'
            except sqlite3.Error as exc:
                det['integrity'] = 'failed'
                det['integrity_error_class'] = type(exc).__name__
            if det['integrity'] != 'ok':
                return 'memory_corrupt', det
            det['counts'] = _contagens(conn)
            det['row_hashes'] = _row_hashes(conn)
            det['keyed'] = _keyed(conn)
            conta = _conta_demo_ok(conn)
            det['conta_demo'] = conta
        finally:
            conn.execute('END')
    finally:
        conn.close()
    # f7b (Driver lacuna 2): tabela que vira None REPROVA quando a
    # memoria e exigida — ausencia nao e "ainda nao criada".
    if require_memory:
        ausentes = [t for t, n in det['counts'].items()
                    if not type(n) is int]
        if ausentes:
            det['tabelas_ausentes'] = ausentes
            return 'memory_corrupt', det
    # f7b (decisão registrada): tag conta=DEMO em todos os trades.
    if require_memory and conta is False:
        det['conta_demo_violation'] = True
        return 'memory_corrupt', det
    # Snapshots JSON da memoria DEMO pelo loader do proprio app.
    from engine.storage.forex_demo_memory_json import load_memory_snapshot
    snaps = {}
    for kind in SNAPSHOT_KINDS:
        try:
            snap = load_memory_snapshot(Path(work_root) / 'refusals',
                                        conta='DEMO', kind=kind)
            snaps[kind] = 'absent' if snap is None else 'valid'
        except Exception as exc:
            snaps[kind] = 'invalid:' + type(exc).__name__
    det['snapshots'] = snaps
    if any(v.startswith('invalid') for v in snaps.values()):
        return 'memory_corrupt', det
    # f7b/f7c (Driver lacuna 1): com memoria exigida, o snapshot de
    # RECUSAS (a memoria persistida real DESTE runner — gravado ao vivo
    # a cada recusa, via DemoRefusalLog) precisa existir e validar.
    # stream_stats NAO e exigido: so o supervisor de stream o grava e
    # este runner nao o tem — exigir seria falso VERMELHO; se presente,
    # ja foi validado acima.
    if require_memory and snaps.get('refusals') != 'valid':
        det['snapshots_ausentes'] = snaps
        return 'memory_regressed', det
    # f7b (decisão registrada): baseline NAO vazio de um ciclo real.
    if require_memory:
        faltou = {}
        for t, minimo in (('signals', min_signals),
                          ('votes', min_votes)):
            n = det['counts'].get(t)
            if not (type(n) is int and n >= minimo):
                faltou[t] = {'minimo': minimo, 'atual': n}
        if faltou:
            det['baseline_vazio'] = faltou
            return 'memory_regressed', det
    # Preservacao vs a fase anterior.
    if expect_min is not None:
        regrediu = {}
        for t, anterior in expect_min.get('counts', {}).items():
            atual = det['counts'].get(t)
            if type(anterior) is int and type(atual) is int \
                    and atual < anterior:
                regrediu[t] = {'antes': anterior, 'depois': atual}
        # f7b (decisão registrada): hash das linhas pre-existentes antes e
        # depois — TODA linha da fase anterior segue presente/identica.
        for t, antes in (expect_min.get('row_hashes') or {}).items():
            if antes is None:
                continue
            depois = (det['row_hashes'] or {}).get(t)
            if depois is None:
                regrediu['rows_' + t] = 'tabela_perdida'
                continue
            perdidas = [h for h in antes if h not in depois]
            if perdidas:
                regrediu['rows_' + t] = {
                    'linhas_perdidas_ou_alteradas': len(perdidas)}
        # f7b (Driver lacuna 2): estado dos agentes — chaves e
        # wins+losses nunca regridem; chaves de engine_state nunca somem.
        antes_ag = (expect_min.get('keyed') or {}).get('agent_scores')
        if type(antes_ag) is dict:
            depois_ag = (det['keyed'] or {}).get('agent_scores')
            if not type(depois_ag) is dict:
                regrediu['agent_scores'] = 'tabela_perdida'
            else:
                for k, v in antes_ag.items():
                    if k not in depois_ag:
                        regrediu['agent_scores'] = 'chave_perdida'
                        break
                    if depois_ag[k] < v:
                        regrediu['agent_scores'] = {
                            'chave': 'valor_reduzido'}
                        break
        antes_es = (expect_min.get('keyed') or {}).get('engine_state')
        if type(antes_es) is list:
            depois_es = (det['keyed'] or {}).get('engine_state')
            if not type(depois_es) is list:
                regrediu['engine_state'] = 'tabela_perdida'
            elif any(k not in depois_es for k in antes_es):
                regrediu['engine_state'] = 'chave_perdida'
        # Snapshots antes presentes NAO podem ter sumido nem corrompido.
        for kind, antes in expect_min.get('snapshots', {}).items():
            depois = snaps.get(kind)
            if antes == 'valid' and depois != 'valid':
                regrediu['snapshot_' + kind] = {'antes': antes,
                                                'depois': depois}
        if regrediu:
            det['regressed'] = regrediu
            return 'memory_regressed', det
    return 'memory_ok', det


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--db-path', required=True)
    ap.add_argument('--work-root', required=True)
    ap.add_argument('--expect-min', help='JSON da fase anterior (minimo)')
    ap.add_argument('--save-snapshot',
                    help='grava o estado atual p/ proxima fase')
    ap.add_argument('--require-memory', action='store_true',
                    help='f7b: exige memoria habilitada e baseline nao '
                         'vazio (proibe falso verde)')
    ap.add_argument('--min-signals', type=int, default=1)
    ap.add_argument('--min-votes', type=int, default=1)
    args = ap.parse_args(argv)
    expect = None
    if args.expect_min:
        expect = json.loads(Path(args.expect_min).read_text(
            encoding='utf-8'))
    status, det = verificar(args.db_path, args.work_root, expect,
                            require_memory=args.require_memory,
                            min_signals=args.min_signals,
                            min_votes=args.min_votes)
    det['status'] = status
    # O snapshot gravado e NOVO arquivo de controle do teste (nunca toca
    # no app): contagens + snapshots + hashes/chaves (snapshot v2).
    if args.save_snapshot and status in ('memory_ok',):
        Path(args.save_snapshot).write_text(json.dumps(
            {'version': 2, 'counts': det['counts'],
             'snapshots': det['snapshots'],
             'row_hashes': det['row_hashes'],
             'keyed': det['keyed']}, sort_keys=True), encoding='utf-8')
    det.pop('row_hashes', None)  # saida enxuta: hashes ficam no snapshot
    det.pop('keyed', None)
    print(json.dumps(det, sort_keys=True))
    return {'memory_ok': 0, 'memory_corrupt': 4,
            'memory_regressed': 5}[status]


if __name__ == '__main__':
    sys.exit(main())
