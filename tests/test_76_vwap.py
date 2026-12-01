"""Testes para VWAP intradiário (engine/signals/vwap.py).

- Cálculo manual em exemplo pequeno
- Sem lookahead (usa apenas candles até current_epoch)
- Sem volume => indisponível (None)
- Reinício por dia UTC
"""
import math
from engine.signals.vwap import (
    CandleWithVolume,
    compute_vwap_intraday,
    compute_vwap_from_candles,
    VWAPResult,
)
from engine.models import Candle


def make_candle(epoch: int, open_: float, high: float, low: float, close: float, volume: float) -> CandleWithVolume:
    return CandleWithVolume(
        symbol="XYZ1",
        granularity_s=60,
        epoch=epoch,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=volume,
    )


def test_vwap_simple_manual_calculation():
    """
    Teste manual: 3 candles no mesmo dia UTC.
    
    Candle 1: epoch=1000 (dia 0), high=110, low=100, close=105, volume=10
    Candle 2: epoch=1060, high=115, low=105, close=110, volume=20
    Candle 3: epoch=1120, high=120, low=110, close=115, volume=30
    
    current_epoch = 1200 (mesmo dia)
    
    Preços típicos:
    - (110+100+105)/3 = 105
    - (115+105+110)/3 = 110
    - (120+110+115)/3 = 115
    
    VWAP = (105*10 + 110*20 + 115*30) / (10+20+30)
         = (1050 + 2200 + 3450) / 60
         = 6700 / 60 = 111.666...
    
    Variância ponderada:
    - 10*(105-111.667)^2 = 10*44.44 = 444.4
    - 20*(110-111.667)^2 = 20*2.78 = 55.6
    - 30*(115-111.667)^2 = 30*11.11 = 333.3
    Soma = 833.3 / 60 = 13.89
    Std = sqrt(13.89) = 3.727
    
    Bandas 2std: 111.667 ± 7.454 => [104.21, 119.12]
    """
    candles = [
        make_candle(1000, 102, 110, 100, 105, 10),
        make_candle(1060, 107, 115, 105, 110, 20),
        make_candle(1120, 112, 120, 110, 115, 30),
    ]
    
    result = compute_vwap_intraday(candles, current_epoch=1200, num_std=2.0)
    
    assert result.candle_count == 3
    assert result.cumulative_volume == 60.0
    assert math.isclose(result.vwap, 111.66666666666667, rel_tol=1e-9)
    assert math.isclose(result.std_dev, 3.7267799625, rel_tol=1e-6)
    assert math.isclose(result.upper_band, 111.66666666666667 + 2 * 3.7267799625, rel_tol=1e-6)
    assert math.isclose(result.lower_band, 111.66666666666667 - 2 * 3.7267799625, rel_tol=1e-6)


def test_vwap_no_volume_returns_none():
    """Candles sem volume => VWAP indisponível (None)."""
    candles = [
        CandleWithVolume("XYZ1", 60, 1000, 100, 110, 90, 105, 0),      # volume = 0
        CandleWithVolume("XYZ1", 60, 1060, 105, 115, 100, 110, -1),   # volume negativo
        CandleWithVolume("XYZ1", 60, 1120, 110, 120, 105, 115, float('nan')),  # volume NaN
    ]
    
    result = compute_vwap_intraday(candles, current_epoch=1200)
    
    assert result.vwap is None
    assert result.upper_band is None
    assert result.lower_band is None
    assert result.std_dev is None
    assert result.cumulative_volume == 0.0
    assert result.candle_count == 3  # candles do dia contam, mas sem volume válido


def test_vwap_mixed_volume_some_none():
    """Alguns candles com volume, outros sem => usa apenas os com volume."""
    candles = [
        make_candle(1000, 100, 110, 90, 100, 10),    # volume OK
        make_candle(1060, 100, 110, 90, 100, 0),     # sem volume
        make_candle(1120, 100, 110, 90, 100, 20),    # volume OK
    ]
    
    result = compute_vwap_intraday(candles, current_epoch=1200)
    
    # Apenas 2 candles com volume: typical price = 100 para ambos
    # VWAP = (100*10 + 100*20) / 30 = 100
    assert result.candle_count == 2
    assert result.cumulative_volume == 30.0
    assert result.vwap == 100.0
    assert result.std_dev == 0.0  # todos iguais


def test_vwap_resets_at_utc_midnight():
    """VWAP reinicia à meia-noite UTC (não acumula dia anterior)."""
    # Dia 1: epoch 86400 = 2020-01-01 00:00:00 UTC
    # Dia 2: epoch 172800 = 2020-01-02 00:00:00 UTC
    
    candles = [
        # Dia 1 (ontem) - volume alto, preço alto
        make_candle(86000, 200, 210, 190, 200, 1000),
        # Dia 2 (hoje) - volume baixo, preço baixo
        make_candle(172860, 100, 110, 90, 100, 10),
        make_candle(172920, 100, 110, 90, 100, 10),
    ]
    
    # current_epoch no dia 2
    result = compute_vwap_intraday(candles, current_epoch=173000)
    
    # Deve ignorar candles do dia 1 (epoch < 172800)
    assert result.candle_count == 2
    assert result.vwap == 100.0
    assert result.cumulative_volume == 20.0


def test_vwap_no_lookahead_excludes_future_candles():
    """Candles com epoch > current_epoch são excluídos (sem lookahead)."""
    candles = [
        make_candle(1000, 100, 110, 90, 100, 10),   # passado
        make_candle(1060, 100, 110, 90, 100, 10),   # passado
        make_candle(2000, 200, 210, 190, 200, 100), # futuro (epoch > current_epoch)
    ]
    
    result = compute_vwap_intraday(candles, current_epoch=1200)
    
    assert result.candle_count == 2
    assert result.vwap == 100.0
    assert result.cumulative_volume == 20.0


def test_vwap_empty_list():
    """Lista vazia => resultado vazio com None."""
    result = compute_vwap_intraday([], current_epoch=1200)
    
    assert result.vwap is None
    assert result.upper_band is None
    assert result.lower_band is None
    assert result.std_dev is None
    assert result.cumulative_volume == 0.0
    assert result.candle_count == 0


def test_vwrap_single_candle():
    """Um único candle com volume => VWAP = preço típico, std = 0."""
    candles = [make_candle(1000, 100, 110, 90, 100, 50)]
    
    result = compute_vwap_intraday(candles, current_epoch=1200)
    
    assert result.candle_count == 1
    assert result.vwap == 100.0  # (110+90+100)/3
    assert result.std_dev == 0.0
    assert result.upper_band == 100.0
    assert result.lower_band == 100.0


def test_compute_vwap_from_candles_wrapper():
    """Wrapper com candles padrão + lista de volumes separados."""
    candles = [
        Candle("XYZ1", 60, 1000, 100, 110, 90, 100),
        Candle("XYZ1", 60, 1060, 100, 110, 90, 100),
        Candle("XYZ1", 60, 1120, 100, 110, 90, 100),
    ]
    volumes = [10.0, 20.0, 30.0]
    
    result = compute_vwap_from_candles(candles, volumes, current_epoch=1200)
    
    assert result.candle_count == 3
    assert result.vwap == 100.0


def test_compute_vwap_from_candles_mismatch_raises():
    """Tamanhos diferentes => ValueError."""
    candles = [Candle("XYZ1", 60, 1000, 100, 110, 90, 100)]
    volumes = [10.0, 20.0]
    
    try:
        compute_vwap_from_candles(candles, volumes, current_epoch=1200)
    except ValueError as e:
        assert "mesmo tamanho" in str(e)
    else:
        raise AssertionError("esperava ValueError")


def test_vwap_num_std_parameter():
    """Parâmetro num_std ajusta as bandas."""
    candles = [make_candle(1000, 100, 110, 90, 100, 10)]
    
    result_1std = compute_vwap_intraday(candles, current_epoch=1200, num_std=1.0)
    result_3std = compute_vwap_intraday(candles, current_epoch=1200, num_std=3.0)
    
    # Com 1 candle, std_dev = 0, então bandas = vwap
    assert result_1std.upper_band == result_1std.vwap
    assert result_3std.upper_band == result_3std.vwap
    
    # Testar com 2 candles diferentes
    candles2 = [
        make_candle(1000, 100, 110, 90, 100, 10),
        make_candle(1060, 110, 120, 100, 110, 10),
    ]
    result_1std = compute_vwap_intraday(candles2, current_epoch=1200, num_std=1.0)
    result_2std = compute_vwap_intraday(candles2, current_epoch=1200, num_std=2.0)
    
    assert result_2std.upper_band > result_1std.upper_band
    assert result_2std.lower_band < result_1std.lower_band
