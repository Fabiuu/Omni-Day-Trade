"""Provas do reprocesso generico por CID (v22x34).

O script fecha as memorias de agentes de contratos cujo settlement
aplicou mas cuja persistencia morreu (ex.: invalid_vote_key das 13:31
BRT de 23/11). Fontes reais: espelho ops, evidencia gravada (poc ou
profit_table) e export votes-*.jsonl. Idempotente e fail-closed.
"""
import json
from pathlib import Path

import pytest

import scripts.reprocess_memorias_settlement as rep
from engine.storage.forex_agent_settlement_json import load_agent_settlement
from engine.storage.forex_operation_json import save_operation

ROOT = Path(__file__).resolve().parents[1]
CID_A = 21579174699
CID_B = 21581876119
SETTLED_AT = 1795432500
ENTRY_S = 1795431600
CODE_HASH = 'b' * 40


def _work_root(tmp_path, cid, fonte='poc', com_export=True, com_op=True):
    """work_root sintetico com os artefatos REAIS que o reprocesso le:
    espelho ops, evidencia (fonte escolhida) e export votes do ciclo."""
    work = tmp_path / ('w%d' % cid)
    (work / 'evidence').mkdir(parents=True)
    (work / 'agents-memory').mkdir(parents=True)
    if com_op:
        save_operation(work / 'ops', dict(
            schema_version=1, conta='DEMO', operation_id='op:%d' % cid,
            code_hash=CODE_HASH, confidence=None, decided_at=1795431598,
            direction='CALL', profit=0.7, provenance='demo_verified',
            result='win', symbol='frxEURUSD'))
    if fonte == 'poc':
        ev = dict(schema_version=1, conta='DEMO', decision_numeric_id=55,
                  contract_id=cid,
                  poc=dict(msg_type='proposal_open_contract', req_id=77,
                           echo_req={},
                           proposal_open_contract=dict(
                               contract_id=cid, status='won', is_sold=1,
                               buy_price=1, sell_price=1.7,
                               purchase_time=ENTRY_S,
                               sell_time=SETTLED_AT,
                               transaction_ids=dict(buy=901, sell=902))),
                  result='win', profit='0.7')
    else:
        ev = dict(schema_version=1, conta='DEMO', decision_numeric_id=55,
                  contract_id=cid,
                  profit_table=dict(profit_table=dict(transactions=[
                      dict(contract_id=cid, sell_time=SETTLED_AT,
                           sell_price=1.7, buy_price=1)])),
                  result='win', profit='0.7')
    (work / 'evidence' / 'evidence-55.json').write_text(
        json.dumps(ev), encoding='utf-8')
    if com_export:
        linha = dict(cycle_id='frxEURUSD:1795431540:%d' % ENTRY_S,
                     ts=1795431598,
                     votes={'Kobe': dict(direction='CALL', confidence=0.8,
                                         rationale='x', model='m1',
                                         latency_s=0.4, status='ok',
                                         reason_code=None),
                            'analyst_news': dict(
                                direction='CALL', confidence=0.8,
                                rationale='x', model='m1', latency_s=0.4,
                                status='ok', reason_code=None,
                                input_refs=[dict(source='forexfactory',
                                                 id='https://ff/1',
                                                 title='CPI')])},
                     controles={'env_guard': dict(ok=True)})
        (work / 'votes-2026-11-23.jsonl').write_text(
            json.dumps(linha) + '\n', encoding='utf-8')
    return work


def _memorias(work, cid):
    base = work / 'agents-memory'
    return sorted(p for p in ('Kobe', 'analyst_news', 'env_guard')
                  if load_agent_settlement(
                      base, memory_id='op:%d:%s' % (cid, p)) is not None)


def test_fecha_memorias_via_poc_e_replay_idempotente(tmp_path, capsys):
    work = _work_root(tmp_path, CID_A)
    out = rep.reprocessa_cid(ROOT, work, CID_A, log=lambda *a: None)
    assert out['antes'] == []
    assert out['depois'] == ['Kobe', 'analyst_news', 'env_guard']
    assert out['ids'] == ['op:%d:%s' % (CID_A, a) for a in out['depois']]
    # Segunda rodada: tudo ja presente, replay sem erro e mesmo conjunto
    # (ids lista o processado; save e no-op interno, fail-closed em
    # payload divergente).
    out2 = rep.reprocessa_cid(ROOT, work, CID_A, log=lambda *a: None)
    assert out2['antes'] == out2['depois'] == out['depois']
    assert out2['ids'] == out['ids']
    # O voto com input_refs (causa do invalid_vote_key original) foi
    # persistido com o payload intacto.
    mem = load_agent_settlement(work / 'agents-memory',
                                memory_id='op:%d:analyst_news' % CID_A)
    assert mem['vote']['input_refs'][0]['source'] == 'forexfactory'


def test_fecha_memorias_via_profit_table(tmp_path):
    work = _work_root(tmp_path, CID_A, fonte='profit_table')
    out = rep.reprocessa_cid(ROOT, work, CID_A, log=lambda *a: None)
    assert out['depois'] == ['Kobe', 'analyst_news', 'env_guard']


def test_sem_espelho_ou_sem_export_fail_closed(tmp_path):
    work = _work_root(tmp_path, CID_A, com_op=False)
    with pytest.raises(SystemExit):
        rep.reprocessa_cid(ROOT, work, CID_A, log=lambda *a: None)
    assert _memorias(work, CID_A) == []
    work2 = _work_root(tmp_path, CID_B, com_export=False)
    with pytest.raises(SystemExit):
        rep.reprocessa_cid(ROOT, work2, CID_B, log=lambda *a: None)
    assert _memorias(work2, CID_B) == []


def test_main_multiplos_cids_exit_code_parcial(tmp_path, capsys):
    wa = _work_root(tmp_path, CID_A)
    # CID_B sem artefatos: falha isolada, CID_A ainda reprocessa.
    rc = rep.main([str(ROOT), str(wa), str(CID_A), str(CID_B)])
    cap = capsys.readouterr().out
    assert rc == 1
    assert 'FALHOU' in cap and 'RESULTADO: 1 cid(s) falharam' in cap
    assert _memorias(wa, CID_A) == ['Kobe', 'analyst_news', 'env_guard']
    rc2 = rep.main([str(ROOT), str(wa), str(CID_A)])
    assert rc2 == 0
    assert 'RESULTADO: todos os cids reprocessados' in capsys.readouterr().out
