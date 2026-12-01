"""Testes para Volume Profile / POC (engine/signals/volume_profile.py).

- Cálculo manual de overlap / conservação de massa
- POC determinístico e top regions com empates
- Candles ponto, fronteira, range plano
- Rejeição: embaralhado, duplicado, símbolo/granularidade mistos
- NaN/inf/negativo/volume ausente e OHLC inválido
- Sem dados fechados
- Candle futuro excluído sem lookahead
- Synthetic / volume indisponível recusado
- Label explícito de tick proxy
- Limites de bins e entrada
- Sem mutação
- Sem chamadas externas ou mudança de configuração runtime
"""
import math
from engine.signals.volume_profile import (
    VolumeProfileBin,
    VolumeProfileResult,
    compute_volume_profile,
)
from engine.signals.vwap import CandleWithVolume


def make_candle(
    epoch: int,
    open_: float,
    high: float,
    low: float,
    close: float,
    volume: float,
    symbol: str = "XYZ1",
    granularity_s: int = 60,
) -> CandleWithVolume:
    return CandleWithVolume(
        symbol=symbol,
        granularity_s=granularity_s,
        epoch=epoch,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=volume,
    )


# ============================================================
# Helpers para verificação de conservação de massa
# ============================================================

def _total_bin_volume(bins: tuple[VolumeProfileBin, ...]) -> float:
    return sum(b.volume for b in bins)


# ============================================================
# Testes de cálculo manual e conservação de massa
# ============================================================

def test_volume_profile_manual_overlap_conservation():
    """
    Teste manual com overlap exato:
    
    2 candles, granularity 60, current_epoch = 200 (ambos fechados: epoch+60 <= 200)
    Candle 1: epoch=100, low=100, high=110, volume=10
    Candle 2: epoch=160, low=105, high=115, volume=20
    
    Bins=2 => bin_width = (115-100)/2 = 7.5
    Bin 0: [100, 107.5), Bin 1: [107.5, 115] (inclui max)
    
    Candle 1 (100-110):
      Overlap Bin 0: 100-107.5 = 7.5 / 10 = 0.75 => 7.5 vol
      Overlap Bin 1: 107.5-110 = 2.5 / 10 = 0.25 => 2.5 vol
    
    Candle 2 (105-115):
      Overlap Bin 0: 105-107.5 = 2.5 / 10 = 0.25 => 5.0 vol
      Overlap Bin 1: 107.5-115 = 7.5 / 10 = 0.75 => 15.0 vol
    
    Total Bin 0: 12.5, Bin 1: 17.5, Soma = 30 (conservado)
    POC = midpoint of Bin 1 = (107.5+115)/2 = 111.25
    """
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),
        make_candle(160, 107, 115, 105, 110, 20),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=220, market_kind="forex", volume_source="trade", bins=2
    )
    
    assert result.available is True
    assert result.reason == "ok"
    assert result.candle_count == 2
    assert math.isclose(result.total_volume, 30.0, rel_tol=1e-9)
    assert len(result.bins) == 2
    
    # Conservação de massa
    assert math.isclose(_total_bin_volume(result.bins), 30.0, rel_tol=1e-9)
    
    # Bin 0: [100, 107.5) volume ~12.5
    assert math.isclose(result.bins[0].low, 100.0)
    assert math.isclose(result.bins[0].high, 107.5)
    assert math.isclose(result.bins[0].volume, 12.5, rel_tol=1e-9)
    
    # Bin 1: [107.5, 115] volume ~17.5
    assert math.isclose(result.bins[1].low, 107.5)
    assert math.isclose(result.bins[1].high, 115.0)
    assert math.isclose(result.bins[1].volume, 17.5, rel_tol=1e-9)
    
    # POC = midpoint do bin com maior volume (Bin 1)
    assert math.isclose(result.poc, 111.25, rel_tol=1e-9)
    
    # Top regions: Bin 1 primeiro (volume 17.5), depois Bin 0 (12.5)
    assert len(result.top_regions) == 2
    assert result.top_regions[0].volume == 17.5
    assert result.top_regions[1].volume == 12.5


def test_volume_profile_conservation_many_candles():
    """Conservação de massa com vários candles e bins."""
    candles = [
        make_candle(100, 100, 110, 90, 100, 10),
        make_candle(160, 100, 120, 95, 110, 20),
        make_candle(220, 110, 130, 105, 120, 30),
        make_candle(280, 120, 140, 115, 130, 40),
    ]
    total_input_vol = sum(c.volume for c in candles)
    
    result = compute_volume_profile(
        candles, current_epoch=400, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert math.isclose(result.total_volume, total_input_vol, rel_tol=1e-9)
    assert math.isclose(_total_bin_volume(result.bins), total_input_vol, rel_tol=1e-9)


# ============================================================
# POC determinístico e top regions com empates
# ============================================================

def test_poc_deterministic_tie_break_lower_price():
    """
    Dois bins com mesmo volume => POC do bin de preço mais baixo.
    Candle 1: low=100, high=110, vol=10
    Candle 2: low=110, high=120, vol=10
    Bins=2, bounds [100,120], width=10
    Bin 0: [100,110) - gets full vol from candle 1 = 10
    Bin 1: [110,120] - gets full vol from candle 2 = 10
    Tie => lower price (Bin 0) wins POC
    """
    candles = [
        make_candle(100, 105, 110, 100, 105, 10),
        make_candle(160, 115, 120, 110, 115, 10),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=2
    )
    
    assert result.available
    # Ambos bins têm volume 10, POC deve ser do bin de preço mais baixo
    assert math.isclose(result.poc, 105.0, rel_tol=1e-9)  # midpoint of [100,110]


def test_top_regions_tie_break_lower_price_first():
    """Top regions: empate de volume => menor preço primeiro."""
    candles = [
        make_candle(100, 105, 110, 100, 105, 10),  # Bin 0
        make_candle(160, 115, 120, 110, 115, 10),  # Bin 1
        make_candle(220, 125, 130, 120, 125, 5),   # Bin 2 (menor volume)
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=3
    )
    
    assert result.available
    assert len(result.top_regions) == 3
    # Bin 0 e Bin 1 empatam com 10, Bin 0 (preço menor) vem primeiro
    assert result.top_regions[0].volume == 10
    assert result.top_regions[0].low == 100.0
    assert result.top_regions[1].volume == 10
    assert result.top_regions[1].low == 110.0
    assert result.top_regions[2].volume == 5


# ============================================================
# Candles ponto (high==low), fronteira, range plano
# ============================================================

def test_point_candle_high_equals_low():
    """Candle ponto (high==low) aloca todo volume no bin que contém o preço."""
    candles = [
        make_candle(100, 100, 100, 100, 100, 10),  # ponto em 100
        make_candle(160, 110, 110, 110, 110, 20),  # ponto em 110
    ]
    # Bounds [100, 110], bins=2 => width=5
    # Bin 0: [100, 105), Bin 1: [105, 110] (inclui max)
    # Ponto 100 -> Bin 0, Ponto 110 -> Bin 1 (max incluído no último)
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=2
    )
    
    assert result.available
    assert math.isclose(result.bins[0].volume, 10.0, rel_tol=1e-9)
    assert math.isclose(result.bins[1].volume, 20.0, rel_tol=1e-9)
    assert math.isclose(_total_bin_volume(result.bins), 30.0, rel_tol=1e-9)


def test_point_candle_at_max_boundary():
    """Ponto exatamente no max global vai para último bin."""
    candles = [
        make_candle(100, 100, 100, 100, 100, 5),   # ponto em 100
        make_candle(160, 110, 110, 110, 110, 15),  # ponto em 110 (max)
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=2
    )
    
    assert result.available
    # 110 é max_global -> último bin (índice 1)
    assert math.isclose(result.bins[0].volume, 5.0)
    assert math.isclose(result.bins[1].volume, 15.0)


def test_point_candle_at_internal_boundary():
    """Ponto exatamente em fronteira interna vai para bin determinístico único."""
    # Bounds [100, 120], bins=2 => width=10, boundary em 110
    # Bin 0: [100, 110), Bin 1: [110, 120]
    # Ponto em 110 -> deve ir para Bin 1 (boundary interna: preço == bin.high vai para próximo)
    candles = [
        make_candle(0, 100, 100, 100, 100, 1),
        make_candle(60, 110, 110, 110, 110, 10),
        make_candle(120, 120, 120, 120, 120, 1),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=2
    )
    
    assert result.available
    assert math.isclose(result.bins[0].volume, 1.0)
    assert math.isclose(result.bins[1].volume, 11.0)


def test_all_flat_range_single_zero_width_bin():
    """Todos candles com mesmo high==low => um único bin zero-width com todo volume."""
    candles = [
        make_candle(100, 100, 100, 100, 100, 10),
        make_candle(160, 100, 100, 100, 100, 20),
        make_candle(220, 100, 100, 100, 100, 30),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert len(result.bins) == 1
    assert math.isclose(result.bins[0].low, 100.0)
    assert math.isclose(result.bins[0].high, 100.0)
    assert math.isclose(result.bins[0].volume, 60.0)
    assert math.isclose(result.poc, 100.0)
    assert result.total_volume == 60.0


# ============================================================
# Rejeições de validação de entrada
# ============================================================

def test_reject_shuffled_candles():
    """Candles fora de ordem cronológica => rejeitado."""
    candles = [
        make_candle(160, 107, 115, 105, 110, 20),  # epoch 160
        make_candle(100, 102, 110, 100, 105, 10),  # epoch 100 (depois)
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "non-chronological" in result.reason.lower() or "duplicate" in result.reason.lower()


def test_reject_duplicate_epoch():
    """Epoch duplicado => rejeitado."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),
        make_candle(100, 107, 115, 105, 110, 20),  # mesmo epoch
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "duplicate" in result.reason.lower()


def test_reject_mixed_symbols():
    """Símbolos mistos => rejeitado."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10, symbol="XYZ1"),
        make_candle(160, 107, 115, 105, 110, 20, symbol="XYZ2"),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "mixed symbols" in result.reason.lower()


def test_reject_mixed_granularity():
    """Granularidades mistas => rejeitado."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10, granularity_s=60),
        make_candle(160, 107, 115, 105, 110, 20, granularity_s=300),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=600, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "mixed granularity" in result.reason.lower()


# ============================================================
# Validação de OHLC e volume
# ============================================================

def test_reject_nan_volume():
    """Volume NaN => rejeitado."""
    candles = [
        make_candle(100, 102, 110, 100, 105, float('nan')),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "non-finite" in result.reason.lower() or "non-positive" in result.reason.lower()


def test_reject_inf_volume():
    """Volume infinito => rejeitado."""
    candles = [
        make_candle(100, 102, 110, 100, 105, float('inf')),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "non-finite" in result.reason.lower() or "non-positive" in result.reason.lower()


def test_reject_negative_volume():
    """Volume negativo => rejeitado."""
    candles = [
        make_candle(100, 102, 110, 100, 105, -5.0),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "non-positive" in result.reason.lower() or "non-finite" in result.reason.lower()


def test_reject_zero_volume():
    """Volume zero => rejeitado."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 0.0),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "non-positive" in result.reason.lower()


def test_reject_nan_ohlc():
    """OHLC com NaN => rejeitado."""
    candles = [
        make_candle(100, float('nan'), 110, 100, 105, 10),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "non-finite" in result.reason.lower()


def test_reject_invalid_ohlc_open_above_high():
    """Open > High => rejeitado."""
    candles = [
        make_candle(100, 115, 110, 100, 105, 10),  # open=115 > high=110
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "outside" in result.reason.lower()


def test_reject_invalid_ohlc_close_below_low():
    """Close < Low => rejeitado."""
    candles = [
        make_candle(100, 105, 110, 100, 95, 10),  # close=95 < low=100
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "outside" in result.reason.lower()


# ============================================================
# Sem dados fechados
# ============================================================

def test_no_closed_candles_returns_unavailable():
    """Nenhum candle fechado (epoch+granularity > current_epoch) => unavailable."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),  # fecha em 160
        make_candle(160, 107, 115, 105, 110, 20),  # fecha em 220
    ]
    # current_epoch = 150 -> nenhum fechado (100+60=160 > 150)
    
    result = compute_volume_profile(
        candles, current_epoch=150, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "no closed candles" in result.reason.lower()
    assert result.poc is None
    assert result.bins == ()
    assert result.top_regions == ()
    assert result.total_volume == 0.0


def test_empty_input_returns_unavailable():
    """Lista vazia => unavailable."""
    result = compute_volume_profile(
        [], current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert result.poc is None
    assert result.bins == ()
    assert result.total_volume == 0.0


# ============================================================
# Candle futuro excluído sem lookahead
# ============================================================

def test_future_candle_excluded_no_lookahead():
    """Candle com epoch > current_epoch é excluído (sem lookahead)."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),   # fechado em 160
        make_candle(200, 107, 115, 105, 110, 20),   # epoch 200 > current_epoch 150 (futuro)
        make_candle(300, 112, 120, 110, 115, 30),   # epoch 300 > current_epoch (futuro)
    ]
    # current_epoch=150 -> apenas candle 100 é epoch+60=160 > 150 -> NENHUM fechado
    # Ajustar: current_epoch=200 -> candle 100 fecha 160 <= 200 OK, candle 200 fecha 260 > 200 NÃO
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert result.candle_count == 1
    assert result.start_epoch == 100
    assert result.end_epoch == 160
    assert math.isclose(result.total_volume, 10.0)


def test_candle_exactly_at_current_epoch_not_closed():
    """Candle com epoch == current_epoch NÃO está fechado (precisa epoch+gran <= current)."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),   # fecha 160
        make_candle(200, 107, 115, 105, 110, 20),   # epoch 200, fecha 260
    ]
    # current_epoch=200 -> candle 200 NÃO fechado (200+60=260 > 200)
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert result.candle_count == 1
    assert result.start_epoch == 100


# ============================================================
# Synthetic market sempre unavailable
# ============================================================

def test_synthetic_market_always_unavailable():
    """Synthetic market => sempre unavailable, mesmo com volume positivo."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 100),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="synthetic", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "synthetic" in result.reason.lower()
    assert result.poc is None
    assert result.bins == ()
    assert result.total_volume == 0.0
    assert result.shadow_only is True
    assert result.calibrated is False


def test_unknown_market_kind_refused():
    """market_kind desconhecido => recusado."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="unknown_kind", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "unknown market_kind" in result.reason.lower()


# ============================================================
# Volume source: tick sempre proxy, trade é approximation
# ============================================================

def test_tick_volume_labeled_proxy():
    """Tick volume => profile_kind contém '_tick_proxy'."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="tick", bins=10
    )
    
    assert result.available
    assert result.volume_source == "tick"
    assert "tick_proxy" in result.profile_kind


def test_trade_volume_labeled_approximation():
    """Trade volume => profile_kind base 'ohlcv_uniform_range_proxy'."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert result.volume_source == "trade"
    assert result.profile_kind == "ohlcv_uniform_range_proxy"


def test_unknown_volume_source_refused():
    """volume_source desconhecido => recusado."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="unknown", bins=10
    )
    
    assert result.available is False
    assert "unknown volume_source" in result.reason.lower()


# ============================================================
# Limites de bins e entrada
# ============================================================

def test_bins_bounds_2_to_256():
    """bins deve ser 2..256."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    # bins=1 -> ValueError
    try:
        compute_volume_profile(candles, 200, market_kind="forex", volume_source="trade", bins=1)
        assert False, "esperava ValueError"
    except ValueError as e:
        assert "2..256" in str(e)
    
    # bins=257 -> ValueError
    try:
        compute_volume_profile(candles, 200, market_kind="forex", volume_source="trade", bins=257)
        assert False, "esperava ValueError"
    except ValueError as e:
        assert "2..256" in str(e)
    
    # bins=2 OK
    result = compute_volume_profile(candles, 200, market_kind="forex", volume_source="trade", bins=2)
    assert result.available
    assert len(result.bins) == 2
    
    # bins=256 OK
    result = compute_volume_profile(candles, 200, market_kind="forex", volume_source="trade", bins=256)
    assert result.available
    assert len(result.bins) == 256


def test_bins_rejects_bool():
    """bins booleano => ValueError (bool é subtipo de int em Python)."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    try:
        compute_volume_profile(candles, 200, market_kind="forex", volume_source="trade", bins=True)
        assert False, "esperava ValueError"
    except ValueError as e:
        assert "integer (not bool)" in str(e) or "bool" in str(e).lower()
    
    try:
        compute_volume_profile(candles, 200, market_kind="forex", volume_source="trade", bins=False)
        assert False, "esperava ValueError"
    except ValueError as e:
        assert "integer (not bool)" in str(e) or "bool" in str(e).lower()


def test_current_epoch_rejects_bool():
    """current_epoch booleano => ValueError."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    try:
        compute_volume_profile(candles, True, market_kind="forex", volume_source="trade", bins=10)
        assert False, "esperava ValueError"
    except ValueError as e:
        assert "integer (not bool)" in str(e) or "bool" in str(e).lower()


def test_max_candles_10000():
    """Mais de 10000 candles fechados => rejeitado."""
    candles = [
        make_candle(100 + i * 60, 100, 101, 99, 100, 1.0)
        for i in range(10001)
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=100 + 10001 * 60, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "too many" in result.reason.lower() or "max 10000" in result.reason.lower()


def test_max_candles_exact_10000_ok():
    """Exatamente 10000 candles OK."""
    candles = [
        make_candle(100 + i * 60, 100, 101, 99, 100, 1.0)
        for i in range(10000)
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=100 + 10000 * 60, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert result.candle_count == 10000


# ============================================================
# Sem mutação de entrada
# ============================================================

def test_no_input_mutation():
    """Função não deve mutar lista de entrada nem objetos."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),
        make_candle(160, 107, 115, 105, 110, 20),
    ]
    original_volumes = [c.volume for c in candles]
    original_order = [c.epoch for c in candles]
    
    compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=10
    )
    
    # Verificar que volumes não mudaram
    assert [c.volume for c in candles] == original_volumes
    assert [c.epoch for c in candles] == original_order


# ============================================================
# Campos do resultado unavailable
# ============================================================

def test_unavailable_result_has_correct_defaults():
    """Resultado unavailable tem poc=None, bins=(), top_regions=(), total_volume=0."""
    # Teste com market_kind inválido
    result = compute_volume_profile(
        [make_candle(100, 102, 110, 100, 105, 10)],
        current_epoch=200,
        market_kind="invalid",
        volume_source="trade",
        bins=10
    )
    
    assert result.available is False
    assert result.poc is None
    assert result.bins == ()
    assert result.top_regions == ()
    assert result.total_volume == 0.0
    assert result.shadow_only is True
    assert result.calibrated is False


def test_unavailable_result_preserves_market_kind_volume_source():
    """Resultado unavailable preserva market_kind e volume_source informados."""
    result = compute_volume_profile(
        [make_candle(100, 102, 110, 100, 105, 10)],
        current_epoch=200,
        market_kind="forex",
        volume_source="tick",
        bins=10
    )
    
    # Forçar unavailable com muitos candles
    candles = [make_candle(100 + i*60, 100, 101, 99, 100, 1.0) for i in range(10001)]
    result = compute_volume_profile(
        candles, current_epoch=100 + 10001*60, market_kind="forex", volume_source="tick", bins=10
    )
    
    assert result.available is False
    assert result.market_kind == "forex"
    assert result.volume_source == "tick"


# ============================================================
# Campos do resultado available
# ============================================================

def test_available_result_has_all_fields():
    """Resultado available tem todos campos preenchidos corretamente."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),
        make_candle(160, 107, 115, 105, 110, 20),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=5
    )
    
    assert result.available is True
    assert result.reason == "ok"
    assert result.symbol == "XYZ1"
    assert result.granularity_s == 60
    assert result.start_epoch == 100
    assert result.end_epoch == 220  # 160 + 60
    assert result.volume_source == "trade"
    assert result.market_kind == "forex"
    assert result.candle_count == 2
    assert result.total_volume > 0
    assert len(result.bins) == 5
    assert result.poc is not None
    assert len(result.top_regions) <= 3
    assert result.profile_kind == "ohlcv_uniform_range_proxy"
    assert result.shadow_only is True
    assert result.calibrated is False


def test_end_epoch_is_last_candle_close_time():
    """end_epoch = epoch + granularity do último candle (tempo de fechamento)."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10, granularity_s=300),   # fecha 160
        make_candle(200, 107, 115, 105, 110, 20, granularity_s=300),  # fecha 500
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=600, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.end_epoch == 500  # 200 + 300


def test_shadow_only_and_calibrated_always_false_false():
    """shadow_only=True e calibrated=False sempre (SHADOW only)."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    for mk in ["forex"]:
        for vs in ["trade", "tick"]:
            result = compute_volume_profile(
                candles, current_epoch=200, market_kind=mk, volume_source=vs, bins=10
            )
            assert result.shadow_only is True
            assert result.calibrated is False


# ============================================================
# Teste adicional: conservação de massa em range parcial
# ============================================================

def test_partial_overlap_conservation():
    """Candle que cruza múltiplos bins - conservação exata."""
    # Bounds [100, 120], bins=4 => width=5
    # Bin 0: [100,105), Bin 1: [105,110), Bin 2: [110,115), Bin 3: [115,120]
    # Candle: low=102, high=118, volume=100
    # Overlaps: Bin0: 3/16, Bin1: 5/16, Bin2: 5/16, Bin3: 3/16
    # Volumes: 19.75, 31.25, 31.25, 19.75 = 100
    candles = [
        make_candle(0, 100, 100, 100, 100, 1),
        make_candle(60, 110, 118, 102, 110, 100),
        make_candle(120, 120, 120, 120, 120, 1),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=4
    )
    
    assert result.available
    assert math.isclose(result.total_volume, 102.0, rel_tol=1e-9)
    assert math.isclose(_total_bin_volume(result.bins), 102.0, rel_tol=1e-9)
    
    # Verificar proporções aproximadas
    assert math.isclose(result.bins[0].volume, 19.75, rel_tol=1e-6)
    assert math.isclose(result.bins[1].volume, 31.25, rel_tol=1e-6)
    assert math.isclose(result.bins[2].volume, 31.25, rel_tol=1e-6)
    assert math.isclose(result.bins[3].volume, 19.75, rel_tol=1e-6)


# ============================================================
# Teste: non-positive granularity
# ============================================================

def test_reject_non_positive_granularity():
    """Granularidade não-positiva => rejeitado."""
    # Não consigo criar CandleWithVolume com granularity_s <= 0 via make_candle
    # porque o construtor não valida. Mas a validação interna deve pegar.
    candle = CandleWithVolume(
        symbol="XYZ1",
        granularity_s=0,
        epoch=100,
        open=100,
        high=110,
        low=100,
        close=105,
        volume=10,
    )
    
    result = compute_volume_profile(
        [candle], current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is False
    assert "non-positive granularity" in result.reason.lower()


# ============================================================
# Teste: bins não inteiro (ex: float)
# ============================================================

def test_bins_rejects_float():
    """bins float => ValueError."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    try:
        compute_volume_profile(candles, 200, market_kind="forex", volume_source="trade", bins=10.5)
        assert False, "esperava ValueError"
    except ValueError as e:
        assert "integer" in str(e).lower()




def test_missing_volume_and_invalid_numeric_types_fail_closed():
    from dataclasses import replace
    good=make_candle(100,102,110,100,105,10)
    for value in (None,'10',True,10**1000):
        result=compute_volume_profile([replace(good,volume=value)],200,market_kind='forex',volume_source='trade')
        assert not result.available and result.poc is None and not result.bins
    for value in (None,'100',True):
        assert not compute_volume_profile([replace(good,low=value)],200,market_kind='forex',volume_source='trade').available


def test_future_invalid_ohlcv_does_not_affect_profile():
    from dataclasses import replace
    good=make_candle(100,102,110,100,105,10)
    future=replace(good,epoch=1000,granularity_s=None,volume=None,low=float('nan'))
    expected=compute_volume_profile([good],200,market_kind='forex',volume_source='trade')
    assert compute_volume_profile([good,future],200,market_kind='forex',volume_source='trade')==expected


def test_tiny_nonzero_range_not_collapsed_by_isclose():
    candles=[make_candle(100,100.,100.+1e-9,100.,100.,10)]
    result=compute_volume_profile(candles,200,market_kind='forex',volume_source='trade',bins=2)
    assert result.available and len(result.bins)==2
    assert math.isclose(sum(x.volume for x in result.bins),10.)


def test_finite_inputs_whose_aggregate_overflows_fail_closed():
    candles=[make_candle(100,100,110,100,105,1e308),make_candle(160,100,110,100,105,1e308)]
    result=compute_volume_profile(candles,300,market_kind='forex',volume_source='trade')
    assert not result.available and result.poc is None and result.total_volume==0
