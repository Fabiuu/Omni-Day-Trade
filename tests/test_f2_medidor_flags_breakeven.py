"""F2 (medidor por flag), (i) relatorio vs break-even, (g) raio-x/verificador,
(h) versao por operacao e (a) carimbo de flags: modulos puros/readonly."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from engine.storage import (carimbo_flags as cf, medidor_estatistica as me,
                            medidor_flags as mf, raiox_operacao as rx,
                            relatorio_breakeven as rb)
from engine.storage.migracoes import EPISODIO_FLAGS_DDL

SCHEMA = Path(__file__).parent / 'fixtures' / 'omni_live_schema.sql'
F1 = 'ODT_FLAG_ENABLE_TOKEI_GATE'


def _ep(h):
    return int(datetime(2023, 11, 14, h, 0, tzinfo=timezone.utc).timestamp())


def _db(tmp_path, ops, com_tabela_flags=True):
    """ops: (key, par, hora, lucro, payout, {flag: ativa})"""
    db = tmp_path / 't.db'
    c = sqlite3.connect(str(db))
    c.executescript(SCHEMA.read_text(encoding='utf-8'))
    if com_tabela_flags:
        c.execute(EPISODIO_FLAGS_DDL)
    for key, par, hora, lucro, payout, flags in ops:
        e = _ep(hora)
        sid = c.execute('INSERT INTO signals (symbol, epoch, regime, indicators, conta) VALUES (?,?,?,?,?)',
                        (par, e, 't', '{}', 'DEMO')).lastrowid
        did = c.execute('INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons, conta) VALUES (?,?,?,?,?,?,?,?)',
                        (sid, 'CALL', payout, 300, 1, 1.0, '[]', 'DEMO')).lastrowid
        c.execute('INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state, settle_profit, settle_epoch) VALUES (?,?,?,?,?,?,?,?,?)',
                  (key, 'demo', did, 'p', 1.0, e * 1000, 'settled', str(lucro), e))
        if com_tabela_flags:
            for f, a in flags.items():
                c.execute('INSERT INTO episodio_flags VALUES (?,?,?,?)', (key, f, int(a), 1))
    c.commit()
    c.close()
    return db


# ---- estatistica ----
def test_breakeven_e_wilson():
    # convencao unica (banco real): payout TOTAL = stake + lucro (1.85), nao taxa (0.85)
    assert me.breakeven(1.85) == pytest.approx(1 / 1.85)
    assert me.breakeven_da_taxa(0.85) == pytest.approx(1 / 1.85)
    assert me.total_de_taxa(0.85) == pytest.approx(1.85)
    assert me.taxa_de_total(1.85) == pytest.approx(0.85)
    assert me.wilson(0, 0) == (None, None)
    lo, hi = me.wilson(13, 31)
    assert 0.25 < lo < 0.42 < hi < 0.60
    with pytest.raises(ValueError):
        me.breakeven(0)
    with pytest.raises(ValueError):
        me.breakeven(0.85)  # taxa contaminada rejeitada (total tem de ser > 1)
    with pytest.raises(ValueError):
        me.payout_taxa(0)
    with pytest.raises(ValueError):
        me.wilson(5, 3)


# ---- F2 ----
def test_medidor_por_flag_separa_ligada_e_desligada(tmp_path):
    ops = ([('a%d' % i, 'frxEURUSD', 9, 0.85, 1.85, {F1: True}) for i in range(6)]
           + [('b%d' % i, 'frxEURUSD', 9, -1.0, 1.85, {F1: True}) for i in range(2)]
           + [('c%d' % i, 'frxEURUSD', 9, 0.85, 1.85, {F1: False}) for i in range(1)]
           + [('d%d' % i, 'frxEURUSD', 9, -1.0, 1.85, {F1: False}) for i in range(3)])
    db = _db(tmp_path, ops)
    r = mf.ler_medidor_por_flag(db)
    assert 'erro' not in r and r['total_ops_com_flag'] == 12
    lig, des = r['flags'][F1]['ligada'], r['flags'][F1]['desligada']
    assert (lig['n'], lig['acertos']) == (8, 6) and lig['taxa'] == 0.75
    assert (des['n'], des['acertos']) == (4, 1)
    assert lig['ev'] == pytest.approx((6 * 0.85 - 2) / 8)
    assert lig['ic_inf'] is not None and lig['ic_inf'] < 0.75 < lig['ic_sup']


def test_medidor_por_flag_banco_sem_migracao_v2_e_vazio_sem_erro(tmp_path):
    db = _db(tmp_path, [('x', 'frxEURUSD', 9, 1.0, 1.85, {})], com_tabela_flags=False)
    r = mf.ler_medidor_por_flag(db)
    assert r['flags'] == {} and 'erro' not in r


def test_medidor_por_flag_nao_escreve_no_banco(tmp_path):
    db = _db(tmp_path, [('x', 'frxEURUSD', 9, 1.0, 1.85, {F1: True})])
    antes = db.read_bytes()
    mf.ler_medidor_por_flag(db)
    assert db.read_bytes() == antes


def test_medidor_por_flag_banco_inexistente_nao_levanta(tmp_path):
    r = mf.ler_medidor_por_flag(tmp_path / 'nao_existe.db')
    assert r['erro'] == 'ValueError' and r['flags'] == {}


# ---- (i) ----
def test_relatorio_breakeven_vereditos(tmp_path):
    ops = []
    ops += [('w%d' % i, 'frxEURUSD', 9, 0.85, 1.85, {}) for i in range(60)]
    ops += [('l%d' % i, 'frxEURUSD', 9, -1.0, 1.85, {}) for i in range(20)]  # 75% >> 54%
    ops += [('p%d' % i, 'frxGBPUSD', 10, 0.85, 1.85, {}) for i in range(4)]
    ops += [('q%d' % i, 'frxGBPUSD', 10, -1.0, 1.85, {}) for i in range(30)]  # ~12% << 54%
    ops += [('s1', 'frxUSDJPY', 11, 0.85, 1.85, {}), ('s2', 'frxUSDJPY', 11, -1.0, 1.85, {})]
    # payout 0.85 (taxa, nao total): passa NOT NULL do schema, mas falha
    # _payout_valido (> 1) => sem_payout; guarda contra convencao contaminada
    ops += [('n1', 'frxAUDUSD', 12, 0.85, 0.85, {}), ('n2', 'frxAUDUSD', 12, -1.0, 0.85, {})]
    db = _db(tmp_path, ops)
    c = sqlite3.connect(str(db))
    rel = rb.relatorio(rb.le_operacoes(c))
    c.close()
    assert rel['par']['frxEURUSD']['veredito'] == 'acima'
    assert rel['par']['frxEURUSD']['breakeven'] == pytest.approx(1 / 1.85)
    assert rel['par']['frxGBPUSD']['veredito'] == 'abaixo'
    assert rel['par']['frxUSDJPY']['veredito'] == 'amostra_curta'
    assert rel['par']['frxAUDUSD']['veredito'] == 'sem_payout'
    assert set(rel) == {'global', 'par', 'hora', 'par_hora'}
    assert rel['par_hora']['frxEURUSD@09']['n'] == 80
    assert rel['hora']['09']['n'] == 80


# ---- (g)/(h) ----
def _raiox(**kw):
    base = {'operacao_id': 'op1', 'par': 'frxEURUSD', 'hora_corte': 1000,
            'velas': [{'epoch': 940}, {'epoch': 1000}],
            'noticias': [{'id': 'n1', 'disponivel_em': 900}],
            'votos': [{'agente': 'a', 'voto': 'CALL', 'razao': 'x'}],
            'payout_cotado': 0.85, 'payout_aceito': 0.85, 'duracao_s': 300,
            'resposta_deriv': {'contract_id': 77}, 'resultado': 'win',
            'versao': {}}
    base.update(kw)
    return base


def test_verificador_aceita_raiox_consistente():
    assert rx.verifica_raiox(_raiox()) == []


@pytest.mark.parametrize('kw,codigo', [
    ({'velas': [{'epoch': 1001}]}, 'dado_futuro:vela'),
    ({'noticias': [{'id': 'n', 'disponivel_em': 1001}]}, 'dado_futuro:noticia'),
    ({'payout_aceito': 0.80}, 'payout_divergente'),
    ({'resposta_deriv': {}}, 'resultado_sem_ordem'),
])
def test_verificador_aponta_cada_problema(kw, codigo):
    assert codigo in rx.verifica_raiox(_raiox(**kw))


def test_verificador_campo_ausente_e_ordem_duplicada():
    r = _raiox()
    del r['votos']
    assert 'campo_ausente:votos' in rx.verifica_raiox(r)
    dup = rx.ordens_duplicadas([_raiox(), _raiox(operacao_id='op2')])
    assert dup == ['contrato_em_duas_operacoes:77']
    assert rx.ordens_duplicadas([_raiox(), _raiox()]) == ['operacao_repetida:op1']


def test_raiox_hash_estavel_e_sensivel():
    a, b = _raiox(), _raiox()
    assert rx.raiox_hash(a) == rx.raiox_hash(b)
    assert rx.raiox_hash(a) != rx.raiox_hash(_raiox(resultado='loss'))


def test_versao_por_operacao():
    v = rx.versao_operacao(flags={F1: True}, prompt_hash='ph', pesos={'a': 1.0}, code_hash='ch')
    v2 = rx.versao_operacao(flags={F1: True}, prompt_hash='ph', pesos={'a': 1.0}, code_hash='ch')
    v3 = rx.versao_operacao(flags={F1: False}, prompt_hash='ph', pesos={'a': 1.0}, code_hash='ch')
    assert v == v2 and v['versao_hash'] != v3['versao_hash']
    assert set(v) == {'flags', 'prompt_hash', 'pesos', 'code_hash', 'versao_hash'}


# ---- (a) ----
def test_carimbo_flags():
    c = cf.carimbo_flags({})
    _fe = __import__('engine.storage.flags_episodio', fromlist=['x'])
    # default LIGADA, exceto FLAGS_DEFAULT_DESLIGADA (excecao aprovada
    # 05:52:36, ordem registrada 03/12): nasce DESLIGADA.
    assert set(c) == set(_fe.FLAGS_VALIDAS)
    for _f, _v in c.items():
        assert _v == (_f not in _fe.FLAGS_DEFAULT_DESLIGADA)
    assert cf.carimbo_flags({F1: 'off'})[F1] is False
    with pytest.raises(ValueError):
        cf.carimbo_flags({F1: 'talvez'})
    with pytest.raises(ValueError):
        cf.carimbo_flags({'ODT_FLAG_NAO_EXISTE': '1'})
    assert cf.carimbo_flags({'PATH': 'x'}) == c
