"""Testes para engine/signals/price_structure.py - T68 estrutura de preço."""
from __future__ import annotations

from engine.models import Candle
from engine.signals.price_structure import (
    SwingPivot,
    FVG,
    StructureBreak,
    detect_swing_pivots,
    detect_fvgs,
    detect_structure_breaks,
    analyze_price_structure,
    events_to_dashboard,
)


def _candle(epoch: int, o: float, h: float, l: float, c: float) -> Candle:
    return Candle("R_100", 60, epoch, o, h, l, c)


def test_swing_high_detection() -> None:
    """Pivô de alta: centro é maior que janela left/right, confirmado sem olhar futuro."""
    # Janela = 2 (2 candles à esquerda e 2 à direita)
    # Índice 2 é o pivô: high=110, esquerda [100, 105], direita [108, 103]
    candles = [
        _candle(1000, 100, 101, 99, 100),   # i=0
        _candle(1060, 105, 106, 104, 105),  # i=1
        _candle(1120, 108, 110, 107, 108),  # i=2 - PIVÔ HIGH (confirma em i=4)
        _candle(1180, 108, 109, 107, 108),  # i=3
        _candle(1240, 103, 104, 102, 103),  # i=4 - confirmação do pivô em i=2
    ]
    pivots = detect_swing_pivots(candles, window=2)
    highs = [p for p in pivots if p.type == "high"]
    assert len(highs) == 1
    assert highs[0].epoch == 1120
    assert highs[0].level == 110.0
    assert highs[0].confirmed_at_epoch == 1240


def test_swing_low_detection() -> None:
    """Pivô de baixa: centro é menor que janela left/right."""
    candles = [
        _candle(1000, 100, 101, 99, 100),
        _candle(1060, 95, 96, 94, 95),
        _candle(1120, 92, 93, 90, 92),       # i=2 - PIVÔ LOW
        _candle(1180, 93, 94, 92, 93),
        _candle(1240, 98, 99, 97, 98),       # i=4 - confirmação
    ]
    pivots = detect_swing_pivots(candles, window=2)
    lows = [p for p in pivots if p.type == "low"]
    assert len(lows) == 1
    assert lows[0].epoch == 1120
    assert lows[0].level == 90.0
    assert lows[0].confirmed_at_epoch == 1240


def test_swing_no_lookahead() -> None:
    """Evento só confirmado quando janela right completa; adicionar candles futuros não muda passado."""
    candles = [
        _candle(1000, 100, 101, 99, 100),
        _candle(1060, 105, 106, 104, 105),
        _candle(1120, 108, 110, 107, 108),  # candidato a high
        _candle(1180, 108, 109, 107, 108),
    ]
    # Ainda não confirmado (falta 1 candle à direita para window=2)
    pivots = detect_swing_pivots(candles, window=2)
    assert len(pivots) == 0

    # Adiciona candle de confirmação
    candles.append(_candle(1240, 103, 104, 102, 103))
    pivots = detect_swing_pivots(candles, window=2)
    assert len(pivots) == 1
    assert pivots[0].confirmed_at_epoch == 1240

    # Adiciona MAIS candles futuros - eventos anteriores não mudam
    candles.append(_candle(1300, 102, 103, 101, 102))
    candles.append(_candle(1360, 101, 102, 100, 101))
    pivots2 = detect_swing_pivots(candles, window=2)
    assert len(pivots2) == 1
    assert pivots2[0].epoch == 1120
    assert pivots2[0].confirmed_at_epoch == 1240


def test_fvg_bullish() -> None:
    """FVG bullish: gap entre low do candle 3 e high do candle 1."""
    # Candle 0: alta
    # Candle 1: alta forte - cria gap
    # Candle 2: baixa - não preenche o gap
    candles = [
        _candle(1000, 100, 101, 99, 100.5),   # 0
        _candle(1060, 101, 105, 101, 104.5),  # 1 - high=105
        _candle(1120, 104, 104.5, 102, 103),  # 2 - low=102 > high_0=101 => FVG bullish 101-102
    ]
    fvgs = detect_fvgs(candles)
    bullish = [f for f in fvgs if f.type == "bullish"]
    assert len(bullish) == 1
    fvg = bullish[0]
    assert fvg.epoch == 1120
    assert fvg.top == 102.0   # low do candle 2
    assert fvg.bottom == 101.0  # high do candle 0
    assert fvg.size == 1.0
    assert fvg.filled is False
    assert fvg.filled_at_epoch is None


def test_fvg_bearish() -> None:
    """FVG bearish: gap entre high do candle 3 e low do candle 1."""
    candles = [
        _candle(1000, 100, 101, 99, 99.5),    # 0
        _candle(1060, 99, 99.5, 95, 95.5),    # 1 - low=95
        _candle(1120, 96, 98, 96, 97),        # 2 - high=98 < low_0=99 => FVG bearish 98-99
    ]
    fvgs = detect_fvgs(candles)
    bearish = [f for f in fvgs if f.type == "bearish"]
    assert len(bearish) == 1
    fvg = bearish[0]
    assert fvg.epoch == 1120
    assert fvg.top == 99.0    # low do candle 0
    assert fvg.bottom == 98.0  # high do candle 2
    assert fvg.size == 1.0
    assert fvg.filled is False


def test_fvg_filled_later() -> None:
    """FVG preenchido por candle futuro não muda evento original."""
    candles = [
        _candle(1000, 100, 101, 99, 100.5),
        _candle(1060, 101, 105, 101, 104.5),
        _candle(1120, 104, 104.5, 102, 103),  # FVG bullish 101-102
    ]
    fvgs = detect_fvgs(candles)
    assert len(fvgs) == 1
    assert fvgs[0].filled is False

    # Candle futuro preenche o gap (low <= bottom do FVG)
    candles.append(_candle(1180, 101.5, 102.5, 100.5, 101))
    fvgs2 = detect_fvgs(candles)
    # O FVG original continua existindo com filled=True
    assert len(fvgs2) == 1
    assert fvgs2[0].filled is True
    assert fvgs2[0].filled_at_epoch == 1180

    # Mais candles futuros não alteram o preenchimento
    candles.append(_candle(1240, 100, 101, 99, 100))
    fvgs3 = detect_fvgs(candles)
    assert fvgs3[0].filled is True
    assert fvgs3[0].filled_at_epoch == 1180


def test_bos_break_of_structure() -> None:
    """BOS: rompimento de pivô high anterior em tendência de alta."""
    # Cria pivô high confirmado
    # Depois candle rompe acima do nível do pivô
    candles = [
        _candle(1000, 100, 101, 99, 100),
        _candle(1060, 105, 106, 104, 105),
        _candle(1120, 108, 110, 107, 108),  # pivô high = 110 (confirma em 1240)
        _candle(1180, 108, 109, 107, 108),
        _candle(1240, 103, 104, 102, 103),  # confirma pivô
        _candle(1300, 108, 111, 107, 110.5),  # ROMPE high 110 -> close 110.5 > 110 (BOS)
    ]
    pivots = detect_swing_pivots(candles, window=2)
    breaks = detect_structure_breaks(candles, pivots)
    bos = [b for b in breaks if b.type == "bos"]
    assert len(bos) == 1
    assert bos[0].epoch == 1300
    assert bos[0].level == 110.0
    assert bos[0].direction == "up"


def test_msb_choch_change_of_character() -> None:
    """Alta definida por BOS up; depois rompe o ultimo pivo low: MSB down."""
    candles = [
        _candle(1000, 100, 101, 99, 100),
        _candle(1060, 104, 105, 103, 104),
        _candle(1120, 108, 110, 107, 108),   # pivo high 110
        _candle(1180, 107, 108, 106, 107),
        _candle(1240, 105, 106, 104, 105),   # confirma high 110
        _candle(1300, 103, 104, 100, 101),   # pivo low 100
        _candle(1360, 102, 103, 101, 102),
        _candle(1420, 103, 104, 102, 103),   # confirma low 100
        _candle(1480, 110, 112, 109, 111),   # fecha acima de 110: BOS up
        _candle(1540, 99, 100, 97, 98),      # fecha abaixo de 100: MSB down
    ]
    pivots = detect_swing_pivots(candles, window=2)
    breaks = detect_structure_breaks(candles, pivots)
    assert [(b.type, b.direction, b.epoch) for b in breaks] == [("bos", "up", 1480), ("msb", "down", 1540)]
    assert breaks[1].level == 100.0


def test_structure_breaks_no_lookahead() -> None:
    """BOS/MSB só confirmados no candle de rompimento; futuros não mudam passado."""
    candles = [
        _candle(1000, 100, 101, 99, 100),
        _candle(1060, 105, 106, 104, 105),
        _candle(1120, 108, 110, 107, 108),
        _candle(1180, 108, 109, 107, 108),
        _candle(1240, 103, 104, 102, 103),
        _candle(1300, 108, 111, 107, 110.5),  # BOS confirmado aqui
    ]
    pivots = detect_swing_pivots(candles, window=2)
    breaks = detect_structure_breaks(candles, pivots)
    assert len(breaks) == 1
    assert breaks[0].epoch == 1300

    # Adiciona mais candles - BOS não muda
    candles.append(_candle(1360, 110, 112, 109, 111))
    candles.append(_candle(1420, 111, 113, 110, 112))
    pivots2 = detect_swing_pivots(candles, window=2)
    breaks2 = detect_structure_breaks(candles, pivots2)
    # Pode ter novos eventos, mas o BOS original em 1300 permanece
    bos_events = [b for b in breaks2 if b.type == "bos" and b.epoch == 1300]
    assert len(bos_events) == 1
    assert bos_events[0].level == 110.0


def test_analyze_price_structure_integration() -> None:
    """Função integrada retorna todos os eventos determinísticos."""
    candles = [
        _candle(1000, 100, 101, 99, 100),
        _candle(1060, 105, 106, 104, 105),
        _candle(1120, 108, 110, 107, 108),
        _candle(1180, 108, 109, 107, 108),
        _candle(1240, 103, 104, 102, 103),
        _candle(1300, 108, 111, 107, 110.5),  # BOS
        _candle(1360, 110, 112, 108, 109),  # pivô high
        _candle(1420, 108, 109, 106, 107),
        _candle(1480, 106, 107, 104, 105),  # confirma pivô
        _candle(1540, 104, 105, 102, 103),  # MSB down
    ]
    result = analyze_price_structure(candles, window=2)
    assert "pivots" in result
    assert "fvgs" in result
    assert "breaks" in result
    # Verifica determinismo: mesma entrada = mesma saída
    result2 = analyze_price_structure(candles, window=2)
    assert result == result2


def test_events_to_dashboard_format() -> None:
    """Converte eventos para formato simples JSON (linhas/zonas) para o painel."""
    candles = [
        _candle(1000, 100, 101, 99, 100),
        _candle(1060, 105, 106, 104, 105),
        _candle(1120, 108, 110, 107, 108),
        _candle(1180, 108, 109, 107, 108),
        _candle(1240, 103, 104, 102, 103),
        _candle(1300, 108, 111, 107, 110.5),  # BOS
    ]
    result = analyze_price_structure(candles, window=2)
    dashboard = events_to_dashboard(result)
    
    # Verifica estrutura básica
    assert isinstance(dashboard, list)
    assert len(dashboard) > 0
    
    for item in dashboard:
        assert "type" in item
        assert "epoch_start" in item
        assert "epoch_end" in item
        assert "price" in item
        # type pode ser: pivot_high, pivot_low, fvg_bullish, fvg_bearish, bos_up, bos_down, msb_up, msb_down


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])


def test_events_are_causal_on_random_walk() -> None:
    """Propriedade: eventos calculados com candles[:k] aparecem iguais com a serie inteira
    (ignorando filled/filled_at_epoch do FVG, que por definicao olha candles posteriores).
    Para uso em decisao, SEMPRE passe so os candles ate o instante atual."""
    import random
    rnd = random.Random(7)
    price = 100.0
    candles = []
    for i in range(120):
        o = price
        c = o + rnd.uniform(-1.5, 1.5)
        h = max(o, c) + rnd.uniform(0, 0.8)
        l = min(o, c) - rnd.uniform(0, 0.8)
        candles.append(_candle(1000 + i * 60, o, h, l, c))
        price = c
    full = analyze_price_structure(candles, window=2)
    for k in (30, 60, 90):
        part = analyze_price_structure(candles[:k], window=2)
        limit = candles[k - 1].epoch
        for key in ("pivots", "breaks"):
            exp = [e for e in full[key] if getattr(e, "epoch", 0) <= limit and
                   getattr(e, "confirmed_at_epoch", getattr(e, "epoch", 0)) <= limit]
            assert [e for e in part[key]] == exp, (key, k)
        full_fvg = [(f.epoch, f.type, f.top, f.bottom) for f in full["fvgs"] if f.epoch <= limit]
        part_fvg = [(f.epoch, f.type, f.top, f.bottom) for f in part["fvgs"]]
        assert part_fvg == full_fvg, k
