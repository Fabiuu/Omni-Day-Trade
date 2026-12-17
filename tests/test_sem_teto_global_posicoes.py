"""Sem teto global nem por par: empilhar mesma direcao segue."""
import sqlite3

from scripts.aceite_1_live_demo import _disponibilidade_borda_demo96


def _conn(ocupados):
    conn = sqlite3.connect(':memory:')
    conn.execute("CREATE TABLE order_intents (scope TEXT, state TEXT,"
                 " contract_id INTEGER)")
    for i, s in enumerate(ocupados):
        conn.execute("INSERT INTO order_intents VALUES (?,"
                     " 'bought_unrecorded', ?)", ('demo:' + s, 900 + i))
    return conn


def test_muitos_abertos_nao_bloqueia_pares_livres():
    ocupados = ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY', 'frxAUDUSD']
    abertos, occ, motivo = _disponibilidade_borda_demo96(
        _conn(ocupados), ocupados + ['frxUSDCAD'])
    assert abertos == 4
    assert occ == set(ocupados)
    assert motivo is None


def test_todos_ocupados_seguem_elegiveis_para_empilhar():
    # Analise continua e empilhar na mesma direcao: nenhum par sai
    # da fila por estar ocupado.
    ocupados = ['frxEURUSD', 'frxGBPUSD']
    abertos, occ, motivo = _disponibilidade_borda_demo96(
        _conn(ocupados), ocupados)
    assert abertos == 2
    assert occ == set(ocupados)
    assert motivo is None
