"""Testes do checker dry com N pares na borda (item 8, #237)."""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.check_ensaio1_live_demo import (account_ref_esperado,
                                             verifica_post, _escopo_ns)
from tests.test_ensaio1_checker import (_add_coleta, _add_par_aprovado,
                                         _fixture_subida,
                                         BORDA, PIN)


def _fixture_dois_pares(tmp_path):
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False)
    # O R_100 tambem precisa estar na fila coletada da borda.
    _add_coleta(work, 'R_100')
    _add_par_aprovado(db, work, symbol='frxEURUSD', com_coleta=True)
    conn = sqlite3.connect(db)
    id2 = conn.execute('SELECT max(id) FROM decisions').fetchone()[0]
    escopo2 = account_ref_esperado(PIN) + ':' + _escopo_ns('frxEURUSD') \
        + ':frxEURUSD'
    conn.execute(
        "INSERT INTO order_intents VALUES('k2',?,?,'p2',1.0,1000001,"
        "'resolved_no_buy',NULL,NULL,NULL,NULL,NULL,NULL)",
        (escopo2, id2))
    conn.commit()
    conn.close()
    cycle2 = 'frxEURUSD:%d:%d' % (BORDA - 60, BORDA)
    votes = work / 'votes-2026-11-22.jsonl'
    linhas = votes.read_text(encoding='utf-8').splitlines()
    linha2 = json.loads(linhas[0])
    linha2['cycle_id'] = cycle2
    # Forex: o analyst_news abstem com reason_code legitimo do Forex.
    linha2['votes']['analyst_news']['reason_code'] = 'no_fresh_news'
    with open(votes, 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(linha2) + '\n')
    with open(work / 'cycle-log.jsonl', 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(dict(
            approved=True, gate_reason='dispatch_validated',
            cycle_id=cycle2, atraso_s=0.5, symbol='frxEURUSD',
            direction='CALL')) + '\n')
    return work, db, out, id2, cycle2


def test_dry_dois_pares_cada_um_com_intent_verde(tmp_path):
    work, db, out, _id2, _cycle2 = _fixture_dois_pares(tmp_path)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'dry_ok' and motivos == []


def test_dry_dispatch_duplicado_no_mesmo_par_reprova(tmp_path):
    work, db, out, _id2, _cycle2 = _fixture_dois_pares(tmp_path)
    with open(work / 'cycle-log.jsonl', 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(dict(
            approved=True, gate_reason='dispatch_validated',
            cycle_id='R_100:%d:%d' % (BORDA - 60, BORDA), atraso_s=0.5,
            symbol='R_100', direction='CALL')) + '\n')
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'dispatch_validated_multiplo' in motivos


def test_dry_intent_de_par_nao_despachado_reprova(tmp_path):
    work, db, out, _id2, _cycle2 = _fixture_dois_pares(tmp_path)
    alvo = work / 'cycle-log.jsonl'
    mantidas = []
    for linha in alvo.read_text(encoding='utf-8').splitlines():
        registro = json.loads(linha)
        if (registro.get('approved') is True
                and registro.get('gate_reason') == 'dispatch_validated'
                and registro.get('symbol') == 'frxEURUSD'):
            continue
        mantidas.append(linha)
    alvo.write_text('\n'.join(mantidas) + '\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'dry_intents_diferente_de_1' in motivos


def test_dry_intent_repetida_na_mesma_decisao_reprova(tmp_path):
    work, db, out, _id2, _cycle2 = _fixture_dois_pares(tmp_path)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE order_intents SET decision_id=1 "
                 "WHERE idempotency_key='k2'")
    conn.commit()
    conn.close()
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'intent_nao_ligada_a_decisao' in motivos
