# v22x4 (decisão registrada + 02:21:08): perfil DEMO 96 de PRODUCAO -
# no_quorum entra SEMPRE: maioria, soma de confianca no empate,
# p_call do TimeMachine no empate total ou com zero votos.
# Arquivo NOVO (testes antigos byte-identicos); convencao do test_v22m.
import sqlite3

import pytest
from decimal import Decimal

import scripts.aceite_1_live_demo as runner


def _voto(lado, conf=0.5):
    return {'status': 'available', 'action': lado, 'confidence': conf}


class _TmFake:
    name = 'timemachine'

    def __init__(self, p_call):
        self.last_diag = ({'reason_detail': 'mc_no_single_side',
                           'p_call': p_call, 'p_put': 1.0 - p_call}
                          if p_call is not None else None)


def test_maioria_call_e_put():
    assert runner._lado_forcado_demo96(
        {'a': _voto('CALL'), 'b': _voto('CALL'), 'c': _voto('PUT')}) == (
        'CALL', 'maioria')
    assert runner._lado_forcado_demo96(
        {'a': _voto('PUT'), 'b': _voto('PUT'), 'c': _voto('CALL')}) == (
        'PUT', 'maioria')


def test_empate_desempata_por_confianca():
    rec = {'a': _voto('CALL', 0.8), 'b': _voto('PUT', 0.4)}
    assert runner._lado_forcado_demo96(rec, []) == ('CALL', 'confianca')
    rec = {'a': _voto('CALL', 0.4), 'b': _voto('PUT', 0.9)}
    assert runner._lado_forcado_demo96(rec, []) == ('PUT', 'confianca')


def test_empate_total_usa_timemachine():
    rec = {'a': _voto('CALL', 0.5), 'b': _voto('PUT', 0.5)}
    assert runner._lado_forcado_demo96(rec, [_TmFake(0.62)]) == (
        'CALL', 'timemachine')
    assert runner._lado_forcado_demo96(rec, [_TmFake(0.31)]) == (
        'PUT', 'timemachine')


def test_zero_votos_usa_timemachine():
    rec = {'a': {'status': 'unavailable', 'action': None}}
    assert runner._lado_forcado_demo96(rec, [_TmFake(0.55)]) == (
        'CALL', 'timemachine')
    assert runner._lado_forcado_demo96({}, [_TmFake(0.2)]) == (
        'PUT', 'timemachine')


def test_sem_sinal_fecha_fechado():
    assert runner._lado_forcado_demo96({}, []) == (None, 'sem_sinal')
    assert runner._lado_forcado_demo96(None, []) == (None, 'sem_sinal')
    assert runner._lado_forcado_demo96({}, [_TmFake(None)]) == (
        None, 'sem_sinal')
    assert runner._lado_forcado_demo96({}, [_TmFake(1.7)]) == (
        None, 'sem_sinal')


def _conn():
    # _tx exige conexao autocommit (contrato do executor)
    conn = sqlite3.connect(':memory:', isolation_level=None)
    conn.execute('CREATE TABLE signals(id INTEGER PRIMARY KEY,'
                 'symbol TEXT,epoch INTEGER,regime TEXT,indicators TEXT,conta TEXT)')
    conn.execute('CREATE TABLE decisions(id INTEGER PRIMARY KEY,'
                 'signal_id INTEGER,direction TEXT,payout REAL,duration_s INTEGER,'
                 'approved INTEGER,stake REAL,reasons TEXT,conta TEXT)')
    return conn


def test_persist_decision_quorum_nao_marcado():
    conn = _conn()
    sid, did = runner._persist_decision(
        conn, symbol='frxEURUSD', direction='CALL', payout=1.9,
        epoch=1795410900, now_ms=1795410900000, quorum='nao',
        desempate='timemachine', stake_usd=Decimal('1'))
    row = conn.execute('SELECT stake,reasons,conta FROM decisions WHERE id=?',
                       (did,)).fetchone()
    assert row[0] == 1  # US$1 fixo
    assert 'quorum=nao' in row[1]
    assert 'desempate=timemachine' in row[1]
    assert row[2] == 'DEMO'


def test_persist_decision_default_byte_identico():
    conn = _conn()
    _, did = runner._persist_decision(
        conn, symbol='frxEURUSD', direction='CALL', payout=1.9,
        epoch=1795410900, now_ms=1795410900000, stake_usd=Decimal('1'))
    row = conn.execute('SELECT reasons FROM decisions WHERE id=?', (did,)).fetchone()
    assert row[0] == '["' + runner.VERSION + '"]'


def test_persist_decision_quorum_invalido():
    with pytest.raises(ValueError):
        runner._persist_decision(
            _conn(), symbol='frxEURUSD', direction='CALL', payout=1.9,
            epoch=1, now_ms=1000, quorum='talvez', stake_usd=Decimal('1'))
