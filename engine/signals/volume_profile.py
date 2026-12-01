"""Perfil de volume OHLCV aproximado, somente sombra e sem ordens.

Distribuir volume uniformemente pelo intervalo low/high e uma aproximacao,
nao volume negociado em cada preco. Tick volume e um proxy adicional.
Sinteticos sem volume de mercado sao sempre indisponiveis.
"""
from __future__ import annotations
import math
from dataclasses import dataclass
from engine.signals.vwap import CandleWithVolume

@dataclass(frozen=True)
class VolumeProfileBin:
    low: float
    high: float
    volume: float

@dataclass(frozen=True)
class VolumeProfileResult:
    available: bool
    reason: str
    symbol: str | None
    granularity_s: int | None
    start_epoch: int | None
    end_epoch: int | None
    volume_source: str | None
    market_kind: str | None
    candle_count: int
    total_volume: float
    bins: tuple[VolumeProfileBin, ...]
    poc: float | None
    top_regions: tuple[VolumeProfileBin, ...]
    profile_kind: str
    shadow_only: bool = True
    calibrated: bool = False


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, ValueError):
        return False


def compute_volume_profile(candles: list[CandleWithVolume], current_epoch: int, *,
                           market_kind: str, volume_source: str,
                           bins: int = 24) -> VolumeProfileResult:
    """Usa somente candles fechados, em ordem, sem preencher volume ausente.

    Sem integracao ao motor/execucao. Contexto temporal e validado antes do
    conteudo: candles futuros/em formacao nao alteram os limites ou resultado.
    POC empata pelo menor preco. Ate 10000 candles fechados e 256 faixas.
    """
    if type(current_epoch) is not int or current_epoch < 0:
        raise ValueError('current_epoch must be a non-negative integer (not bool)')
    if type(bins) is not int:
        raise ValueError('bins must be an integer (not bool)')
    if not 2 <= bins <= 256:
        raise ValueError('bins must be in range 2..256')
    kind = 'ohlcv_uniform_range_proxy' + ('_tick_proxy' if volume_source == 'tick' else '')

    def unavailable(reason):
        return VolumeProfileResult(False, reason, None, None, None, None,
                                   volume_source, market_kind, 0, 0., (), None, (), kind)

    if market_kind not in ('forex', 'synthetic'):
        return unavailable('unknown market_kind')
    if market_kind == 'synthetic':
        return unavailable('synthetic market: volume profile unavailable')
    if volume_source not in ('trade', 'tick'):
        return unavailable('unknown volume_source')
    selected = []
    for candle in candles:
        epoch = getattr(candle, 'epoch', None)
        if type(epoch) is not int or epoch < 0:
            return unavailable('invalid epoch')
        if epoch > current_epoch:
            continue  # Nao validar OHLC, volume ou granularidade de um candle futuro.
        granularity = getattr(candle, 'granularity_s', None)
        if type(granularity) is not int or granularity <= 0:
            return unavailable('non-positive granularity or invalid integer')
        if epoch + granularity > current_epoch:
            continue
        selected.append(candle)
        if len(selected) > 10000:
            return unavailable('too many candles (max 10000)')
    if not selected:
        return unavailable('no closed candles')
    first = selected[0]
    if not isinstance(first.symbol, str) or not first.symbol:
        return unavailable('invalid symbol')
    previous = -1
    for candle in selected:
        if candle.symbol != first.symbol:
            return unavailable('mixed symbols')
        if candle.granularity_s != first.granularity_s:
            return unavailable('mixed granularity')
        if candle.epoch <= previous:
            return unavailable('non-chronological or duplicate epoch')
        previous = candle.epoch
        if not all(_finite(getattr(candle, k, None)) for k in ('open', 'high', 'low', 'close')):
            return unavailable('non-finite or invalid OHLC')
        if not (candle.low <= candle.open <= candle.high and candle.low <= candle.close <= candle.high):
            return unavailable('OHLC outside low-high range')
        volume = getattr(candle, 'volume', None)
        if not _finite(volume) or volume <= 0:
            return unavailable('non-positive or non-finite volume')
    low, high = min(c.low for c in selected), max(c.high for c in selected)
    try:
        total = math.fsum(c.volume for c in selected)
        if not math.isfinite(total):
            return unavailable('non-finite total volume')
        if low == high:
            profile = (VolumeProfileBin(low, high, total),)
        else:
            span = high - low
            width = span / bins
            if not _finite(span) or not _finite(width) or width <= 0:
                return unavailable('numeric range unsupported')
            edges = [low + span * (i / bins) for i in range(bins)] + [high]
            if any(b <= a for a, b in zip(edges, edges[1:])):
                return unavailable('price bins below float resolution')
            allocations = [[] for _ in range(bins)]
            for candle in selected:
                if candle.high == candle.low:
                    # bisect_right: ponto numa fronteira interna pertence a faixa superior.
                    from bisect import bisect_right
                    index = min(bins - 1, bisect_right(edges, candle.low) - 1)
                    allocations[index].append(candle.volume)
                else:
                    candle_span = candle.high - candle.low
                    if not _finite(candle_span):
                        return unavailable('numeric candle range unsupported')
                    for i, (start, end) in enumerate(zip(edges, edges[1:])):
                        overlap = min(end, candle.high) - max(start, candle.low)
                        if overlap > 0:
                            allocations[i].append(candle.volume * (overlap / candle_span))
            profile = tuple(VolumeProfileBin(edges[i], edges[i + 1], math.fsum(values))
                            for i, values in enumerate(allocations))
        if not all(_finite(b.volume) for b in profile):
            return unavailable('non-finite profile volume')
        if not math.isclose(math.fsum(b.volume for b in profile), total, rel_tol=1e-12, abs_tol=1e-12):
            return unavailable('volume conservation failed')
    except (OverflowError, ValueError):
        return unavailable('numeric range unsupported')
    top = tuple(sorted(profile, key=lambda b: (-b.volume, b.low))[:3])
    best = top[0]
    poc = best.low + (best.high - best.low) / 2
    return VolumeProfileResult(True, 'ok', first.symbol, first.granularity_s,
                               first.epoch, selected[-1].epoch + first.granularity_s,
                               volume_source, market_kind, len(selected), total,
                               profile, poc, top, kind)
