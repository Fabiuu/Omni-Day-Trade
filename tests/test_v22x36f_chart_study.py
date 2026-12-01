"""Estudo de grafico calculado (decisão registrada + item 8 +DI/-DI)."""
import pytest

from engine.models import Candle
from engine.signals.chart_study import (CHART_SIGNAL_NAMES,
                                        compute_chart_study)


def _vela(i, abertura, alta, baixa, fecho):
    return Candle(symbol='frxEURUSD', granularity_s=60, epoch=1000000 + i * 60,
                  open=abertura, high=alta, low=baixa, close=fecho)


def _serie_tendencia(n, inicio=1.10, passo=0.0004):
    velas = []
    preco = inicio
    for i in range(n):
        velas.append(_vela(i, preco, preco + abs(passo), preco - abs(passo) * 0.3,
                           preco + passo))
        preco += passo
    return velas


def test_nomes_fixos_e_faixa():
    velas = _serie_tendencia(300)
    sinais = compute_chart_study(velas)
    assert tuple(sinais.keys()) == CHART_SIGNAL_NAMES
    assert all(v in (-1, 0, 1) for v in sinais.values())


def test_poucos_candles_fecha():
    with pytest.raises(ValueError):
        compute_chart_study(_serie_tendencia(30))


def test_plus_di_cross_tendencia_alta():
    velas = _serie_tendencia(300, passo=0.0008)
    sinais = compute_chart_study(velas)
    # tendencia de alta persistente: +DI deve superar -DI
    assert sinais['plus_di_cross'] == 1


def test_mtf_neutro_sem_750_velas():
    velas = _serie_tendencia(300)
    assert compute_chart_study(velas)['mtf_trend'] == 0


def test_mtf_tendencia_alta_com_750():
    velas = _serie_tendencia(760, passo=0.0002)
    sinais = compute_chart_study(velas)
    assert sinais['mtf_trend'] == 1


def test_padrao_engolfo_alta():
    velas = _serie_tendencia(300)
    i = len(velas)
    # penultima: baixa; ultima: engolfo de alta
    velas[-2] = _vela(i - 2, 1.2220, 1.2225, 1.2195, 1.2200)
    velas[-1] = _vela(i - 1, 1.2199, 1.2240, 1.2198, 1.2230)
    assert compute_chart_study(velas)['candle_pattern'] == 1


def test_doji_neutro():
    velas = _serie_tendencia(300)
    i = len(velas)
    velas[-1] = _vela(i - 1, 1.2200, 1.2250, 1.2150, 1.2202)
    assert compute_chart_study(velas)['candle_pattern'] == 0


def test_mtf_com_h1_consenso():
    velas = _serie_tendencia(760, passo=0.0002)
    # H1 propria em tendencia de alta (60 velas)
    h1 = []
    preco = 1.10
    for i in range(60):
        h1.append(Candle(symbol='frxEURUSD', granularity_s=3600,
                         epoch=900000 + i * 3600, open=preco,
                         high=preco + 0.002, low=preco - 0.0005,
                         close=preco + 0.002))
        preco += 0.002
    sinais = compute_chart_study(velas, h1_candles=h1)
    assert sinais['mtf_trend'] == 1


def test_mtf_h1_contra_zera_consenso():
    velas = _serie_tendencia(760, passo=0.0002)
    # H1 em tendencia de baixa: sem consenso = neutro
    h1 = []
    preco = 1.30
    for i in range(60):
        h1.append(Candle(symbol='frxEURUSD', granularity_s=3600,
                         epoch=900000 + i * 3600, open=preco,
                         high=preco + 0.0005, low=preco - 0.002,
                         close=preco - 0.002))
        preco -= 0.002
    sinais = compute_chart_study(velas, h1_candles=h1)
    assert sinais['mtf_trend'] == 0


def test_mtf_h1_poucas_velas_neutro():
    velas = _serie_tendencia(760, passo=0.0002)
    h1 = [Candle(symbol='frxEURUSD', granularity_s=3600,
                 epoch=900000 + i * 3600, open=1.1, high=1.11,
                 low=1.09, close=1.105) for i in range(10)]
    assert compute_chart_study(velas, h1_candles=h1)['mtf_trend'] == 0


def test_h1_atualiza_slot(monkeypatch):
    import asyncio
    from scripts.aceite_1_live_demo import _h1_atualiza

    class _WS:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def send(self, data):
            pass

        async def recv(self):
            import json as _j
            rows = [{'epoch': 900000 + i * 3600, 'open': 1.10 + i * 0.001,
                     'high': 1.11 + i * 0.001, 'low': 1.09 + i * 0.001,
                     'close': 1.105 + i * 0.001} for i in range(61)]
            return _j.dumps({'msg_type': 'candles', 'req_id': 1,
                             'candles': rows})

    def _connect(url, **kw):
        return _WS()

    monkeypatch.setenv('ODT_GRAFICO', '1')
    slot = {'candles': None, 'mono': None, 'symbol': None}
    asyncio.run(_h1_atualiza(slot, 'frxEURUSD', monotonic=lambda: 0.0,
                             connect_fn=_connect))
    assert len(slot['candles']) == 60
    assert slot['candles'][0].granularity_s == 3600
    # cache: mesma janela nao recoleta
    asyncio.run(_h1_atualiza(slot, 'frxEURUSD', monotonic=lambda: 100.0,
                             connect_fn=None))
    # flag OFF = slot inalterado
    monkeypatch.delenv('ODT_GRAFICO')
    slot2 = {'candles': None, 'mono': None, 'symbol': None}
    asyncio.run(_h1_atualiza(slot2, 'frxEURUSD', monotonic=lambda: 0.0,
                             connect_fn=_connect))
    assert slot2['candles'] is None
