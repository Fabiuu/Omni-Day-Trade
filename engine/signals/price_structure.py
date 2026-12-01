"""Estrutura de preço para opções binárias (Deriv) - código offline e testável.

Detecta:
1. Pivôs swing high/low (janela configurável, confirmação sem lookahead)
2. FVG (Fair Value Gap) de 3 candles - bullish/bearish com tamanho e preenchimento
3. BOS (Break of Structure) e MSB/CHoCH (Change of Character) sobre pivôs confirmados

Regras anti-vazamento: cada evento usa apenas candles até seu epoch de confirmação.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
from typing import Literal


@dataclass(frozen=True)
class SwingPivot:
    """Pivô de swing confirmado."""
    epoch: int              # epoch do candle do pivô (centro da janela)
    level: float            # preço do pivô (high para high, low para low)
    type: Literal["high", "low"]
    confirmed_at_epoch: int # epoch do candle que confirmou (último da janela right)
    window: int             # janela usada


@dataclass(frozen=True)
class FVG:
    """Fair Value Gap de 3 candles."""
    epoch: int              # epoch do candle 3 (que completa o padrão)
    type: Literal["bullish", "bearish"]
    top: float              # limite superior do gap
    bottom: float           # limite inferior do gap
    size: float             # top - bottom
    filled: bool            # se foi preenchido por candle posterior
    filled_at_epoch: int | None  # epoch do candle que preencheu


@dataclass(frozen=True)
class StructureBreak:
    """Rompimento de estrutura: BOS ou MSB/CHoCH."""
    epoch: int                      # epoch do candle que rompeu
    type: Literal["bos", "msb"]     # break of structure ou market structure break
    level: float                    # nível do pivô rompido
    direction: Literal["up", "down"]  # direção do rompimento
    pivot_epoch: int                # epoch do pivô que foi rompido


def detect_swing_pivots(candles: list, window: int = 2) -> list[SwingPivot]:
    """Detecta pivôs swing high/low confirmados sem lookahead.

    Um pivô high em índice i requer:
    - high[i] > high[i-j] para j=1..window (lado esquerdo)
    - high[i] > high[i+j] para j=1..window (lado direito)
    - Confirmação ocorre no candle i+window (último da janela direita)

    Args:
        candles: Lista de Candle ordenados por epoch crescente
        window: Número de candles à esquerda e direita para comparação

    Returns:
        Lista de SwingPivot confirmados (ordenados por epoch)
    """
    if len(candles) < 2 * window + 1:
        return []

    # Ordena por epoch por segurança
    ordered = sorted(candles, key=lambda c: c.epoch)
    pivots: list[SwingPivot] = []

    # Índice do centro do pivô pode ir de window até len - window - 1
    # Mas a confirmação só acontece no índice i + window
    for i in range(window, len(ordered) - window):
        center = ordered[i]

        # Verifica lado esquerdo
        left_higher = all(center.high > ordered[i - j].high for j in range(1, window + 1))
        left_lower = all(center.low < ordered[i - j].low for j in range(1, window + 1))

        # Verifica lado direito (apenas candles já existentes - sem lookahead)
        right_higher = all(center.high > ordered[i + j].high for j in range(1, window + 1))
        right_lower = all(center.low < ordered[i + j].low for j in range(1, window + 1))

        confirmed_at = ordered[i + window].epoch

        if left_higher and right_higher:
            pivots.append(SwingPivot(
                epoch=center.epoch,
                level=center.high,
                type="high",
                confirmed_at_epoch=confirmed_at,
                window=window,
            ))
        if left_lower and right_lower:
            pivots.append(SwingPivot(
                epoch=center.epoch,
                level=center.low,
                type="low",
                confirmed_at_epoch=confirmed_at,
                window=window,
            ))

    return pivots


def detect_fvgs(candles: list) -> list[FVG]:
    """Detecta Fair Value Gaps (FVG) de 3 candles.

    Bullish FVG: low[2] > high[0]  (gap entre candle 0 e 2, candle 1 é o impulso)
    Bearish FVG: high[2] < low[0]  (gap entre candle 0 e 2, candle 1 é o impulso)

    O FVG é "emitido" no epoch do candle 2 (índice 2 do padrão).
    Preenchimento: verifica candles posteriores ao candle 2.

    Args:
        candles: Lista de Candle ordenados por epoch crescente

    Returns:
        Lista de FVG (ordenados por epoch)
    """
    if len(candles) < 3:
        return []

    ordered = sorted(candles, key=lambda c: c.epoch)
    fvgs: list[FVG] = []

    for i in range(2, len(ordered)):
        c0 = ordered[i - 2]
        c1 = ordered[i - 1]
        c2 = ordered[i]

        # Bullish FVG: low do candle 2 > high do candle 0
        if c2.low > c0.high:
            top = c2.low
            bottom = c0.high
            size = top - bottom

            # Verifica se foi preenchido por candles posteriores (i+1 em diante)
            filled = False
            filled_at = None
            for j in range(i + 1, len(ordered)):
                if ordered[j].low <= bottom:
                    filled = True
                    filled_at = ordered[j].epoch
                    break

            fvgs.append(FVG(
                epoch=c2.epoch,
                type="bullish",
                top=top,
                bottom=bottom,
                size=size,
                filled=filled,
                filled_at_epoch=filled_at,
            ))

        # Bearish FVG: high do candle 2 < low do candle 0
        elif c2.high < c0.low:
            top = c0.low
            bottom = c2.high
            size = top - bottom

            filled = False
            filled_at = None
            for j in range(i + 1, len(ordered)):
                if ordered[j].high >= top:
                    filled = True
                    filled_at = ordered[j].epoch
                    break

            fvgs.append(FVG(
                epoch=c2.epoch,
                type="bearish",
                top=top,
                bottom=bottom,
                size=size,
                filled=filled,
                filled_at_epoch=filled_at,
            ))

    return fvgs


def detect_structure_breaks(candles: list, pivots: list[SwingPivot]) -> list[StructureBreak]:
    """Detecta BOS e MSB (CHoCH) de forma causal.

    Regras (fechamento do candle rompe o ultimo pivo confirmado):
    - Rompe swing high: direction "up". Rompe swing low: direction "down".
    - Tendencia ainda indefinida ou igual a direcao do rompimento: BOS (continuacao
      ou primeira definicao de estrutura).
    - Tendencia oposta a direcao do rompimento: MSB (mudanca de estrutura), e a
      tendencia passa a ser a nova direcao.
    - Cada pivo so pode ser rompido uma vez.
    - Em cada candle so existem pivos com confirmed_at_epoch < epoch do candle
      (confirmados por candles anteriores), logo candles futuros nunca alteram
      eventos ja emitidos.
    """
    if not pivots or len(candles) < 2:
        return []

    ordered = sorted(candles, key=lambda c: c.epoch)
    highs = sorted((p for p in pivots if p.type == "high"), key=lambda p: p.confirmed_at_epoch)
    lows = sorted((p for p in pivots if p.type == "low"), key=lambda p: p.confirmed_at_epoch)

    breaks: list[StructureBreak] = []
    broken: set[tuple[str, int]] = set()
    trend: str | None = None

    for candle in ordered:
        ch = [h for h in highs if h.confirmed_at_epoch < candle.epoch]
        cl = [l for l in lows if l.confirmed_at_epoch < candle.epoch]
        last_high = ch[-1] if ch else None
        last_low = cl[-1] if cl else None

        up = last_high is not None and ("high", last_high.epoch) not in broken and candle.close > last_high.level
        down = last_low is not None and ("low", last_low.epoch) not in broken and candle.close < last_low.level
        if up and down:
            continue  # candle ambiguo: nao emite nada

        if up:
            broken.add(("high", last_high.epoch))
            kind = "msb" if trend == "down" else "bos"
            trend = "up"
            breaks.append(StructureBreak(epoch=candle.epoch, type=kind, level=last_high.level,
                                         direction="up", pivot_epoch=last_high.epoch))
        elif down:
            broken.add(("low", last_low.epoch))
            kind = "msb" if trend == "up" else "bos"
            trend = "down"
            breaks.append(StructureBreak(epoch=candle.epoch, type=kind, level=last_low.level,
                                         direction="down", pivot_epoch=last_low.epoch))
    return breaks


def analyze_price_structure(candles: list, window: int = 2) -> dict:
    """Análise completa da estrutura de preço.

    Args:
        candles: Lista de Candle (OHLC apenas)
        window: Janela para detecção de pivôs swing

    Returns:
        Dict com chaves: pivots, fvgs, breaks (listas de dataclasses)
    """
    pivots = detect_swing_pivots(candles, window)
    fvgs = detect_fvgs(candles)
    breaks = detect_structure_breaks(candles, pivots)

    return {
        "pivots": pivots,
        "fvgs": fvgs,
        "breaks": breaks,
    }


def events_to_dashboard(result: dict) -> list[dict]:
    """Converte eventos de estrutura de preço para formato simples para o painel.

    Retorna lista de dicts com:
    - type: pivot_high, pivot_low, fvg_bullish, fvg_bearish, bos_up, bos_down, msb_up, msb_down
    - epoch_start: epoch inicial
    - epoch_end: epoch final (mesmo para linhas, diferente para zonas)
    - price: preço principal (para linhas) ou top/bottom (para zonas FVG)
    - extra: dict com campos adicionais (size, filled, etc.)

    Args:
        result: Saída de analyze_price_structure

    Returns:
        Lista de dicts prontos para JSON
    """
    dashboard: list[dict] = []

    # Pivôs -> linhas horizontais
    for p in result.get("pivots", []):
        dashboard.append({
            "type": f"pivot_{p.type}",
            "epoch_start": p.epoch,
            "epoch_end": p.confirmed_at_epoch,
            "price": p.level,
            "extra": {"window": p.window},
        })

    # FVGs -> zonas (retângulos)
    for f in result.get("fvgs", []):
        dashboard.append({
            "type": f"fvg_{f.type}",
            "epoch_start": f.epoch,
            "epoch_end": f.filled_at_epoch if f.filled else f.epoch,
            "price": (f.top + f.bottom) / 2,  # preço médio da zona
            "extra": {
                "top": f.top,
                "bottom": f.bottom,
                "size": f.size,
                "filled": f.filled,
                "filled_at_epoch": f.filled_at_epoch,
            },
        })

    # Breaks -> linhas no ponto de rompimento
    for b in result.get("breaks", []):
        dashboard.append({
            "type": f"{b.type}_{b.direction}",
            "epoch_start": b.epoch,
            "epoch_end": b.epoch,
            "price": b.level,
            "extra": {"pivot_epoch": b.pivot_epoch},
        })

    return dashboard


def price_structure_to_json(result: dict) -> dict:
    """Converte resultado de analyze_price_structure para formato JSON-serializável.

    Usa dataclasses.asdict para converter dataclasses (SwingPivot, FVG, StructureBreak)
    em dicionários puros, recursivamente.

    Args:
        result: Saída de analyze_price_structure

    Returns:
        Dict com chaves 'pivots', 'fvgs', 'breaks' contendo listas de dicts.
    """
    return {
        "pivots": [asdict(p) if is_dataclass(p) else dict(p) for p in result.get("pivots", [])],
        "fvgs": [asdict(f) if is_dataclass(f) else dict(f) for f in result.get("fvgs", [])],
        "breaks": [asdict(b) if is_dataclass(b) else dict(b) for b in result.get("breaks", [])],
    }


# Para compatibilidade com testes que esperam as classes exportadas
__all__ = [
    "SwingPivot",
    "FVG",
    "StructureBreak",
    "detect_swing_pivots",
    "detect_fvgs",
    "detect_structure_breaks",
    "analyze_price_structure",
    "events_to_dashboard",
    "price_structure_to_json",
]
