"""Issue #70 fatia 2b launcher (condicoes do dono 20:32, antes do merge):
(1) par excluido SEGUE MONITORADO para settle/reconciliacao de contrato
aberto — a exclusao so bloqueia ENTRADA nova (o drain de boot continua
tentando a reconciliacao PROVADA da orfa do par excluido e o desfecho
informativo NUNCA bloqueia o boot); (2) a exclusao aparece no log de
ciclo (par + motivo + hora) e no painel (/continuo/pares-bloqueados).
"""
import importlib.util
import json
import sqlite3
import time
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner
from engine.storage.continuo_status import read_pares_bloqueados

_FX = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness70b', _FX)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

_DRAIN_RESERVED_MS = fx._DRAIN_RESERVED_MS
_DRAIN_REF = fx._DRAIN_REF
_drain_setup = fx._drain_setup
_drain_kwargs = fx._drain_kwargs
_drain_profit_reply = fx._drain_profit_reply


class _DrainSessionCompleta(fx._DrainSession):
    async def _portfolio_message(self):
        return json.dumps(dict(msg_type='portfolio', req_id=1,
                               portfolio=dict(contracts=[]))), 1


def _clock():
    return {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
            'ms': _DRAIN_RESERVED_MS + 1_000_000}


@pytest.mark.asyncio
async def test_orfa_de_par_excluido_reconcilia_com_prova(tmp_path):
    # Condicao (1): a orfa unknown do par EXCLUIDO (frxEURUSD fora do
    # universo ativo) e reconciliada quando a prova read-only de
    # exposicao zerada a cobre — e o desbloqueio so acontece assim,
    # por reconciliacao provada, nunca por tempo.
    conn, risk, ids = _drain_setup(tmp_path, states=['unknown'])
    session = _DrainSessionCompleta(
        [_drain_profit_reply(2, transactions=[])])
    logs = []
    out = await runner._drain_unsettled_contracts(
        symbols=['frxGBPUSD', 'frxUSDJPY'],
        **_drain_kwargs(tmp_path, conn, risk, session, _clock(), logs))
    assert out == [dict(contract_id=None,
                        result='par_excluido_reconciliado')], out
    assert session.calls == 1  # monitoramento ACONTECEU (consultou)
    assert conn.execute("SELECT state FROM order_intents").fetchone() == (
        'resolved_no_buy',)
    assert [l for l in logs
            if l.get('result') == 'par_excluido_reconciliado'
            and l.get('symbol') == 'frxEURUSD'
            and l.get('gate_reason') == 'startup_drain_orfa'], logs
    conn.close()


@pytest.mark.asyncio
async def test_orfa_de_par_excluido_sem_prova_segue_bloqueada(tmp_path):
    # Condicao (1) fail-closed: candidato na corretora = sem prova — a
    # orfa do par excluido SEGUE pendente (par continua bloqueado) e o
    # desfecho e o informativo par_excluido_bloqueado, que NAO bloqueia
    # o boot (ver teste do gate abaixo).
    conn, risk, ids = _drain_setup(tmp_path, states=['unknown'])
    tx = dict(contract_id=999999, transaction_id=1, buy_price=1,
              sell_price=1.9, purchase_time=_DRAIN_RESERVED_MS // 1000,
              sell_time=_DRAIN_RESERVED_MS // 1000 + 896)
    session = _DrainSessionCompleta(
        [_drain_profit_reply(2, transactions=[tx])])
    logs = []
    out = await runner._drain_unsettled_contracts(
        symbols=['frxGBPUSD', 'frxUSDJPY'],
        **_drain_kwargs(tmp_path, conn, risk, session, _clock(), logs))
    assert out == [dict(contract_id=None,
                        result='par_excluido_bloqueado')], out
    assert conn.execute("SELECT state FROM order_intents").fetchone() == (
        'unknown',)
    assert [l for l in logs if l.get('result') == 'par_excluido_bloqueado'
            and l.get('symbol') == 'frxEURUSD'], logs
    conn.close()


def test_desfechos_informativos_nao_bloqueiam_boot():
    # Condicao (1): o boot so bloqueia por desfecho real (settled /
    # manual_review / failed); os informativos de par excluido passam.
    assert runner._drain_boot_bloqueado(
        [dict(result='settled'),
         dict(result='par_excluido_bloqueado'),
         dict(result='par_excluido_reconciliado')]) is False
    assert runner._drain_boot_bloqueado(
        [dict(result='par_excluido_bloqueado'),
         dict(result='manual_review_unknown')]) is True
    assert runner._drain_boot_bloqueado(
        [dict(result='failed')]) is True
    assert runner._drain_boot_bloqueado([]) is False


def test_resolve_orfas_respeita_chaves(tmp_path):
    # _chaves: so as orfas do conjunto sao consideradas; as demais
    # ficam intactas (a prova de um grupo nunca resolve o outro).
    conn, risk, ids = _drain_setup(tmp_path, states=['intent', 'unknown'])
    chave_unknown = (_DRAIN_REF + ':forex:frxGBPUSD:decision:'
                     + str(ids['unknown'][0]))
    res = runner._resolve_orfas_sem_ordem(
        conn, now_ms=_DRAIN_RESERVED_MS,
        prova={'candidatos_portfolio': 0, 'candidatos_profit_table': 0},
        pair_scopes={p: _DRAIN_REF + ':forex:' + p for p in runner.PAIRS},
        _chaves={chave_unknown})
    assert [r['result'] for r in res] == ['settled'], res
    estados = dict(conn.execute(
        "SELECT scope,state FROM order_intents").fetchall())
    assert estados[_DRAIN_REF + ':forex:frxEURUSD'] == 'intent'
    assert estados[_DRAIN_REF + ':forex:frxGBPUSD'] == 'resolved_no_buy'
    conn.close()


def _db_painel(tmp_path):
    conn = sqlite3.connect(str(tmp_path / 'omni.sqlite'),
                           isolation_level=None)
    runner.install_intent_schema(conn)
    agora = int(time.time() * 1000)
    # NOTA: o CHECK do schema real NAO tem 'uncertain' (estados:
    # intent/unknown/bought_unrecorded/bought/settled/resolved_no_buy);
    # o segundo bloqueado usa outro par em 'unknown'.
    for i, (sym, estado) in enumerate(
            (('frxGBPNZD', 'unknown'), ('frxEURCAD', 'unknown'),
             ('frxEURUSD', 'settled'))):
        scope = _DRAIN_REF + ':forex:' + sym
        conn.execute(
            "INSERT INTO order_intents(idempotency_key,scope,decision_id,"
            "proposal_id,ask_price,created_ms,state)"
            " VALUES(?,?,?,?,1,?,?)",
            (scope + ':decision:%d' % (i + 1), scope, i + 1,
             'p%d' % (i + 1), agora - (i + 1) * 60000, estado))
    # Escopo fora do universo: NUNCA aparece como par bloqueado.
    conn.execute(
        "INSERT INTO order_intents(idempotency_key,scope,decision_id,"
        "proposal_id,ask_price,created_ms,state)"
        " VALUES('k-x',?,99,'px',1,?,'unknown')",
        (_DRAIN_REF + ':forex:frxNAOEXISTE', agora))
    conn.close()
    return tmp_path / 'omni.sqlite'


def test_painel_lista_pares_bloqueados_com_motivo_e_hora(tmp_path):
    # Condicao (2): o painel expoe par + estado + motivo + hora do
    # bloqueio (ultimo evento do launcher) + contagens do dia.
    db = _db_painel(tmp_path)
    (tmp_path / 'launcher-continuo.jsonl').write_text(
        json.dumps({'evento': 'par_bloqueado_manual_review', 'episodio': 4,
                    'pares': ['frxGBPNZD'], 'ts': 1796180000.5}) + '\n',
        encoding='utf-8')
    (tmp_path / 'launcher-continuo-estado.json').write_text(json.dumps({
        'bloqueios_dia': {'dia': '2026-12-01',
                          'pares': {'frxGBPNZD': 1}, 'pendentes': []}}),
        encoding='utf-8')
    res = read_pares_bloqueados(str(db), work_root=str(tmp_path),
                                now_epoch=1796180100.0)
    assert res['dia'] == '2026-12-01'
    by_sym = {p['symbol']: p for p in res['pares']}
    assert set(by_sym) == {'frxGBPNZD', 'frxEURCAD'}, by_sym
    g = by_sym['frxGBPNZD']
    assert g['estado'] == 'unknown'
    assert g['motivo'] == 'manual_review_unknown'
    assert g['bloqueado_em_ts'] == 1796180000.5
    assert g['bloqueios_no_dia'] == 1
    e = by_sym['frxEURCAD']
    assert e['estado'] == 'unknown'
    assert e['motivo'] == 'manual_review_unknown'
    assert e['bloqueado_em_ts'] is None  # sem evento do launcher


def test_painel_sem_bloqueios_lista_vazia(tmp_path):
    db = _db_painel(tmp_path)
    conn = sqlite3.connect(str(db), isolation_level=None)
    conn.execute(
        "UPDATE order_intents SET state='resolved_no_buy'"
        " WHERE state IN ('unknown','uncertain')")
    conn.close()
    res = read_pares_bloqueados(str(db), work_root=str(tmp_path))
    assert res['pares'] == []
