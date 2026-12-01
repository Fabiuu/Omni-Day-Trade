"""VWAP intradiário com bandas de desvio padrão ponderado por volume.

Reinicia a cada dia UTC. Usa apenas candles até o instante atual (sem lookahead).
Candles sem volume => indisponível (None), nunca inventa dados.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from engine.models import Candle


@dataclass(frozen=True)
class CandleWithVolume:
    """Candle que inclui volume para cálculo de VWAP."""
    symbol: str
    granularity_s: int
    epoch: int
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class VWAPResult:
    """Resultado do cálculo de VWAP intradiário."""
    vwap: Optional[float]
    upper_band: Optional[float]
    lower_band: Optional[float]
    std_dev: Optional[float]
    cumulative_volume: float
    candle_count: int


def _floor_to_utc_day(epoch: int) -> int:
    """Retorna o epoch do início do dia UTC (meia-noite)."""
    return epoch - (epoch % 86400)


def _candle_has_volume(candle: CandleWithVolume) -> bool:
    """Verifica se o candle tem volume válido (> 0)."""
    return candle.volume is not None and candle.volume > 0 and math.isfinite(candle.volume)


def compute_vwap_intraday(
    candles: list[CandleWithVolume],
    current_epoch: int,
    num_std: float = 2.0,
) -> VWAPResult:
    """
    Calcula VWAP intradiário reiniciando a cada dia UTC.
    
    Args:
        candles: Lista de candles com volume, ordenados por epoch crescente.
        current_epoch: Timestamp atual (segundos UTC) - apenas candles com epoch <= current_epoch são usados.
        num_std: Número de desvios padrão para as bandas (padrão 2.0).
    
    Returns:
        VWAPResult com vwap, bandas superior/inferior, desvio padrão, volume cumulativo e contagem.
        Se não houver candles com volume no dia atual, retorna None nos campos de valor.
    """
    if not candles:
        return VWAPResult(
            vwap=None,
            upper_band=None,
            lower_band=None,
            std_dev=None,
            cumulative_volume=0.0,
            candle_count=0,
        )

    day_start = _floor_to_utc_day(current_epoch)
    day_end = day_start + 86400

    # Filtrar candles do dia atual até current_epoch (sem lookahead)
    today_candles = [
        c for c in candles
        if day_start <= c.epoch < day_end and c.epoch <= current_epoch
    ]

    # Filtrar apenas candles com volume válido
    volume_candles = [c for c in today_candles if _candle_has_volume(c)]

    if not volume_candles:
        return VWAPResult(
            vwap=None,
            upper_band=None,
            lower_band=None,
            std_dev=None,
            cumulative_volume=0.0,
            candle_count=len(today_candles),
        )

    # Calcular VWAP: soma(preço_típico * volume) / soma(volume)
    # Preço típico = (high + low + close) / 3
    cumulative_pv = 0.0  # preço * volume acumulado
    cumulative_volume = 0.0
    typical_prices = []
    volumes = []

    for candle in volume_candles:
        typical_price = (candle.high + candle.low + candle.close) / 3.0
        cumulative_pv += typical_price * candle.volume
        cumulative_volume += candle.volume
        typical_prices.append(typical_price)
        volumes.append(candle.volume)

    vwap = cumulative_pv / cumulative_volume if cumulative_volume > 0 else None

    # Calcular desvio padrão ponderado por volume
    if vwap is not None and len(volume_candles) > 1:
        # Variância ponderada: soma(volume * (preço_típico - vwap)^2) / soma(volume)
        weighted_variance = sum(
            vol * (tp - vwap) ** 2
            for tp, vol in zip(typical_prices, volumes)
        ) / cumulative_volume
        std_dev = math.sqrt(weighted_variance) if weighted_variance > 0 else 0.0
    else:
        std_dev = 0.0

    upper_band = vwap + num_std * std_dev if vwap is not None else None
    lower_band = vwap - num_std * std_dev if vwap is not None else None

    return VWAPResult(
        vwap=vwap,
        upper_band=upper_band,
        lower_band=lower_band,
        std_dev=std_dev,
        cumulative_volume=cumulative_volume,
        candle_count=len(volume_candles),
    )


def compute_vwap_from_candles(
    candles: list[Candle],
    volumes: list[float],
    current_epoch: int,
    num_std: float = 2.0,
) -> VWAPResult:
    """
    Wrapper que aceita candles padrão e lista separada de volumes.
    
    Args:
        candles: Lista de candles padrão (sem volume).
        volumes: Lista de volumes correspondentes aos candles (mesma ordem/tamanho).
        current_epoch: Timestamp atual (segundos UTC).
        num_std: Número de desvios padrão para as bandas.
    
    Returns:
        VWAPResult.
    
    Raises:
        ValueError: Se tamanhos não coincidirem.
    """
    if len(candles) != len(volumes):
        raise ValueError("candles e volumes devem ter o mesmo tamanho")

    candles_with_volume = [
        CandleWithVolume(
            symbol=c.symbol,
            granularity_s=c.granularity_s,
            epoch=c.epoch,
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            volume=volumes[i],
        )
        for i, c in enumerate(candles)
    ]

    return compute_vwap_intraday(candles_with_volume, current_epoch, num_std)
