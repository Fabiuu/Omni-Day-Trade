"""#8 (pre-requisito): feed publico alinhado ao universo de 25 do motor.

Os 3 pares pinados (frxEURUSD/frxGBPUSD/frxUSDJPY) eram escopo de estreia
do demo; o motor opera FOREX_UNIVERSE_20261112 (25) por outro caminho
(coleta_universo -> candles -> hunter/w3_selector). O host DEMO legado
que tambem pinava 3 pares saiu na frente 3 lote 3 (smoke decidido e
cluster removido); aqui fica a constante PAIRS de forex_public_feed.
Fail-closed preservado: simbolo fora do universo segue recusado
sem opt-in explicito.
"""
import pytest

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.data.forex_public_feed import ForexPublicConfig
import engine.data.forex_public_feed as feed

UNIVERSO_ORDENADO = tuple(sorted(FOREX_UNIVERSE_20261112))


def test_public_feed_pairs_e_o_universo_25():
    assert feed.PAIRS == UNIVERSO_ORDENADO
    assert len(feed.PAIRS) == 25


def test_feed_aceita_par_do_universo_que_nao_era_dos_3():
    cfg = ForexPublicConfig(symbol='frxAUDCAD')
    assert cfg.symbol == 'frxAUDCAD'


def test_feed_segue_recusando_fora_do_universo():
    with pytest.raises(ValueError):
        ForexPublicConfig(symbol='R_100')  # sintetico: BANNED
    with pytest.raises(ValueError):
        ForexPublicConfig(symbol='frxXAUUSD')  # ouro: so entra DEPOIS (ordem #8)
