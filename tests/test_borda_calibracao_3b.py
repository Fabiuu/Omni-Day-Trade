"""Item B lote 1: tiers 0.65/0.55 sobre confianca CALIBRADA na borda 3B.

Trava o contrato do lote A-B-C: sem amostra minima (100 ops liquidadas)
NAO ha mapa e a confianca segue BRUTA rotulada - nada sobe de tier por
calibracao fingida; com mapa, o tier le a confianca calibrada.
"""
import sqlite3

import scripts.aceite_1_live_demo as runner
from engine.application.candidatos_borda import montar_candidatos
from engine.data.confidence_calibration import aplica, mapa_isotonic
from engine.data.plano_borda import plano_borda

SEL = [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.9}]


def _ops(n_win, n_loss, conf=0.9):
    return ([{'confidence': conf, 'result': 'win'}] * n_win
            + [{'confidence': conf, 'result': 'loss'}] * n_loss)


def test_sem_amostra_minima_nao_ha_mapa_e_confianca_segue_bruta():
    # 99 ops, todas wins em 0.9: mesmo assim NAO ha mapa.
    assert mapa_isotonic(_ops(99, 0)) is None
    mc = montar_candidatos(SEL, mapa=None)
    assert mc['calibrada'] is False
    assert mc['candidatos'][0]['confianca'] == 0.9
    p = plano_borda(mc['candidatos'], [], calibrada=mc['calibrada'])
    q = p['planos'][0]
    assert q['confianca_rotulo'] == 'bruta_nao_calibrada'
    # tier sobre a BRUTA rotulada: 0.9 = cheio, como antes do item B
    assert q['stake'] == 1.0 and q['sombra'] is False


def test_tres_pontos_travados_com_mapa():
    # com mapa: calibrada 0.70 -> cheio, 0.60 -> metade, 0.50 -> sombra
    for wins, esperado_stake, esperado_sombra in ((70, 1.0, False),
                                                  (60, 0.5, False),
                                                  (50, 0.0, True)):
        mapa = mapa_isotonic(_ops(wins, 100 - wins))
        assert mapa is not None
        cal = aplica(mapa, 0.9)
        mc = montar_candidatos(SEL, mapa=mapa)
        assert mc['calibrada'] is True
        assert mc['candidatos'][0]['confianca'] == cal
        p = plano_borda(mc['candidatos'], [], calibrada=True,
                        regra20_ativa=True)
        q = p['planos'][0]
        assert q['confianca_rotulo'] == 'calibrada'
        assert q['stake'] == esperado_stake
        assert q['sombra'] is esperado_sombra


def test_tier_usa_calibrada_nao_bruta():
    # bruta 0.9 (seria cheio) com taxa observada 0.50 = sombra: prova
    # que o tier leu a CALIBRADA, nao a bruta.
    mapa = mapa_isotonic(_ops(50, 50))
    mc = montar_candidatos(SEL, mapa=mapa)
    p = plano_borda(mc['candidatos'], [], calibrada=True,
                        regra20_ativa=True)
    assert p['planos'][0]['sombra'] is True


def test_grava_e_le_ops_liquidadas():
    # autocommit: contrato do _tx do executor (open_intent_conn)
    conn = sqlite3.connect(':memory:', isolation_level=None)
    conn.execute('CREATE TABLE decisions(id INTEGER PRIMARY KEY,'
                 " conta TEXT NOT NULL DEFAULT 'DEMO')")
    conn.execute('CREATE TABLE orders(id INTEGER PRIMARY KEY,'
                 ' decision_id INTEGER NOT NULL, status TEXT NOT NULL)')
    conn.execute("INSERT INTO decisions(id,conta) VALUES(1,'DEMO')")
    runner._grava_confianca_borda_3b(
        conn, proposal_id='borda3b:100:frxEURUSD', decision_id=1,
        symbol='frxEURUSD', direction='CALL', confianca_bruta=0.9,
        decided_epoch=100)
    # idempotente: mesmo proposal_id nao duplica
    runner._grava_confianca_borda_3b(
        conn, proposal_id='borda3b:100:frxEURUSD', decision_id=1,
        symbol='frxEURUSD', direction='CALL', confianca_bruta=0.9,
        decided_epoch=100)
    # sem ordem liquidada ainda: nao entra no mapa
    assert runner._ops_calibracao_3b(conn) == []
    conn.execute("INSERT INTO orders(id,decision_id,status) VALUES(1,1,'won')")
    assert runner._ops_calibracao_3b(conn) == [
        {'confidence': 0.9, 'result': 'win'}]
    conn.execute("UPDATE orders SET status='lost' WHERE id=1")
    assert runner._ops_calibracao_3b(conn) == [
        {'confidence': 0.9, 'result': 'loss'}]
    # ordem aberta nunca entra
    conn.execute("INSERT INTO decisions(id) VALUES(2)")
    runner._grava_confianca_borda_3b(
        conn, proposal_id='borda3b:200:frxGBPUSD', decision_id=2,
        symbol='frxGBPUSD', direction='PUT', confianca_bruta=0.8,
        decided_epoch=200)
    conn.execute("INSERT INTO orders(id,decision_id,status)"
                 " VALUES(2,2,'open')")
    assert runner._ops_calibracao_3b(conn) == [
        {'confidence': 0.9, 'result': 'loss'}]


def test_leitura_fail_safe_sem_tabelas_legado():
    # banco sem o schema legado (orders): leitura devolve [] e nao
    # levanta - sem mapa, a confianca segue bruta rotulada.
    conn = sqlite3.connect(':memory:')
    assert runner._ops_calibracao_3b(conn) == []


def test_mapa_so_le_ops_demo_executadas_mesma_origem():
    # Separacao de origem do item A aplicada ao mapa: so ordem executada
    # de decisao conta='DEMO' entra; conta REAL e excluida e proxy paper
    # nunca entra por construcao (sem livro e sem ordem ligada).
    conn = sqlite3.connect(':memory:', isolation_level=None)
    conn.execute('CREATE TABLE decisions(id INTEGER PRIMARY KEY,'
                 " conta TEXT NOT NULL DEFAULT 'DEMO')")
    conn.execute('CREATE TABLE orders(id INTEGER PRIMARY KEY,'
                 ' decision_id INTEGER NOT NULL, status TEXT NOT NULL)')
    conn.execute('CREATE TABLE paper_positions(position_id TEXT PRIMARY KEY,'
                 ' outcome TEXT)')
    conn.execute("INSERT INTO decisions(id,conta) VALUES(1,'DEMO')")
    runner._grava_confianca_borda_3b(
        conn, proposal_id='borda3b:100:frxEURUSD', decision_id=1,
        symbol='frxEURUSD', direction='CALL', confianca_bruta=0.9,
        decided_epoch=100)
    conn.execute("INSERT INTO orders(id,decision_id,status) VALUES(1,1,'won')")
    conn.execute("INSERT INTO decisions(id,conta) VALUES(2,'REAL')")
    runner._grava_confianca_borda_3b(
        conn, proposal_id='borda3b:200:frxGBPUSD', decision_id=2,
        symbol='frxGBPUSD', direction='PUT', confianca_bruta=0.1,
        decided_epoch=200)
    conn.execute("INSERT INTO orders(id,decision_id,status) VALUES(2,2,'lost')")
    conn.execute("INSERT INTO paper_positions VALUES('p1','win')")
    assert runner._ops_calibracao_3b(conn) == [
        {'confidence': 0.9, 'result': 'win'}]


def test_tier_alto_segue_limitado_pelos_guards_de_stake():
    # taxa observada 0.99 = tier cheio; os guards de stake seguem
    # mandando DEPOIS do tier (cadeia do stake inalterada).
    mapa = mapa_isotonic(_ops(99, 1))
    mc = montar_candidatos(SEL, mapa=mapa)
    assert mc['candidatos'][0]['confianca'] == 0.99
    # tier nunca amplifica: multiplicador maximo e 1.0 (stake = base)
    pf = plano_borda(mc['candidatos'], [], calibrada=True)
    assert pf['planos'][0]['stake'] == 1.0
    # clamp do limite diario manda no tier mais alto
    p = plano_borda(mc['candidatos'], [], calibrada=True,
                    limite_diario_usd=2.0, perda_acumulada_usd=1.75)
    q = p['planos'][0]
    assert q['stake'] == 0.25 and 'stake_clamp_limite_diario' in q['motivos']
    p0 = plano_borda(mc['candidatos'], [], calibrada=True,
                     limite_diario_usd=2.0, perda_acumulada_usd=2.0)
    assert p0['planos'][0]['stake'] == 0.0
    assert 'limite_diario_atingido' in p0['planos'][0]['motivos']
    # redutor de streak continua depois do tier
    ps = plano_borda(mc['candidatos'], [], calibrada=True, mult_streak=0.5)
    assert ps['planos'][0]['stake'] == 0.5
    # base nunca passa de US$1 sem kelly_apto, mesmo com saldo grande
    pk = plano_borda(mc['candidatos'], [], calibrada=True, saldo=100000.0)
    assert pk['planos'][0]['stake'] == 1.0
