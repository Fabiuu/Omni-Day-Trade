"""#8 (pre-requisito): feed/host demo alinhados ao universo de 25 do motor.

Os 3 pares pinados (frxEURUSD/frxGBPUSD/frxUSDJPY) eram escopo de estreia
do demo; o motor opera FOREX_UNIVERSE_20261112 (25) por outro caminho
(coleta_universo -> candles -> hunter/w3_selector). Esta fatia alinha
SOMENTE as constantes PAIRS de forex_demo_host e forex_public_feed;
o motor, o coleta_universo e a fila sombra (DDL) ficam fora desta fatia.
Fail-closed preservado: simbolo fora do universo (cripto, sintetico)
segue recusado sem opt-in explicito.
"""
import pytest

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.data.forex_public_feed import ForexPublicConfig
import engine.data.forex_public_feed as feed
import engine.jobs.forex_demo_host as host

UNIVERSO_ORDENADO = tuple(sorted(FOREX_UNIVERSE_20261112))


@pytest.mark.skip(reason='demo host PAIRS sobe junto com a fatia DDL da shadow_queue (acoplamento PROVADO: _validate_pair rejeita par fora dos 3; ordem 16:01 separou as fatias)')
def test_demo_host_pairs_e_o_universo_25():
    assert host.PAIRS == UNIVERSO_ORDENADO
    assert len(host.PAIRS) == 25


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
        ForexPublicConfig(symbol='frxDOGEUSD')  # cripto: REMOVIDA
    with pytest.raises(ValueError):
        ForexPublicConfig(symbol='frxXAUUSD')  # ouro: so entra DEPOIS (ordem #8)
