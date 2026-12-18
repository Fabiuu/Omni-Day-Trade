"""issue 63: replay sintetico deterministico de decisoes rotuladas."""
import json
import random
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analysis.replay_decisoes import decisoes_rotuladas_do_journal, \
    relatorio_markdown, replay_decisoes


def _decisoes():
    base = 1700000000
    out = []
    for i in range(40):
        out.append({'symbol': 'frxEURUSD' if i % 2 else 'frxGBPUSD',
                    'direction': 'CALL' if i % 3 else 'PUT',
                    'epoch': base + i * 900, 'payout': 1.8,
                    'result': 'win' if i % 5 in (0, 1, 2) else 'loss'})
    out.append({'symbol': 'frxEURUSD', 'direction': 'CALL',
                'epoch': base + 40 * 900, 'payout': 1.8,
                'result': 'empate'})
    return out


def test_replay_deterministico_qualquer_ordem():
    decisoes = _decisoes()
    embaralhadas = list(decisoes)
    random.Random(63).shuffle(embaralhadas)
    a = replay_decisoes(decisoes)
    b = replay_decisoes(embaralhadas)
    assert a == b
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert relatorio_markdown(a) == relatorio_markdown(b)


def test_acerto_vs_breakeven():
    rel = replay_decisoes(_decisoes())
    total = rel['total']
    assert rel['decisoes'] == 41
    assert total['n'] == 40 and total['wins'] == 24
    assert total['empates'] == 1
    assert total['acerto'] == 0.6
    assert abs(total['breakeven'] - 1 / 1.8) < 1e-12
    assert total['acima_breakeven'] is True
    assert set(rel['por_direcao']) == {'CALL', 'PUT'}
    assert set(rel['por_par']) == {'frxEURUSD', 'frxGBPUSD'}
    # Sequencia canonica ordenada por epoch.
    epochs = [s['epoch'] for s in rel['sequencia']]
    assert epochs == sorted(epochs)


def test_invalidas_ignoradas_sem_inventar():
    decisoes = _decisoes() + [
        None, {}, {'symbol': 'frxEURUSD', 'direction': 'CALL',
                   'epoch': 1700000000, 'payout': 0.8, 'result': 'win'},
        {'symbol': 'frxEURUSD', 'direction': 'HOLD',
         'epoch': 1700000000, 'payout': 1.8, 'result': 'win'},
        {'symbol': 'frxEURUSD', 'direction': 'CALL', 'epoch': -1,
         'payout': 1.8, 'result': 'win'},
        {'symbol': 'frxEURUSD', 'direction': 'CALL',
         'epoch': 1700000000, 'payout': 1.8, 'result': 'talvez'}]
    rel = replay_decisoes(decisoes)
    assert rel['decisoes'] == 41
    assert rel['ignoradas'] == 6
    vazio = replay_decisoes([])
    assert vazio['total']['n'] == 0
    assert vazio['total']['acerto'] is None
    assert vazio['total']['conclusao'] == 'sem_amostra'


def test_journal_sintetico_sem_rede(tmp_path):
    db = tmp_path / 'journal.sqlite'
    con = sqlite3.connect(str(db))
    con.execute('CREATE TABLE signals (id INTEGER PRIMARY KEY,'
                ' symbol TEXT, epoch INTEGER)')
    con.execute('CREATE TABLE decisions (id INTEGER PRIMARY KEY,'
                ' signal_id INTEGER, direction TEXT, payout REAL,'
                ' duration_s INTEGER, approved INTEGER, stake REAL,'
                ' reasons TEXT, conta TEXT)')
    con.execute('CREATE TABLE order_intents (decision_id INTEGER,'
                ' state TEXT, settle_profit REAL, created_ms INTEGER,'
                ' settle_epoch INTEGER)')
    for i in range(10):
        con.execute('INSERT INTO signals VALUES (?,?,?)',
                    (i, 'frxEURUSD', 1700000000 + i * 900))
        con.execute('INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?,?)',
                    (i, i, 'CALL', 2.0, 900, 1, 1.0, '[]', 'DEMO'))
        con.execute('INSERT INTO order_intents VALUES (?,?,?,?,?)',
                    (i, 'settled', 1.0 if i < 6 else -1.0,
                     (1700000000 + i * 900) * 1000, 1700000900))
    # Decisao sem liquidacao nao entra (sem rotulo).
    con.execute('INSERT INTO signals VALUES (99,?,?)',
                ('frxEURUSD', 1700010000))
    con.execute('INSERT INTO decisions VALUES (99,99,?,?,?,?,?,?,?)',
                ('PUT', 2.0, 900, 1, 1.0, '[]', 'DEMO'))
    con.commit()
    rotuladas = decisoes_rotuladas_do_journal(con)
    con.close()
    assert len(rotuladas) == 10
    rel = replay_decisoes(rotuladas)
    assert rel['total']['n'] == 10 and rel['total']['wins'] == 6
    assert rel['total']['acerto'] == 0.6
    assert rel['total']['breakeven'] == 0.5
