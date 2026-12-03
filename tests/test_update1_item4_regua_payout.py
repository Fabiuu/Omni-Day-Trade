"""Item 4 (ordem registrada 03/12): backtest e vivo com a MESMA regua de
payout. Sem payout logado por borda/seletor/registro, o padrao e 1.75
(= piso vivo forex_min_payout_total), nao 1.85. Fonte unica do padrao:
engine/backtest/payout_map.py. O relatorio conta quem caiu no padrao."""
from engine.backtest import backtest_m15, payout_map
from engine.config import Settings


def test_padrao_deriva_do_piso_vivo():
    # Fonte unica de verdade: o default da config viva (ordem 03/12).
    assert payout_map.PAYOUT_PADRAO == float(
        Settings.model_fields['forex_min_payout_total'].default)


def test_fonte_unica_sem_duplicata():
    assert backtest_m15.PAYOUT_PADRAO is payout_map.PAYOUT_PADRAO


def test_relatorio_conta_quem_caiu_no_padrao(tmp_path):
    mapa, fontes, padrao = payout_map.monta(tmp_path, ['frxEURUSD'], ())
    assert mapa['frxEURUSD'] == 1.75 and fontes['frxEURUSD'] == 'padrao'
    assert padrao == ['frxEURUSD']
