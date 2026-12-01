"""
Adversarial offline coverage for engine/signals/volume_profile.py.

Probes: conservation, no future influence, invalid numeric types (bool/None/string/hugeint),
boundary high, deterministic tie, symbol/granularity chronology, synthetic/tick provenance,
unresolved floating precision rejection, documented unavailable outcomes.

Uses stdlib random.Random with fixed seed for synthetic OHLCV fixtures.
No external packages, no runtime integration, no network, no model/agent spawn.
"""
import math
import random
from dataclasses import replace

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


def _total_bin_volume(bins: tuple[VolumeProfileBin, ...]) -> float:
    return math.fsum(b.volume for b in bins)


# ============================================================
# 1. CONSERVATION: volume conservation under various conditions
# ============================================================

def test_conservation_many_random_candles_fixed_seed():
    """Conservação exata com muitos candles sintéticos (seed fixo)."""
    rng = random.Random(42)
    candles = []
    total_vol = 0.0
    base_epoch = 1000
    for i in range(500):
        low = 100.0 + rng.uniform(-10, 10)
        high = low + rng.uniform(0.1, 5.0)
        open_ = rng.uniform(low, high)
        close = rng.uniform(low, high)
        vol = rng.uniform(1.0, 100.0)
        total_vol += vol
        candles.append(make_candle(base_epoch + i * 60, open_, high, low, close, vol))
    
    result = compute_volume_profile(
        candles, current_epoch=base_epoch + 500 * 60 + 100,
        market_kind="forex", volume_source="trade", bins=50
    )
    
    assert result.available
    assert math.isclose(result.total_volume, total_vol, rel_tol=1e-12, abs_tol=1e-12)
    assert math.isclose(_total_bin_volume(result.bins), total_vol, rel_tol=1e-12, abs_tol=1e-12)


def test_conservation_point_candles_only():
    """Conservação com apenas candles ponto (high==low)."""
    candles = [
        make_candle(100 + i * 60, 100.0, 100.0, 100.0, 100.0, float(i + 1))
        for i in range(20)
    ]
    total_vol = sum(c.volume for c in candles)
    
    result = compute_volume_profile(
        candles, current_epoch=100 + 20 * 60 + 100,
        market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert len(result.bins) == 1  # flat range -> single zero-width bin
    assert math.isclose(result.bins[0].volume, total_vol, rel_tol=1e-12)
    assert math.isclose(result.total_volume, total_vol, rel_tol=1e-12)


def test_conservation_single_candle_spanning_multiple_bins():
    """Um candle cobrindo muitos bins - conservação exata."""
    # low=100, high=200, bins=100 -> width=1.0
    candle = make_candle(100, 150, 200, 100, 150, 1000.0)
    
    result = compute_volume_profile(
        [candle], current_epoch=200, market_kind="forex", volume_source="trade", bins=100
    )
    
    assert result.available
    assert math.isclose(_total_bin_volume(result.bins), 1000.0, rel_tol=1e-12, abs_tol=1e-12)
    # Volume distribuído uniformemente: 1000/100 = 10 por bin
    for b in result.bins:
        assert math.isclose(b.volume, 10.0, rel_tol=1e-12)


# ============================================================
# 2. NO FUTURE INFLUENCE: future candles do not affect bounds/result
# ============================================================

def test_future_candle_no_lookahead_on_bounds():
    """Candle futuro NÃO afeta low/high global do perfil."""
    past = make_candle(100, 102, 110, 100, 105, 10)      # low=100, high=110
    future = make_candle(500, 200, 300, 200, 250, 1000)  # seria low=200, high=300
    
    result = compute_volume_profile(
        [past, future], current_epoch=200,  # future epoch=500 > 200
        market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert result.candle_count == 1
    # Bounds devem ser apenas do candle passado
    assert math.isclose(min(b.low for b in result.bins), 100.0)
    assert math.isclose(max(b.high for b in result.bins), 110.0)


def test_future_candle_invalid_ohlc_no_effect():
    """Candle futuro com OHLC inválido NÃO causa rejeição."""
    past = make_candle(100, 102, 110, 100, 105, 10)
    future = make_candle(500, float('nan'), float('inf'), -1, float('nan'), float('nan'))
    
    result = compute_volume_profile(
        [past, future], current_epoch=200,
        market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert result.candle_count == 1
    assert result.reason == "ok"


def test_future_candle_wrong_symbol_no_effect():
    """Candle futuro com símbolo diferente NÃO causa mixed symbols."""
    past = make_candle(100, 102, 110, 100, 105, 10, symbol="XYZ1")
    future = make_candle(500, 200, 210, 200, 205, 100, symbol="XYZ2")
    
    result = compute_volume_profile(
        [past, future], current_epoch=200,
        market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert result.candle_count == 1
    assert result.symbol == "XYZ1"


def test_future_candle_wrong_granularity_no_effect():
    """Candle futuro com granularidade diferente NÃO causa mixed granularity."""
    past = make_candle(100, 102, 110, 100, 105, 10, granularity_s=60)
    future = make_candle(500, 200, 210, 200, 205, 100, granularity_s=300)
    
    result = compute_volume_profile(
        [past, future], current_epoch=200,
        market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert result.candle_count == 1
    assert result.granularity_s == 60


def test_candle_at_current_epoch_boundary_not_closed():
    """Candle com epoch+granularity == current_epoch ESTÁ fechado (limite inclusivo)."""
    # epoch=100, granularity=60 -> fecha em 160
    candle = make_candle(100, 102, 110, 100, 105, 10)
    
    # current_epoch=160 -> epoch+granularity=160 <= 160 -> FECHADO
    result = compute_volume_profile(
        [candle], current_epoch=160, market_kind="forex", volume_source="trade", bins=10
    )
    assert result.available
    assert result.candle_count == 1
    
    # current_epoch=159 -> epoch+granularity=160 > 159 -> NÃO fechado
    result = compute_volume_profile(
        [candle], current_epoch=159, market_kind="forex", volume_source="trade", bins=10
    )
    assert not result.available
    assert "no closed candles" in result.reason.lower()


# ============================================================
# 3. INVALID NUMERIC TYPES: bool, None, string, huge int
# ============================================================

def test_volume_rejects_bool():
    """Volume booleano => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    for val in (True, False):
        result = compute_volume_profile(
            [replace(good, volume=val)], current_epoch=200,
            market_kind="forex", volume_source="trade", bins=10
        )
        assert not result.available
        assert result.poc is None
        assert result.bins == ()


def test_volume_rejects_none():
    """Volume None => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    result = compute_volume_profile(
        [replace(good, volume=None)], current_epoch=200,
        market_kind="forex", volume_source="trade", bins=10
    )
    assert not result.available


def test_volume_rejects_string():
    """Volume string => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    result = compute_volume_profile(
        [replace(good, volume="10")], current_epoch=200,
        market_kind="forex", volume_source="trade", bins=10
    )
    assert not result.available


def test_volume_rejects_huge_int():
    """Volume huge int (overflow risk) => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    result = compute_volume_profile(
        [replace(good, volume=10**1000)], current_epoch=200,
        market_kind="forex", volume_source="trade", bins=10
    )
    assert not result.available


def test_ohlc_rejects_bool():
    """OHLC booleano => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    for field in ('open', 'high', 'low', 'close'):
        for val in (True, False):
            result = compute_volume_profile(
                [replace(good, **{field: val})], current_epoch=200,
                market_kind="forex", volume_source="trade", bins=10
            )
            assert not result.available, f"{field}={val} should be rejected"


def test_ohlc_rejects_none():
    """OHLC None => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    for field in ('open', 'high', 'low', 'close'):
        result = compute_volume_profile(
            [replace(good, **{field: None})], current_epoch=200,
            market_kind="forex", volume_source="trade", bins=10
        )
        assert not result.available


def test_ohlc_rejects_string():
    """OHLC string => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    for field in ('open', 'high', 'low', 'close'):
        result = compute_volume_profile(
            [replace(good, **{field: "100"})], current_epoch=200,
            market_kind="forex", volume_source="trade", bins=10
        )
        assert not result.available


def test_epoch_rejects_non_int():
    """Epoch não-int (bool, float, str, None) => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    for val in (True, False, 100.5, "100", None):
        result = compute_volume_profile(
            [replace(good, epoch=val)], current_epoch=200,
            market_kind="forex", volume_source="trade", bins=10
        )
        assert not result.available


def test_granularity_rejects_non_int():
    """Granularidade não-int (bool, float, str, None, <=0) => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    for val in (True, False, 60.5, "60", None, 0, -1):
        result = compute_volume_profile(
            [replace(good, granularity_s=val)], current_epoch=200,
            market_kind="forex", volume_source="trade", bins=10
        )
        assert not result.available


def test_symbol_rejects_non_str():
    """Símbolo não-str => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    for val in (123, None, [], {}):
        result = compute_volume_profile(
            [replace(good, symbol=val)], current_epoch=200,
            market_kind="forex", volume_source="trade", bins=10
        )
        assert not result.available


# ============================================================
# 4. BOUNDARY HIGH: edge cases at price boundaries
# ============================================================

def test_point_candle_at_exact_max_boundary_goes_to_last_bin():
    """Ponto exatamente no max global -> último bin (inclusivo)."""
    # Bounds [100, 110], bins=2 -> edges [100, 105, 110]
    # Bin 0: [100, 105), Bin 1: [105, 110] (inclui 110)
    candles = [
        make_candle(100, 100, 100, 100, 100, 1),   # ponto em 100 -> Bin 0
        make_candle(160, 110, 110, 110, 110, 10),  # ponto em 110 (max) -> Bin 1
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=2
    )
    
    assert result.available
    assert math.isclose(result.bins[0].volume, 1.0)
    assert math.isclose(result.bins[1].volume, 10.0)


def test_point_candle_at_internal_boundary_bisect_right():
    """Ponto em fronteira interna -> bin superior (bisect_right - 1)."""
    # Bounds [100, 120], bins=2 -> edges [100, 110, 120]
    # Bin 0: [100, 110), Bin 1: [110, 120]
    # Ponto em 110 -> bisect_right([100,110,120], 110) = 2 -> index 1 -> Bin 1
    candles = [
        make_candle(0, 100, 100, 100, 100, 1),
        make_candle(60, 110, 110, 110, 110, 10),
        make_candle(120, 120, 120, 120, 120, 1),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=2
    )
    
    assert result.available
    assert math.isclose(result.bins[0].volume, 1.0)   # 100 -> Bin 0
    assert math.isclose(result.bins[1].volume, 11.0)  # 110 + 120 -> Bin 1


def test_candle_spanning_exact_bin_edges():
    """Candle cujos low/high coincidem com edges dos bins."""
    # Bounds [100, 120], bins=4 -> width=5
    # edges: [100, 105, 110, 115, 120]
    # Candle low=105, high=115 -> exatamente Bin 1 [105,110) + Bin 2 [110,115)
    candles = [
        make_candle(100, 100, 100, 100, 100, 1),   # 100
        make_candle(160, 110, 115, 105, 110, 100), # low=105, high=115
        make_candle(220, 120, 120, 120, 120, 1),   # 120
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=4
    )
    
    assert result.available
    # Bin 0 [100,105): 1.0
    # Bin 1 [105,110): 50.0 (half of 100)
    # Bin 2 [110,115): 50.0 (half of 100)
    # Bin 3 [115,120]: 1.0
    assert math.isclose(result.bins[0].volume, 1.0)
    assert math.isclose(result.bins[1].volume, 50.0, rel_tol=1e-12)
    assert math.isclose(result.bins[2].volume, 50.0, rel_tol=1e-12)
    assert math.isclose(result.bins[3].volume, 1.0)


# ============================================================
# 5. DETERMINISTIC TIE: POC and top_regions tie-breaking
# ============================================================

def test_poc_tie_break_lower_price_multiple_ties():
    """Múltiplos bins empatados no maior volume -> menor preço vence."""
    # 3 bins com volume 10 cada, 1 bin com 5
    candles = [
        make_candle(100 + i * 60, 100 + i * 10, 100 + i * 10 + 10, 100 + i * 10, 100 + i * 10 + 5, 10)
        for i in range(3)
    ]
    candles.append(make_candle(280, 130, 140, 130, 135, 5))
    
    result = compute_volume_profile(
        candles, current_epoch=400, market_kind="forex", volume_source="trade", bins=4
    )
    
    assert result.available
    # POC deve ser do primeiro bin (low=100, high=110) -> midpoint 105
    assert math.isclose(result.poc, 105.0, rel_tol=1e-9)


def test_top_regions_tie_break_lower_price_order():
    """Top regions: empate -> menor low primeiro, estável."""
    candles = [
        make_candle(100, 105, 110, 100, 105, 10),  # Bin 0 vol=10
        make_candle(160, 115, 120, 110, 115, 10),  # Bin 1 vol=10
        make_candle(220, 125, 130, 120, 125, 10),  # Bin 2 vol=10
        make_candle(280, 135, 140, 130, 135, 5),   # Bin 3 vol=5
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=400, market_kind="forex", volume_source="trade", bins=4
    )
    
    assert result.available
    assert len(result.top_regions) == 3  # top 3
    # Todos com volume 10, ordenados por low ascendente
    assert result.top_regions[0].low == 100.0
    assert result.top_regions[1].low == 110.0
    assert result.top_regions[2].low == 120.0


# ============================================================
# 6. SYMBOL/GRANULARITY CHRONOLOGY: mixed symbols, granularity, order
# ============================================================

def test_mixed_symbols_rejected():
    """Símbolos mistos => unavailable com reason adequado."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10, symbol="XYZ1"),
        make_candle(160, 107, 115, 105, 110, 20, symbol="XYZ2"),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "mixed symbols" in result.reason.lower()


def test_mixed_granularity_rejected():
    """Granularidades mistas => unavailable."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10, granularity_s=60),
        make_candle(160, 107, 115, 105, 110, 20, granularity_s=300),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=600, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "mixed granularity" in result.reason.lower()


def test_non_chronological_epochs_rejected():
    """Epochs não-cronológicos => unavailable."""
    candles = [
        make_candle(160, 107, 115, 105, 110, 20),  # epoch 160
        make_candle(100, 102, 110, 100, 105, 10),  # epoch 100 (depois)
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "non-chronological" in result.reason.lower() or "duplicate" in result.reason.lower()


def test_duplicate_epoch_rejected():
    """Epoch duplicado => unavailable."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),
        make_candle(100, 107, 115, 105, 110, 20),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "duplicate" in result.reason.lower()


def test_chronological_order_preserved_in_result():
    """start_epoch/end_epoch respeitam ordem cronológica dos candles fechados."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),   # fecha 160
        make_candle(200, 107, 115, 105, 110, 20),   # fecha 260
        make_candle(300, 112, 120, 110, 115, 30),   # fecha 360
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=400, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert result.start_epoch == 100
    assert result.end_epoch == 360  # 300 + 60


# ============================================================
# 7. SYNTHETIC AND TICK PROVENANCE: labeling
# ============================================================

def test_synthetic_market_unavailable_regardless_of_volume():
    """Synthetic market => unavailable mesmo com volume válido."""
    candles = [make_candle(100, 102, 110, 100, 105, 1000)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="synthetic", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "synthetic" in result.reason.lower()
    assert result.profile_kind.startswith("ohlcv_uniform_range_proxy")
    assert result.shadow_only is True
    assert result.calibrated is False


def test_tick_volume_source_labeled_proxy():
    """Tick volume => profile_kind contém '_tick_proxy'."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="tick", bins=10
    )
    
    assert result.available
    assert result.volume_source == "tick"
    assert "_tick_proxy" in result.profile_kind


def test_trade_volume_source_labeled_approximation():
    """Trade volume => profile_kind base sem tick_proxy."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert result.volume_source == "trade"
    assert result.profile_kind == "ohlcv_uniform_range_proxy"


def test_unavailable_preserves_market_kind_and_volume_source():
    """Resultado unavailable preserva market_kind e volume_source informados."""
    # Forçar unavailable com muitos candles
    candles = [make_candle(100 + i * 60, 100, 101, 99, 100, 1.0) for i in range(10001)]
    
    result = compute_volume_profile(
        candles, current_epoch=100 + 10001 * 60,
        market_kind="forex", volume_source="tick", bins=10
    )
    
    assert not result.available
    assert result.market_kind == "forex"
    assert result.volume_source == "tick"


# ============================================================
# 8. UNRESOLVED FLOATING PRECISION: rejection not wrong values
# ============================================================

def test_tiny_nonzero_range_not_collapsed():
    """Range minúsculo mas não-zero -> NÃO colapsa para bin único."""
    # high - low = 1e-9, bins=2 -> width = 5e-10 > 0
    candles = [make_candle(100, 100.0, 100.0 + 1e-9, 100.0, 100.0, 10.0)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=2
    )
    
    assert result.available
    assert len(result.bins) == 2
    # Volume deve ser conservado entre os 2 bins
    assert math.isclose(_total_bin_volume(result.bins), 10.0, rel_tol=1e-12)


def test_subnormal_float_edges_rejected():
    """Edges subnormais/precisão insuficiente -> rejeitado (unavailable)."""
    # Criar situação onde width underflow para 0.0
    # low=1.0, high=math.nextafter(1.0, math.inf), bins=256 -> width ~ 4e-311 -> 0.0 (subnormal/zero)
    candles = [make_candle(100, 1.0, math.nextafter(1.0, math.inf), 1.0, 1.0, 10.0)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=256
    )
    
    # Deve rejeitar por "price bins below float resolution" ou "numeric range unsupported"
    assert not result.available
    assert result.poc is None
    assert result.bins == ()


def test_overflow_in_total_volume_rejected():
    """Soma de volumes que overflow -> rejeitado."""
    # Dois candles com volume 1e308 -> soma inf
    candles = [
        make_candle(100, 100, 110, 100, 105, 1e308),
        make_candle(160, 100, 110, 100, 105, 1e308),
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert result.poc is None
    assert result.total_volume == 0.0


# ============================================================
# 9. DOCUMENTED UNAVAILABLE OUTCOMES
# ============================================================

def test_unknown_market_kind_unavailable():
    """market_kind desconhecido => unavailable."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="unknown", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "unknown market_kind" in result.reason.lower()


def test_unknown_volume_source_unavailable():
    """volume_source desconhecido => unavailable."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="unknown", bins=10
    )
    
    assert not result.available
    assert "unknown volume_source" in result.reason.lower()


def test_no_closed_candles_unavailable_structure():
    """Sem candles fechados => unavailable com estrutura correta."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),  # fecha 160
    ]
    # current_epoch=150 -> nenhum fechado
    
    result = compute_volume_profile(
        candles, current_epoch=150, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "no closed candles" in result.reason.lower()
    assert result.poc is None
    assert result.bins == ()
    assert result.top_regions == ()
    assert result.total_volume == 0.0
    assert result.shadow_only is True
    assert result.calibrated is False


def test_empty_input_unavailable_structure():
    """Lista vazia => unavailable com estrutura correta."""
    result = compute_volume_profile(
        [], current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert result.poc is None
    assert result.bins == ()
    assert result.top_regions == ()
    assert result.total_volume == 0.0


def test_too_many_candles_unavailable():
    """Mais de 10000 candles fechados => unavailable."""
    candles = [
        make_candle(100 + i * 60, 100, 101, 99, 100, 1.0)
        for i in range(10001)
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=100 + 10001 * 60,
        market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "too many" in result.reason.lower() or "max 10000" in result.reason.lower()
    assert result.poc is None
    assert result.bins == ()


def test_bins_out_of_bounds_raises_valueerror():
    """bins fora de 2..256 => ValueError (não unavailable)."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    for bins in (1, 257, 0, -1):
        try:
            compute_volume_profile(candles, 200, market_kind="forex", volume_source="trade", bins=bins)
            assert False, f"bins={bins} should raise ValueError"
        except ValueError as e:
            assert "2..256" in str(e) or "range" in str(e).lower()


def test_bins_bool_raises_valueerror():
    """bins bool => ValueError."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    for val in (True, False):
        try:
            compute_volume_profile(candles, 200, market_kind="forex", volume_source="trade", bins=val)
            assert False, f"bins={val} should raise ValueError"
        except ValueError as e:
            assert "integer (not bool)" in str(e) or "bool" in str(e).lower()


def test_current_epoch_bool_raises_valueerror():
    """current_epoch bool => ValueError."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    for val in (True, False):
        try:
            compute_volume_profile(candles, val, market_kind="forex", volume_source="trade", bins=10)
            assert False, f"current_epoch={val} should raise ValueError"
        except ValueError as e:
            assert "integer (not bool)" in str(e) or "bool" in str(e).lower()


def test_current_epoch_negative_raises_valueerror():
    """current_epoch negativo => ValueError."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    try:
        compute_volume_profile(candles, -1, market_kind="forex", volume_source="trade", bins=10)
        assert False, "should raise ValueError"
    except ValueError as e:
        assert "non-negative" in str(e).lower()


# ============================================================
# 10. SYNTHETIC FIXTURES WITH FIXED SEED: bounded random OHLCV
# ============================================================

def test_synthetic_fixture_deterministic_with_seed():
    """Fixtures sintéticos com seed fixo são determinísticos."""
    def generate(seed: int):
        rng = random.Random(seed)
        return [
            make_candle(
                1000 + i * 60,
                rng.uniform(95, 105),
                rng.uniform(100, 110),
                rng.uniform(90, 100),
                rng.uniform(95, 105),
                rng.uniform(1.0, 100.0),
            )
            for i in range(100)
        ]
    
    candles1 = generate(12345)
    candles2 = generate(12345)
    
    # Mesma seed -> mesmos valores
    for c1, c2 in zip(candles1, candles2):
        assert c1.open == c2.open
        assert c1.high == c2.high
        assert c1.low == c2.low
        assert c1.close == c2.close
        assert c1.volume == c2.volume
    
    # Resultados idênticos
    r1 = compute_volume_profile(candles1, 1000 + 100 * 60 + 100, market_kind="forex", volume_source="trade", bins=20)
    r2 = compute_volume_profile(candles2, 1000 + 100 * 60 + 100, market_kind="forex", volume_source="trade", bins=20)
    
    assert r1.available == r2.available
    assert r1.poc == r2.poc
    assert r1.total_volume == r2.total_volume
    assert len(r1.bins) == len(r2.bins)
    for b1, b2 in zip(r1.bins, r2.bins):
        assert b1.low == b2.low
        assert b1.high == b2.high
        assert b1.volume == b2.volume


def test_synthetic_fixture_bounded_valid_ohlcv():
    """Fixtures sintéticos respeitam low <= open/close <= high e volume > 0."""
    rng = random.Random(999)
    candles = []
    for i in range(200):
        low = rng.uniform(50.0, 150.0)
        high = low + rng.uniform(0.01, 50.0)  # high > low garantido
        open_ = rng.uniform(low, high)
        close = rng.uniform(low, high)
        volume = rng.uniform(0.01, 1000.0)
        candles.append(make_candle(1000 + i * 60, open_, high, low, close, volume))
    
    result = compute_volume_profile(
        candles, current_epoch=1000 + 200 * 60 + 100,
        market_kind="forex", volume_source="trade", bins=30
    )
    
    assert result.available
    assert result.candle_count == 200
    assert result.total_volume > 0
    assert math.isclose(_total_bin_volume(result.bins), result.total_volume, rel_tol=1e-12)


# ============================================================
# 11. NO MUTATION: input not modified
# ============================================================

def test_no_input_mutation_adversarial():
    """Função não muta candles nem lista (teste adversarial)."""
    candles = [
        make_candle(100, 102, 110, 100, 105, 10),
        make_candle(160, 107, 115, 105, 110, 20),
    ]
    original = [(c.epoch, c.open, c.high, c.low, c.close, c.volume, c.symbol, c.granularity_s) for c in candles]
    original_list_id = id(candles)
    
    compute_volume_profile(candles, 300, market_kind="forex", volume_source="trade", bins=10)
    
    assert id(candles) == original_list_id
    for i, c in enumerate(candles):
        assert (c.epoch, c.open, c.high, c.low, c.close, c.volume, c.symbol, c.granularity_s) == original[i]


# ============================================================
# 12. EDGE: single candle, max bins, min bins
# ============================================================

def test_single_candle_max_bins():
    """1 candle, 256 bins -> disponível, conservação."""
    candle = make_candle(100, 105, 110, 100, 105, 100.0)
    
    result = compute_volume_profile(
        [candle], current_epoch=200, market_kind="forex", volume_source="trade", bins=256
    )
    
    assert result.available
    assert len(result.bins) == 256
    assert math.isclose(_total_bin_volume(result.bins), 100.0, rel_tol=1e-12)


def test_single_candle_min_bins():
    """1 candle, 2 bins -> disponível."""
    candle = make_candle(100, 105, 110, 100, 105, 100.0)
    
    result = compute_volume_profile(
        [candle], current_epoch=200, market_kind="forex", volume_source="trade", bins=2
    )
    
    assert result.available
    assert len(result.bins) == 2
    assert math.isclose(_total_bin_volume(result.bins), 100.0, rel_tol=1e-12)


# ============================================================
# 13. RESULT FIELDS COMPLETENESS
# ============================================================

def test_available_result_all_fields_populated():
    """Resultado available tem todos campos preenchidos."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    result = compute_volume_profile(
        candles, current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available is True
    assert result.reason == "ok"
    assert isinstance(result.symbol, str) and result.symbol
    assert isinstance(result.granularity_s, int) and result.granularity_s > 0
    assert isinstance(result.start_epoch, int) and result.start_epoch >= 0
    assert isinstance(result.end_epoch, int) and result.end_epoch >= result.start_epoch
    assert result.volume_source in ("trade", "tick")
    assert result.market_kind in ("forex",)
    assert result.candle_count > 0
    assert result.total_volume > 0
    assert len(result.bins) == 10
    assert result.poc is not None
    assert isinstance(result.top_regions, tuple)
    assert 1 <= len(result.top_regions) <= 3
    assert result.profile_kind == "ohlcv_uniform_range_proxy"
    assert result.shadow_only is True
    assert result.calibrated is False


# ============================================================
# 14. PROFILE_KIND CONSISTENCY
# ============================================================

def test_profile_kind_consistent_with_inputs():
    """profile_kind reflete market_kind e volume_source corretamente."""
    candles = [make_candle(100, 102, 110, 100, 105, 10)]
    
    for mk in ("forex",):
        for vs in ("trade", "tick"):
            result = compute_volume_profile(
                candles, current_epoch=200, market_kind=mk, volume_source=vs, bins=10
            )
            assert result.available
            if vs == "tick":
                assert result.profile_kind == "ohlcv_uniform_range_proxy_tick_proxy"
            else:
                assert result.profile_kind == "ohlcv_uniform_range_proxy"


# ============================================================
# 15. EDGE: candle with high==low but not all same price
# ============================================================

def test_mixed_point_and_range_candles():
    """Mistura de candles ponto e range -> conservação e alocação correta."""
    candles = [
        make_candle(100, 100, 100, 100, 100, 10),   # ponto em 100
        make_candle(160, 110, 120, 110, 115, 20),   # range 110-120
        make_candle(220, 120, 120, 120, 120, 30),   # ponto em 120
    ]
    # Bounds [100, 120], bins=4 -> width=5
    # edges: 100, 105, 110, 115, 120
    # Bin 0 [100,105): ponto 100 -> 10
    # Bin 1 [105,110): 0
    # Bin 2 [110,115): range 110-120 overlap 5/10=0.5 -> 10 + ponto 120? não, 120 é max -> Bin 3
    # Bin 3 [115,120]: range 110-120 overlap 5/10=0.5 -> 10 + ponto 120 (max) -> 40
    
    result = compute_volume_profile(
        candles, current_epoch=300, market_kind="forex", volume_source="trade", bins=4
    )
    
    assert result.available
    assert math.isclose(_total_bin_volume(result.bins), 60.0, rel_tol=1e-12)
    assert math.isclose(result.bins[0].volume, 10.0)
    assert math.isclose(result.bins[1].volume, 0.0)
    assert math.isclose(result.bins[2].volume, 10.0)
    assert math.isclose(result.bins[3].volume, 40.0)


# ============================================================
# 16. REJECTION: invalid OHLC relationships
# ============================================================

def test_reject_open_above_high():
    """Open > High => unavailable."""
    candle = make_candle(100, 115, 110, 100, 105, 10)  # open=115 > high=110
    
    result = compute_volume_profile(
        [candle], current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "outside" in result.reason.lower()


def test_reject_close_below_low():
    """Close < Low => unavailable."""
    candle = make_candle(100, 105, 110, 100, 95, 10)  # close=95 < low=100
    
    result = compute_volume_profile(
        [candle], current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "outside" in result.reason.lower()


def test_reject_open_below_low():
    """Open < Low => unavailable."""
    candle = make_candle(100, 95, 110, 100, 105, 10)  # open=95 < low=100
    
    result = compute_volume_profile(
        [candle], current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "outside" in result.reason.lower()


def test_reject_close_above_high():
    """Close > High => unavailable."""
    candle = make_candle(100, 105, 110, 100, 115, 10)  # close=115 > high=110
    
    result = compute_volume_profile(
        [candle], current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "outside" in result.reason.lower()


# ============================================================
# 17. REJECTION: non-finite OHLC
# ============================================================

def test_reject_nan_in_ohlc():
    """NaN em qualquer OHLC => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    for field in ('open', 'high', 'low', 'close'):
        result = compute_volume_profile(
            [replace(good, **{field: float('nan')})], current_epoch=200,
            market_kind="forex", volume_source="trade", bins=10
        )
        assert not result.available


def test_reject_inf_in_ohlc():
    """Inf em qualquer OHLC => unavailable."""
    good = make_candle(100, 102, 110, 100, 105, 10)
    for field in ('open', 'high', 'low', 'close'):
        for val in (float('inf'), float('-inf')):
            result = compute_volume_profile(
                [replace(good, **{field: val})], current_epoch=200,
                market_kind="forex", volume_source="trade", bins=10
            )
            assert not result.available


# ============================================================
# 18. REJECTION: non-positive volume
# ============================================================

def test_reject_zero_volume():
    """Volume zero => unavailable."""
    candle = make_candle(100, 102, 110, 100, 105, 0.0)
    
    result = compute_volume_profile(
        [candle], current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "non-positive" in result.reason.lower() or "non-finite" in result.reason.lower()


def test_reject_negative_volume():
    """Volume negativo => unavailable."""
    candle = make_candle(100, 102, 110, 100, 105, -1.0)
    
    result = compute_volume_profile(
        [candle], current_epoch=200, market_kind="forex", volume_source="trade", bins=10
    )
    
    assert not result.available
    assert "non-positive" in result.reason.lower() or "non-finite" in result.reason.lower()


# ============================================================
# 19. EDGE: volume conservation check with math.fsum precision
# ============================================================

def test_volume_conservation_math_fsum_precision():
    """Conservação verificada com math.fsum (precisão alta)."""
    # Muitos volumes pequenos que somam precisam de fsum
    candles = [
        make_candle(100 + i * 60, 100, 101, 99, 100, 1e-10)
        for i in range(10000)
    ]
    # total = 1e-10 * 10000 = 1e-6
    
    result = compute_volume_profile(
        candles, current_epoch=100 + 10000 * 60,
        market_kind="forex", volume_source="trade", bins=10
    )
    
    assert result.available
    assert math.isclose(result.total_volume, 1e-6, rel_tol=1e-9)
    assert math.isclose(_total_bin_volume(result.bins), 1e-6, rel_tol=1e-9)


# ============================================================
# 20. EDGE: top_regions limited to 3
# ============================================================

def test_top_regions_max_three():
    """top_regions limitado a 3 entradas."""
    # 5 bins com volumes decrescentes
    candles = [
        make_candle(100 + i * 60, 100 + i * 10, 100 + i * 10 + 10, 100 + i * 10, 100 + i * 10 + 5, float(5 - i))
        for i in range(5)
    ]
    
    result = compute_volume_profile(
        candles, current_epoch=400, market_kind="forex", volume_source="trade", bins=5
    )
    
    assert result.available
    assert len(result.top_regions) == 3  # máx 3
    # Ordenado por volume desc, depois low asc
    assert result.top_regions[0].volume == 5.0
    assert result.top_regions[1].volume == 4.0
    assert result.top_regions[2].volume == 3.0


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-q"])
