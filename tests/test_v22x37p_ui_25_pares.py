import re
from pathlib import Path

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.api import painel_estatico
from engine.storage.forex_status import read_forex_status
import pytest

RAIZ = Path(__file__).resolve().parents[1]


def _lista_ts():
    txt = (RAIZ / 'web' / 'lib' / 'forex-pares.ts').read_text(encoding='utf-8')
    return re.findall(r"'(frx[A-Z]{6})'", txt)


def test_lista_web_igual_ao_universo_python_sem_repeticao():
    pares = _lista_ts()
    assert len(pares) == 25 and len(set(pares)) == 25
    assert set(pares) == set(FOREX_UNIVERSE_20261112)


def test_whitelist_do_painel_estatico_igual_ao_universo():
    assert painel_estatico._SIMBOLOS == set(FOREX_UNIVERSE_20261112)


def test_rotas_web_tem_os_25_e_nao_a_lista_fixa_de_3():
    ref = set(_lista_ts())
    for rel in ('api/forex/status/route.ts', 'api/forex/candles/route.ts',
                'api/continuo/status/route.ts'):
        txt = (RAIZ / 'web' / 'app' / rel).read_text(encoding='utf-8')
        assert 'FOREX_PARES' in txt, rel
        if 'candles' not in rel:  # status/continuo ficam autocontidos (harness de paridade copia so o route.ts)
            assert set(re.findall(r"'(frx[A-Z]{6})'", txt)) == ref, rel
        assert "'frxEURUSD','frxGBPUSD','frxUSDJPY'" not in txt.replace(' ', ''), rel
    painel = (RAIZ / 'web' / 'app' / 'config' / 'config-extras.tsx').read_text(encoding='utf-8')  # reapontado p/ engrenagem, lote aprovado 04/12
    assert 'FOREX_PARES.map' in painel


@pytest.mark.parametrize('par', ['frxAUDCAD', 'frxUSDPLN', 'frxEURUSD'])
def test_read_forex_status_aceita_os_25(par, tmp_path):
    r = read_forex_status(tmp_path / 'inexistente.db', symbol=par, now_epoch=1000.0)
    assert r['symbol'] == par and r['status'] == 'unavailable'


@pytest.mark.parametrize('ruim', ['bitcoin', 'R_100', 'frxXXXYYY', ''])
def test_read_forex_status_recusa_fora_do_universo(ruim, tmp_path):
    with pytest.raises(ValueError, match='invalid_symbol'):
        read_forex_status(tmp_path / 'x.db', symbol=ruim, now_epoch=1000.0)
