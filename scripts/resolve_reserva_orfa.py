"""Resolve reserva ORFA (state='intent', contract_id NULL) deixada por
um corte/pausa que barrou a compra ANTES do dispatch (incidente registrado
BRT 30/11: gate da pausa falhou na resolucao - hotfix 4).

SO resolve com PROVA LOCAL completa, nada inventado:
1. o intent existe, state='intent', contract_id NULL;
2. o cycle-log TEM a linha do gate '<motivo>_sem_resolucao' do ciclo;
3. o cycle-log NAO TEM 'dispatch_validated' do mesmo ciclo (nenhum
   frame de compra saiu: a maquina de estados prova que intent so sai
   de 'intent' dentro do caminho de dispatch).
A prova da Deriv (0 contratos em portfolio/profit_table + saldo
inalterado) e verificada pelo operador ANTES de rodar - o script nao
fala com a corretora.

A transicao usa persist_demo_corte_no_buy (a MESMA transacao exata do
corte/dry: UPDATE com readback + PRAGMA quick_check). Falha = erro,
nada escrito (transacao atomica). Idempotente: ja resolved_no_buy =
saida 0 sem escrita.

Uso (motor PARADO; o script NAO entra na pasta do app instalado -
arquivo novo dentro do app quebraria o MANIFEST.sha256):
  python resolve_reserva_orfa.py --app-root <raiz do app> \
      --db <run.sqlite> --list
  python resolve_reserva_orfa.py --app-root <raiz do app> \
      --db <run.sqlite> --key '<idempotency_key>' \
      --cycle-id '<par:epoch>' --cycle-log <cycle-log.jsonl> --resolve
Antes do --resolve: copia de seguranca do run.sqlite (rollback =
restaurar a copia com o motor parado).
"""
import argparse
import json
import sqlite3
import sys
import time
from decimal import Decimal
from pathlib import Path

TERMINAIS = ('settled', 'resolved_no_buy', 'no_signal')
GATES_SEM_RESOLUCAO = (
    'pausa_normal_sem_resolucao', 'stop_dono_sem_resolucao',
    'stop_sem_resolucao', 'halt_sistema_sem_resolucao')


def lista(conn):
    marks = ','.join('?' * len(TERMINAIS))
    return conn.execute(
        'SELECT idempotency_key, scope, decision_id, proposal_id,'
        ' created_ms, state, contract_id FROM order_intents'
        ' WHERE state NOT IN (%s) ORDER BY created_ms' % marks,
        TERMINAIS).fetchall()


def prova_ciclo(cycle_log, cycle_id):
    """(linha_do_gate_presente, dispatch_validated_presente) no ciclo."""
    gate = False
    dispatch = False
    for ln in Path(cycle_log).read_text(encoding='utf-8').splitlines():
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if type(d) is not dict or d.get('cycle_id') != cycle_id:
            continue
        g = d.get('gate_reason')
        if g == 'dispatch_validated':
            dispatch = True
        if g in GATES_SEM_RESOLUCAO:
            gate = True
    return gate, dispatch


def resolve(db_path, key, cycle_id, cycle_log):
    """Resolve UMA reserva orfa com prova. Devolve (status, motivo)."""
    from engine.application.forex_demo_dispatch_ledger import (
        ReservedDemoIntent, persist_demo_corte_no_buy, stake_gravado)
    from engine.risk.forex_persistent_session import (
        load_or_create_risk_context)
    from engine.risk.forex_streak import VALID_SYMBOLS
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        row = conn.execute(
            'SELECT scope,decision_id,proposal_id,ask_price,created_ms,'
            'state,contract_id,order_id FROM order_intents'
            ' WHERE idempotency_key=?', (key,)).fetchone()
        if row is None:
            return ('erro', 'intent_nao_encontrado')
        if row[5] == 'resolved_no_buy':
            return ('ja_resolvido', None)
        if row[5] != 'intent' or row[6] is not None:
            return ('erro', 'estado_inesperado:%s' % str(row[5]))
        gate, dispatch = prova_ciclo(cycle_log, cycle_id)
        if dispatch:
            return ('erro', 'dispatch_validated_presente_no_ciclo')
        if not gate:
            return ('erro', 'linha_do_gate_ausente_no_ciclo')
        scope, did, proposal_id, created_ms = row[0], row[1], row[2], row[4]
        dec = conn.execute(
            'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,'
            'd.payout,d.duration_s,d.approved,d.stake FROM decisions d'
            ' JOIN signals s ON s.id=d.signal_id WHERE d.id=?',
            (did,)).fetchone()
        if dec is None:
            return ('erro', 'decisao_ausente')
        symbol = dec[2]
        try:
            stake = stake_gravado(dec)
        except ValueError:
            return ('erro', 'stake_invalido')
        try:
            ask = Decimal(str(row[3])).quantize(Decimal("0.01"))
        except ArithmeticError:
            return ('erro', 'stake_diverge_ask_price')
        if ask != stake:
            return ('erro', 'stake_diverge_ask_price')
        partes = scope.rsplit(':', 2)
        if len(partes) != 3 or partes[2] != symbol:
            return ('erro', 'escopo_fora_do_formato')
        # O risk context PERSISTIDO e usado VERBATIM (o binding deriva
        # do conjunto EXATO de escopos; reconstruir = divergencia).
        # Ausente ou multiplo = revisao manual, nunca inventado.
        sess = conn.execute(
            'SELECT pair_scopes_json FROM forex_risk_sessions').fetchall()
        if len(sess) != 1:
            return ('erro', 'risk_context_ausente_ou_multiplo')
        pair_scopes = json.loads(sess[0][0])
        if pair_scopes.get(symbol) != scope:
            return ('erro', 'escopo_diverge_do_contexto_persistido')
        ctx = load_or_create_risk_context(
            conn, pair_scopes=pair_scopes,
            now_ms=int(time.time() * 1000))
        forex = (frozenset({symbol})
                 if symbol not in VALID_SYMBOLS
                 and symbol.startswith('frx') else None)
        binding = ReservedDemoIntent(key, scope, proposal_id, symbol,
                                     dec, created_ms, stake)
        ok = persist_demo_corte_no_buy(
            conn, binding=binding, context=ctx,
            now_ms=int(time.time() * 1000), forex_symbols=forex)
        if ok is not True:
            return ('erro', 'resolucao_recusada')
        depois = conn.execute(
            'SELECT state, contract_id FROM order_intents'
            ' WHERE idempotency_key=?', (key,)).fetchone()
        if depois != ('resolved_no_buy', None):
            return ('erro', 'readback_divergente')
        return ('resolved_no_buy', None)
    finally:
        conn.close()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', required=True)
    ap.add_argument('--app-root',
                    default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--resolve', action='store_true')
    ap.add_argument('--key')
    ap.add_argument('--cycle-id')
    ap.add_argument('--cycle-log')
    ns = ap.parse_args(argv)
    raiz = str(Path(ns.app_root).resolve())
    if raiz not in sys.path:
        sys.path.insert(0, raiz)
    conn = sqlite3.connect('file:%s?mode=ro' % Path(ns.db).as_posix(),
                           uri=True)
    try:
        pend = lista(conn)
    finally:
        conn.close()
    if ns.list:
        for p in pend:
            print('\t'.join(str(x) for x in p))
        print('pendentes: %d' % len(pend))
        return 0
    if not ns.resolve:
        print('nada a fazer: use --list ou --resolve')
        return 2
    if not ns.key or not ns.cycle_id or not ns.cycle_log:
        print('--resolve exige --key, --cycle-id e --cycle-log')
        return 2
    alvo = [p for p in pend if p[0] == ns.key]
    if not alvo:
        print('intent %s nao esta pendente (ja terminal?)' % ns.key)
        return 0
    status, motivo = resolve(ns.db, ns.key, ns.cycle_id, ns.cycle_log)
    print('resultado: %s%s' % (status,
                               (' (%s)' % motivo) if motivo else ''))
    return 0 if status in ('resolved_no_buy', 'ja_resolvido') else 1


if __name__ == '__main__':
    raise SystemExit(main())
