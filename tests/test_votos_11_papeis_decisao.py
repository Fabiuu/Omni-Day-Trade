"""Votos dos 11 papeis gravados no signal da decisao de compra.

Regressao: a decisao de compra nascia sem nenhum voto ligado (os votos
iam so para o signal separado do painel), entao a operacao liquidada
ficava sem agente no export de medicao (sem_agente) e memoria/
aprendizado nao consumiam os votos da operacao.
"""
import sys
from decimal import Decimal
from pathlib import Path

from engine.agents.directional_contract import AGENT_IDS
from scripts import aceite_1_live_demo as runner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'analysis'))
import medicao  # noqa: E402


def _conn(tmp_path):
    from engine.storage.db import connect
    conn = connect(str(tmp_path / 'x.sqlite'))
    conn.execute(
        'CREATE TABLE IF NOT EXISTS order_intents ('
        'decision_id INTEGER, contract_id INTEGER, state TEXT,'
        'settle_profit TEXT, settle_epoch INTEGER, created_ms INTEGER)')
    conn.commit()
    conn.isolation_level = None  # _tx do runner exige autocommit
    return conn


def _collected():
    records = {}
    for i, papel in enumerate(AGENT_IDS):
        if i < 6:
            records[papel] = {'action': 'CALL', 'confidence': 0.8,
                              'status': 'available'}
        elif i < 9:
            records[papel] = {'action': 'PUT', 'confidence': 0.7,
                              'status': 'available'}
        elif i == 9:
            records[papel] = {'confidence': 0.0, 'status': 'unavailable',
                              'reason_code': 'collect_timeout'}
        # ultimo papel sem registro: abstencao marcada, nunca inventado
    return {'records': records,
            'rationales': {p: 'motivo %s' % p for p in records}}


def test_decisao_grava_votos_dos_11_papeis(tmp_path):
    conn = _conn(tmp_path)
    sid, did = runner._persist_decision(
        conn, symbol='frxEURUSD', direction='CALL', payout=1.9, epoch=100,
        now_ms=100000, stake_usd=Decimal('1'), collected=_collected())
    rows = conn.execute(
        'SELECT agent_name,approve,confidence,abstain,abstain_reason '
        'FROM votes WHERE signal_id=? ORDER BY agent_name', (sid,)).fetchall()
    assert [r[0] for r in rows] == sorted(AGENT_IDS)
    por_papel = {r[0]: r for r in rows}
    # approve=1 somente quem votou na direcao da operacao
    assert sum(r[1] for r in rows) == 6
    assert por_papel[AGENT_IDS[0]][1] == 1
    assert por_papel[AGENT_IDS[6]][1] == 0
    assert por_papel[AGENT_IDS[6]][3] is None  # voto contrario nao e abstencao
    assert por_papel[AGENT_IDS[9]][3] == 1
    assert por_papel[AGENT_IDS[9]][4] == 'collect_timeout'
    assert por_papel[AGENT_IDS[10]][3] == 1
    assert por_papel[AGENT_IDS[10]][4] == 'sem_registro'
    conn.close()


def test_export_medicao_sem_agente_zero_com_votos_da_decisao(tmp_path):
    conn = _conn(tmp_path)
    sid, did = runner._persist_decision(
        conn, symbol='frxEURUSD', direction='CALL', payout=1.9, epoch=100,
        now_ms=100000, stake_usd=Decimal('1'), collected=_collected())
    conn.execute(
        "INSERT INTO order_intents(decision_id,contract_id,state,"
        "settle_profit,settle_epoch,created_ms) "
        "VALUES(?,424242,'settled','0.9',100900,100000)", (did,))
    conn.commit()
    conn.close()
    m = medicao.Medicao(str(tmp_path / 'x.sqlite'))
    with m._ro() as ro:
        ops, ignoradas = m.ler_operacoes(ro)
    rel = medicao.cortes(ops, ignoradas)
    assert rel['resumo']['operacoes'] == 1
    assert rel['resumo']['sem_agente'] == 0
    assert set(rel['por_agente']) == set(AGENT_IDS[:6])
    assert all(v['n'] == 1 for v in rel['por_agente'].values())
