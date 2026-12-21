"""issue 61 + frente 6: gate Kelly no runner (>=200 liquidadas,
acerto > breakeven+2pp) atras da chave kelly_gate_ativo (padrao
desligado), fail-closed, sem mudar clamp/base."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.risk.stake_cadeia import kelly_apto_de_ops, stake_final
import scripts.aceite_1_live_demo as runner


def _ops(n, wins, payout=2.0):
    return ([{'result': 'win', 'payout': payout}] * wins
            + [{'result': 'loss', 'payout': payout}] * (n - wins))


def test_fronteira_199_200():
    assert kelly_apto_de_ops(_ops(199, 199)) is False
    assert kelly_apto_de_ops(_ops(200, 200)) is True


def test_acerto_fronteira_breakeven_mais_2pp():
    # payout 2.0: breakeven 0.50, limiar 0.52 (estrito).
    assert kelly_apto_de_ops(_ops(200, 104)) is False
    assert kelly_apto_de_ops(_ops(200, 105)) is True
    # payout 1.75: breakeven ~0.5714, limiar ~0.5914.
    assert kelly_apto_de_ops(_ops(200, 118, payout=1.75)) is False
    assert kelly_apto_de_ops(_ops(200, 119, payout=1.75)) is True


def test_empate_fora_da_contagem():
    ops = _ops(199, 199) + [{'result': 'empate', 'payout': 2.0}] * 50
    assert kelly_apto_de_ops(ops) is False
    ops = _ops(200, 105) + [{'result': 'empate', 'payout': 2.0}] * 50
    assert kelly_apto_de_ops(ops) is True


def test_duvida_e_false():
    base = _ops(200, 150)
    for ruim in (
            None, 'ops', [None] * 200,
            base + [{'result': 'win', 'payout': 1.0}],
            base + [{'result': 'win', 'payout': '2.0'}],
            base + [{'result': 'win', 'payout': float('nan')}],
            base + [{'result': 'win', 'payout': True}],
            base + [{'result': 'desconhecido', 'payout': 2.0}],
            base + [{'payout': 2.0}],
            []):
        assert kelly_apto_de_ops(ruim) is False, ruim


def _journal(n, wins, conta='DEMO'):
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE decisions (id INTEGER PRIMARY KEY,'
                ' payout REAL, conta TEXT)')
    con.execute('CREATE TABLE order_intents (decision_id INTEGER,'
                ' state TEXT, settle_profit REAL)')
    for i in range(n):
        con.execute('INSERT INTO decisions VALUES (?,?,?)',
                    (i, 2.0, conta))
        con.execute('INSERT INTO order_intents VALUES (?,?,?)',
                    (i, 'settled', 1.0 if i < wins else -1.0))
    return con


def test_runner_journal_e_saldo():
    saldo = {'balance': '2000', 'currency': 'USD'}
    assert runner._kelly_runner(_journal(200, 105), saldo, gate_ativo=True) == (True, 2000.0)
    assert runner._kelly_runner(_journal(199, 199), saldo, gate_ativo=True) == (False, None)
    assert runner._kelly_runner(_journal(200, 104), saldo, gate_ativo=True) == (False, None)
    # Conta fora do DEMO nao conta para o gate do runner DEMO.
    assert runner._kelly_runner(
        _journal(200, 200, conta='REAL'), saldo, gate_ativo=True) == (False, None)
    for saldo_ruim in (None, {}, {'balance': 'x', 'currency': 'USD'},
                       {'balance': '2000', 'currency': 'EUR'},
                       {'balance': '-5', 'currency': 'USD'}, 0):
        assert runner._kelly_runner(
            _journal(200, 200), saldo_ruim,
            gate_ativo=True) == (False, None)
    assert runner._kelly_runner(None, saldo, gate_ativo=True) == (False, None)


def test_chave_desligada_nunca_libera():
    # Frente 6: padrao de fabrica desligado (sem gate_ativo, False ou
    # tipo errado) = base fixa mesmo com historico apto e saldo alto.
    saldo = {'balance': '2000', 'currency': 'USD'}
    assert runner._kelly_runner(_journal(200, 200), saldo) == (False, None)
    for ruim in (False, 'sim', 1, None):
        assert runner._kelly_runner(
            _journal(200, 200), saldo, gate_ativo=ruim) == (False, None)
    # Chave ligada + historico apto libera (gate historico intacto).
    assert runner._kelly_runner(
        _journal(200, 200), saldo, gate_ativo=True) == (True, 2000.0)


def test_clamp_e_base_intactos():
    r = stake_final(confianca=0.7, calibrada=True, kelly_apto=True,
                    saldo=2000.0)
    assert r['base'] == 5.0
    r = stake_final(confianca=0.7, calibrada=True, kelly_apto=False,
                    saldo=2000.0)
    assert r['base'] == 1.0
