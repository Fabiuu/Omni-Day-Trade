"""Testes do backtest offline (item 4).

Replay sobre a fixture SINTETICA tests/analysis/fixtures/
candles_frxEURUSD.json (seed 42, so para teste — nunca e dado real da
Deriv). A metrica esperada e conferida de forma independente a partir
das ops do motor; o determinismo e a convencao de payout sao testados
a parte, incluindo o mutante do payout.
"""
import json
from pathlib import Path

import pytest

from analysis import backtest as obt
from analysis import candles as dl
from engine.backtest.backtest_m15 import simula_par
from engine.backtest.payout_map import PAYOUT_PADRAO

FIXTURE = Path(__file__).parent / 'fixtures' / 'candles_frxEURUSD.json'


def carrega_fixture():
    """Rows da fixture; falha se o cabecalho nao disser que e sintetica."""
    doc = json.loads(FIXTURE.read_text(encoding='utf-8'))
    assert doc['sintetica'] is True
    assert doc['symbol'] == 'frxEURUSD'
    assert doc['granularity_s'] == 900
    return dl.valida_candles(doc['candles'])


def _dir_com_fixture(tmp_path):
    dl.salva_candles(tmp_path, 'frxEURUSD', carrega_fixture())
    return tmp_path


def _esperado(rows):
    """Metricas recomputadas das ops (agregacao independente do relatorio)."""
    from engine.backtest.backtest_m15 import candles_de_json
    ops = simula_par('frxEURUSD', candles_de_json('frxEURUSD', rows))
    liq = [o for o in ops if o['result'] in ('win', 'loss')]
    wins = sum(1 for o in liq if o['result'] == 'win')
    empates = sum(1 for o in ops if o['result'] == 'empate')
    pnl = sum(o['pnl'] for o in liq)
    return ops, {'n': len(liq), 'wins': wins, 'losses': len(liq) - wins,
                 'empates': empates, 'profit_total': round(pnl, 6)}


def test_replay_gera_trades_e_metricas_corretas(tmp_path):
    rows = carrega_fixture()
    assert len(rows) == 300
    rel = obt.gerar_relatorio(_dir_com_fixture(tmp_path))
    assert rel['payout'] == PAYOUT_PADRAO == 1.75
    assert rel['payout_convencao'] == 'TOTAL'
    assert rel['stake'] == 1.0
    assert rel['pares_sem_dados'] == []
    ops, esp = _esperado(rows)
    assert len(ops) > 100
    # valores dourados da fixture (seed 42): se a estrategia do motor
    # mudar, este teste quebra de proposito e os valores sao revisados.
    assert (esp['n'], esp['wins'], esp['losses'], esp['empates']) == (
        276, 125, 151, 4)
    assert esp['profit_total'] == -57.25
    total = rel['total']
    assert total['n'] == esp['n']
    assert total['wins'] == esp['wins']
    assert total['losses'] == esp['losses']
    assert total['empates'] == esp['empates']
    assert total['profit_total'] == esp['profit_total']
    assert total['win_rate'] == pytest.approx(esp['wins'] / esp['n'])
    assert total['ev'] == pytest.approx(esp['profit_total'] / esp['n'],
                                        abs=1e-6)
    assert total['breakeven'] == pytest.approx(1 / 1.75)
    assert total['acima_breakeven'] == (
        total['win_rate'] > total['breakeven'])
    assert rel['pares']['frxEURUSD'] == total
    # o total do motor (roda/relatorio) bate com o nosso
    assert rel['motor_total_n'] == esp['n']
    assert rel['motor_total_pnl'] == pytest.approx(esp['profit_total'])


def test_determinismo_mesma_entrada_mesma_saida(tmp_path):
    saida1, saida2 = tmp_path / 'a', tmp_path / 'b'
    assert obt.main(['--candles', str(_dir_com_fixture(tmp_path)),
                     '--saida', str(saida1)]) == 0
    assert obt.main(['--candles', str(tmp_path),
                     '--saida', str(saida2)]) == 0
    assert (saida1 / 'relatorio.json').read_bytes() == \
        (saida2 / 'relatorio.json').read_bytes()
    assert (saida1 / 'relatorio.md').read_bytes() == \
        (saida2 / 'relatorio.md').read_bytes()


def test_velas_insuficientes_sem_trades(tmp_path):
    rows = carrega_fixture()[:100]
    dl.salva_candles(tmp_path, 'frxEURUSD', rows)
    rel = obt.gerar_relatorio(tmp_path)
    assert rel['total']['n'] == 0
    assert rel['total']['win_rate'] is None
    assert rel['pares_sem_dados'] == ['frxEURUSD']


def test_empate_e_devolucao_fora_da_contagem(tmp_path):
    rows = carrega_fixture()
    rel = obt.gerar_relatorio(_dir_com_fixture(tmp_path))
    total = rel['total']
    # a fixture tem velas planas (fecho == abertura): empates existem e
    # nao entram em n (que so soma wins + losses)
    assert total['empates'] > 0
    assert total['n'] == total['wins'] + total['losses']


def test_convencao_payout_total_e_mutante(tmp_path):
    d = _dir_com_fixture(tmp_path)
    base = obt.gerar_relatorio(d)
    assert base['total']['breakeven'] == pytest.approx(1 / 1.75)
    # mutante: payout 1.75 -> 1.85 TEM que mudar o lucro (win paga
    # stake*(payout-1)); se o teste nao sentir, o payout esta ignorado.
    outro = obt.gerar_relatorio(d, payout=1.85)
    assert outro['total']['breakeven'] == pytest.approx(1 / 1.85)
    assert outro['total']['profit_total'] != base['total']['profit_total']
    assert outro['total']['profit_total'] > base['total']['profit_total']


def test_cli_codigos_de_saida(tmp_path):
    # 2 = argumentos invalidos
    assert obt.main(['--candles', str(tmp_path), '--saida',
                     str(tmp_path / 's'), '--pares', 'frxXXXYYY']) == 2
    assert obt.main(['--candles', str(tmp_path), '--saida',
                     str(tmp_path / 's'), '--stake', '0']) == 2
    # 1 = erro de dados (diretorio sem velas / par pedido sem arquivo)
    assert obt.main(['--candles', str(tmp_path), '--saida',
                     str(tmp_path / 's')]) == 1
    d = _dir_com_fixture(tmp_path)
    assert obt.main(['--candles', str(d), '--saida',
                     str(tmp_path / 's'), '--pares', 'frxGBPUSD']) == 1
    # 0 = ok, e o markdown traz o total
    assert obt.main(['--candles', str(d), '--saida',
                     str(tmp_path / 's')]) == 0
    md = (tmp_path / 's' / 'relatorio.md').read_text(encoding='utf-8')
    assert 'Backtest offline M15 (item 4)' in md
    assert 'payout TOTAL 1.75' in md
    assert 'NAO e garantia' in md
