"""Itens 3+10: aprender por par e horario SEM banir por falta de dado.

Item 10 (par): o historico do ranking so usa o hit_rate com >= 30
fechamentos (historico_com_amostra_minima); abaixo disso o componente
fica NEUTRO - 1 derrota nao penaliza, 1 vitoria nao premia.
Item 3 (par×hora): avalia ja exige n>=30; aqui travam-se os casos de
ZERO amostras (lista vazia e grupo sem nenhuma liquidada).
Fonte das ops em sombra: ops_liquidadas le o journal read-only.
"""
import sqlite3

from engine.data.forex_pair_ranking import (
    MIN_OPS_HISTORICO, composite_score, historico_com_amostra_minima,
    rank_candidates)
from engine.data.journal_ops import ops_liquidadas
from engine.data.par_hora_bloqueio import avalia

REF = 1_800_000_000


def _stats(trades, hit_rate):
    wins = int(round(hit_rate * trades)) if trades else 0
    return {'symbol': 'frxEURUSD', 'trades': trades, 'wins': wins,
            'losses': trades - wins, 'hit_rate': hit_rate,
            'last_results': [], 'votes': 0}


# ---------- item 10: helper (borda da amostra minima) ----------

def test_helper_zero_amostras_e_neutro():
    assert historico_com_amostra_minima(_stats(0, None)) is None
    assert historico_com_amostra_minima(
        {'symbol': 'frxEURUSD', 'trades': 0, 'wins': 0, 'losses': 0,
         'hit_rate': None, 'last_results': [], 'votes': 0}) is None


def test_helper_uma_derrota_nao_penaliza():
    assert historico_com_amostra_minima(_stats(1, 0.0)) is None


def test_helper_uma_vitoria_nao_premia():
    assert historico_com_amostra_minima(_stats(1, 1.0)) is None


def test_helper_29_nunca_usa():
    assert historico_com_amostra_minima(_stats(29, 0.0)) is None
    assert historico_com_amostra_minima(_stats(29, 1.0)) is None
    assert historico_com_amostra_minima(_stats(29, 0.5)) is None


def test_helper_30_usa_hit_rate():
    assert historico_com_amostra_minima(_stats(30, 0.5)) == 0.5
    # com amostra suficiente a penalidade EXISTE (0/30 = 0.0)
    assert historico_com_amostra_minima(_stats(30, 0.0)) == 0.0
    assert historico_com_amostra_minima(_stats(30, 1.0)) == 1.0


def test_helper_invalido_fail_closed():
    assert historico_com_amostra_minima(None) is None
    assert historico_com_amostra_minima('x') is None
    assert historico_com_amostra_minima({}) is None
    assert historico_com_amostra_minima({'trades': '30'}) is None
    assert historico_com_amostra_minima({'trades': True}) is None
    assert historico_com_amostra_minima({'trades': -1}) is None
    assert historico_com_amostra_minima({'trades': 30}) is None
    assert historico_com_amostra_minima(
        {'trades': 30, 'hit_rate': 'x'}) is None
    assert historico_com_amostra_minima(
        {'trades': 30, 'hit_rate': 2.0}) is None
    # min_ops invalido volta ao default (30), nao inventa nem quebra
    assert historico_com_amostra_minima(_stats(15, 0.0),
                                        min_ops=0) is None
    assert historico_com_amostra_minima(_stats(15, 0.0),
                                        min_ops='x') is None
    assert historico_com_amostra_minima(_stats(30, 0.5),
                                        min_ops=0) == 0.5


def test_helper_min_ops_e_30():
    assert MIN_OPS_HISTORICO == 30


# ---------- item 10: ranking (sem amostra = sem penalidade) ----------

def _cands():
    return [{'symbol': 'frxEURUSD', 'payout': 1.95, 'feed_ok': True},
            {'symbol': 'frxUSDJPY', 'payout': 1.95, 'feed_ok': True}]


def test_ranking_uma_derrota_igual_sem_historico():
    h = historico_com_amostra_minima(_stats(1, 0.0))
    rank = rank_candidates(_cands(), historico={'frxEURUSD': h})
    rank_sem = rank_candidates(_cands(), historico={})
    assert [r['symbol'] for r in rank] == ['frxEURUSD', 'frxUSDJPY']
    assert rank[0]['score'] == rank_sem[0]['score']
    assert rank[1]['score'] == rank_sem[1]['score']
    # e o neutro de fato: mesmo score que composite sem historico
    assert rank[0]['score'] == composite_score(1.95, None, None)


def test_ranking_30_derrotas_penaliza_e_30_vitorias_premia():
    h_ruim = historico_com_amostra_minima(_stats(30, 0.0))
    rank = rank_candidates(_cands(), historico={'frxEURUSD': h_ruim})
    assert [r['symbol'] for r in rank] == ['frxUSDJPY', 'frxEURUSD']
    assert rank[1]['score'] < rank[0]['score']
    h_bom = historico_com_amostra_minima(_stats(30, 1.0))
    rank2 = rank_candidates(_cands(), historico={'frxEURUSD': h_bom})
    assert [r['symbol'] for r in rank2] == ['frxEURUSD', 'frxUSDJPY']
    assert rank2[0]['score'] > rank2[1]['score']


# ---------- item 3: zero amostras no avalia ----------

def _ops_sem_resultado(par, hora_brt, n):
    base = REF - ((REF - 3 * 3600) % 86400) + hora_brt * 3600
    return [{'decided_at': base + i, 'result': 'pending', 'symbol': par}
            for i in range(n)]


def test_avalia_zero_ops_nada_sugerido():
    r = avalia([])
    assert r == {'sugeridos': [], 'avaliados': 0,
                 'amostra_insuficiente': [], 'sem_breakeven': []}
    assert avalia(None) == r


def test_avalia_zero_liquidadas_nunca_sugere():
    # 30 decididas, ZERO liquidadas: vai para amostra_insuficiente
    # com n=0 e nunca e sugerida (nao e banimento por falta de dado)
    r = avalia(_ops_sem_resultado('EURUSD', 10, 30))
    assert r['sugeridos'] == []
    assert r['avaliados'] == 0
    assert r['amostra_insuficiente'] == [{'par': 'EURUSD', 'hora_brt': 10,
                                          'n': 0}]


def test_avalia_uma_liquidada_em_30_nunca_sugere():
    base = REF - ((REF - 3 * 3600) % 86400) + 10 * 3600
    ops = _ops_sem_resultado('EURUSD', 10, 29) + [
        {'decided_at': base + 29, 'result': 'loss', 'symbol': 'EURUSD',
         'profit': -1.0}]
    r = avalia(ops)
    assert r['sugeridos'] == []
    assert r['amostra_insuficiente'] == [{'par': 'EURUSD', 'hora_brt': 10,
                                          'n': 1}]


# ---------- fonte das ops: journal read-only ----------

_DDL = (
    "CREATE TABLE signals (id INTEGER PRIMARY KEY, symbol TEXT NOT NULL)",
    "CREATE TABLE decisions (id INTEGER PRIMARY KEY,"
    " signal_id INTEGER NOT NULL)",
    "CREATE TABLE order_intents (idempotency_key TEXT PRIMARY KEY,"
    " decision_id INTEGER NOT NULL, created_ms INTEGER NOT NULL,"
    " state TEXT NOT NULL, settle_profit TEXT)",
)


def _journal():
    conn = sqlite3.connect(':memory:')
    for ddl in _DDL:
        conn.execute(ddl)
    conn.execute("INSERT INTO signals VALUES (1, 'frxEURUSD')")
    conn.execute("INSERT INTO signals VALUES (2, 'frxUSDJPY')")
    conn.execute("INSERT INTO decisions VALUES (1, 1)")
    conn.execute("INSERT INTO decisions VALUES (2, 2)")
    rows = [
        ('k1', 1, 1_800_000_000_000, 'settled', '0.95'),
        ('k2', 2, 1_800_000_900_000, 'settled', '-1.0'),
        ('k3', 1, 1_800_001_800_000, 'intent', '0.95'),
        ('k4', 1, 1_800_002_700_000, 'settled', None),
        ('k5', 1, 1_800_003_600_000, 'settled', 'lixo'),
        ('k6', 2, 1_800_004_500_000, 'resolved_no_buy', '0.5'),
    ]
    for key, did, ms, state, profit in rows:
        conn.execute(
            "INSERT INTO order_intents VALUES (?, ?, ?, ?, ?)",
            (key, did, ms, state, profit))
    return conn


def test_ops_liquidadas_do_journal():
    ops = ops_liquidadas(_journal())
    ops = sorted(ops, key=lambda d: d['decided_at'])
    assert ops == [
        {'decided_at': 1_800_000_000, 'symbol': 'frxEURUSD',
         'result': 'win', 'profit': 0.95},
        {'decided_at': 1_800_000_900, 'symbol': 'frxUSDJPY',
         'result': 'loss', 'profit': -1.0},
    ]


def test_ops_liquidadas_vazio_e_invalido():
    conn = sqlite3.connect(':memory:')
    for ddl in _DDL:
        conn.execute(ddl)
    assert ops_liquidadas(conn) == []
    assert ops_liquidadas(None) == []
    assert ops_liquidadas('x') == []
    # tabela ausente = [] (fail-closed, nunca quebra a borda)
    assert ops_liquidadas(sqlite3.connect(':memory:')) == []
