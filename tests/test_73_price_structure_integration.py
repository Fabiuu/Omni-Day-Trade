"""Testes de integração da estrutura de preço (T73) com o orquestrador.
Offline, determinístico, sem rede, sem segredos.
"""
from __future__ import annotations

import json
import sqlite3
import time
from unittest.mock import MagicMock

from engine.models import Candle
from engine.signals.price_structure import analyze_price_structure, events_to_dashboard


def _candle(epoch: int, o: float, h: float, l: float, c: float) -> Candle:
    return Candle("R_100", 60, epoch, o, h, l, c)


def test_analyze_price_structure_causal() -> None:
    """Análise usa apenas candles até o instante atual (sem lookahead futuro)."""
    # Cria série com pivô confirmado no candle 4 (epoch 1240)
    # FVG no candle 2 (epoch 1120)
    candles = [
        _candle(1000, 100, 101, 99, 100.5),
        _candle(1060, 101, 105, 101, 104.5),  # high=105
        _candle(1120, 104, 104.5, 102, 103),  # FVG bullish 101-102 (low=102 > high_0=101)
        _candle(1180, 103, 104, 102, 103),
        _candle(1240, 108, 110, 107, 108),    # pivô high center=108, right window starts
        _candle(1300, 108, 109, 107, 108),
        _candle(1360, 103, 104, 102, 103),    # confirma pivô high 110 em epoch 1360
    ]
    
    # Análise com todos os candles
    full_result = analyze_price_structure(candles, window=2)
    
    # Análise parcial (até epoch 1180 - antes da confirmação do pivô)
    partial_candles = candles[:4]  # até epoch 1180
    partial_result = analyze_price_structure(partial_candles, window=2)
    
    # FVG deve aparecer em ambos (emitido no epoch 1120) - filtrar por epoch do candle parcial
    limit_epoch = partial_candles[-1].epoch
    full_fvgs = [(f.epoch, f.type, f.top, f.bottom) for f in full_result["fvgs"] if f.epoch <= limit_epoch]
    partial_fvgs = [(f.epoch, f.type, f.top, f.bottom) for f in partial_result["fvgs"]]
    assert full_fvgs == partial_fvgs
    
    # Pivô NÃO deve aparecer na parcial (ainda não confirmado - confirmed_at_epoch=1360)
    full_pivots = [(p.epoch, p.type, p.level, p.confirmed_at_epoch) for p in full_result["pivots"]]
    partial_pivots = [(p.epoch, p.type, p.level, p.confirmed_at_epoch) for p in partial_result["pivots"]]
    assert len(full_pivots) == 1
    assert len(partial_pivots) == 0  # ainda não confirmado
    
    # Adiciona candles de confirmação
    candles_with_confirmation = candles[:6]  # até epoch 1300
    partial2 = analyze_price_structure(candles_with_confirmation, window=2)
    partial2_pivots = [(p.epoch, p.type, p.level, p.confirmed_at_epoch) for p in partial2["pivots"]]
    assert len(partial2_pivots) == 0  # ainda precisa do candle 1360 para confirmar
    
    # Com todos os candles
    assert len(full_result["pivots"]) == 1
    assert full_result["pivots"][0].confirmed_at_epoch == 1360


def test_dashboard_format_includes_fvg_and_pivots() -> None:
    """events_to_dashboard retorna formato adequado para painel desenhar FVG/pivots."""
    candles = [
        _candle(1000, 100, 101, 99, 100.5),
        _candle(1060, 101, 105, 101, 104.5),
        _candle(1120, 104, 104.5, 102, 103),  # FVG bullish
        _candle(1180, 108, 110, 107, 108),    # pivô high center
        _candle(1240, 108, 109, 107, 108),
        _candle(1300, 103, 104, 102, 103),    # confirma pivô
    ]
    result = analyze_price_structure(candles, window=2)
    dashboard = events_to_dashboard(result)
    
    assert isinstance(dashboard, list)
    assert len(dashboard) > 0
    
    # Verifica estrutura de cada item
    for item in dashboard:
        assert "type" in item
        assert "epoch_start" in item
        assert "epoch_end" in item
        assert "price" in item
        assert "extra" in item
    
    # Deve ter pelo menos 1 FVG bullish (o primeiro em epoch 1120)
    fvg_items = [d for d in dashboard if d["type"] == "fvg_bullish"]
    assert len(fvg_items) >= 1
    fvg = fvg_items[0]
    assert fvg["extra"]["top"] == 102.0
    assert fvg["extra"]["bottom"] == 101.0
    assert fvg["extra"]["size"] == 1.0
    assert fvg["extra"]["filled"] is False
    
    # Deve ter pivô high
    pivot_items = [d for d in dashboard if d["type"] == "pivot_high"]
    assert len(pivot_items) == 1
    pivot = pivot_items[0]
    assert pivot["price"] == 110.0
    assert pivot["epoch_start"] == 1180
    assert pivot["epoch_end"] == 1300


def test_journal_logging_dl_structure() -> None:
    """Verifica que dl_structure é registrado no journal com campos corretos."""
    conn = sqlite3.connect(":memory:")
    conn.execute("""
        CREATE TABLE journal (
            ts INTEGER,
            kind TEXT,
            payload TEXT
        )
    """)
    conn.commit()
    
    # Simula o log que o orquestrador faz
    from engine.signals.price_structure import analyze_price_structure, events_to_dashboard
    
    candles = [
        _candle(1000, 100, 101, 99, 100.5),
        _candle(1060, 101, 105, 101, 104.5),
        _candle(1120, 104, 104.5, 102, 103),
        _candle(1180, 108, 110, 107, 108),
        _candle(1240, 108, 109, 107, 108),
        _candle(1300, 103, 104, 102, 103),
    ]
    price_structure = analyze_price_structure(candles, window=2)
    dashboard_data = events_to_dashboard(price_structure)
    
    payload = {
        "symbol": "R_100",
        "epoch": candles[-1].epoch,
        "pivots_count": len(price_structure.get("pivots", [])),
        "fvgs_count": len(price_structure.get("fvgs", [])),
        "breaks_count": len(price_structure.get("breaks", [])),
        "dashboard": dashboard_data,
    }
    
    ts = time.time_ns() // 1_000_000
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (ts, "dl_structure", json.dumps(payload, ensure_ascii=False)),
    )
    conn.commit()
    
    # Verifica se foi gravado
    row = conn.execute("SELECT kind, payload FROM journal WHERE kind='dl_structure'").fetchone()
    assert row is not None
    assert row[0] == "dl_structure"
    
    logged_payload = json.loads(row[1])
    assert logged_payload["symbol"] == "R_100"
    assert logged_payload["pivots_count"] == 1
    assert logged_payload["fvgs_count"] >= 1  # pode haver múltiplos FVGs
    assert logged_payload["breaks_count"] == 0
    assert "dashboard" in logged_payload
    assert isinstance(logged_payload["dashboard"], list)
    assert len(logged_payload["dashboard"]) >= 2  # pelo menos 1 FVG + 1 pivot
    
    conn.close()


def test_confidence_payload_includes_price_structure() -> None:
    """Verifica que dl_confidence inclui price_structure no payload."""
    from engine.agents.confidence import ConfidenceReport, compute_confidence, log_confidence
    from engine.data.market_domain import MarketDomain
    from engine.models import Regime, Vote
    
    # Mock decision_logger
    mock_logger = MagicMock()
    
    # Cria price_structure simulada
    candles = [
        _candle(1000, 100, 101, 99, 100.5),
        _candle(1060, 101, 105, 101, 104.5),
        _candle(1120, 104, 104.5, 102, 103),
    ]
    price_structure = analyze_price_structure(candles, window=2)
    
    # Cria ConfidenceReport com price_structure
    report = ConfidenceReport(
        score=75,
        componentes={"analyst_technical": 50.0},
        razoes=["calibrado com histórico real", "regime: trend"],
        domain="binary",
        calibrated=True,
        price_structure=price_structure,
    )
    
    log_confidence(mock_logger, 123, report)
    
    # Verifica se _log_journal foi chamado com dl_confidence e price_structure
    mock_logger._log_journal.assert_called_once()
    call_args = mock_logger._log_journal.call_args
    assert call_args[0][0] == "dl_confidence"
    payload = call_args[0][1]
    assert payload["decision_id"] == 123
    assert payload["score"] == 75
    assert "price_structure" in payload
    assert payload["price_structure"]["pivots"] == []  # não há pivôs confirmados ainda
    assert len(payload["price_structure"]["fvgs"]) >= 1


def test_no_future_leakage_in_orchestrator_context() -> None:
    """Testa que a estrutura de preço no contexto do orquestrador não vaza futuro."""
    # Este teste simula o que o orquestrador faz: passa candles[:k] para analyze_price_structure
    # e verifica que eventos com epoch <= candles[k-1].epoch são idênticos
    
    # Gera 20 candles
    candles = []
    price = 100.0
    for i in range(20):
        o = price
        c = o + (0.5 if i % 3 == 0 else -0.3)
        h = max(o, c) + 0.2
        l = min(o, c) - 0.2
        candles.append(_candle(1000 + i * 60, o, h, l, c))
        price = c
    
    # Análise completa
    full = analyze_price_structure(candles, window=2)
    
    # Testes em vários pontos de corte
    for k in [8, 12, 16]:
        partial = analyze_price_structure(candles[:k], window=2)
        limit_epoch = candles[k - 1].epoch
        
        # Pivôs: apenas os confirmados até limit_epoch
        full_pivots = [
            (p.epoch, p.type, p.level, p.confirmed_at_epoch) 
            for p in full["pivots"] 
            if p.confirmed_at_epoch <= limit_epoch
        ]
        partial_pivots = [
            (p.epoch, p.type, p.level, p.confirmed_at_epoch) 
            for p in partial["pivots"]
        ]
        assert full_pivots == partial_pivots, f"Pivots divergem em k={k}"
        
        # Breaks: apenas os com epoch <= limit_epoch
        full_breaks = [
            (b.epoch, b.type, b.level, b.direction) 
            for b in full["breaks"] 
            if b.epoch <= limit_epoch
        ]
        partial_breaks = [
            (b.epoch, b.type, b.level, b.direction) 
            for b in partial["breaks"]
        ]
        assert full_breaks == partial_breaks, f"Breaks divergem em k={k}"
        
        # FVGs: apenas os emitidos até limit_epoch (filled pode mudar, mas top/bottom/tipo não)
        full_fvgs = [
            (f.epoch, f.type, f.top, f.bottom) 
            for f in full["fvgs"] 
            if f.epoch <= limit_epoch
        ]
        partial_fvgs = [
            (f.epoch, f.type, f.top, f.bottom) 
            for f in partial["fvgs"]
        ]
        assert full_fvgs == partial_fvgs, f"FVGs divergem em k={k}"


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
