"""Testes de isolamento de domínio para T76.

- Omni so binario: simbolos fora da lista sao cortados
- Símbolos incompatíveis são cortados antes de indicadores
"""
import pytest
from engine.config import get_settings
from engine.data.market_domain import MarketDomain, get_default_symbols, validate_symbol, filter_symbols
from engine.signals.vwap import compute_vwap_intraday, CandleWithVolume


class TestDomainDefaults:
    """Padroes do dominio binario."""

    def test_settings_default_market_domain_is_binary(self):
        """Configuração padrão usa MarketDomain.BINARY."""
        settings = get_settings()
        assert settings.market_domain == MarketDomain.BINARY

    def test_default_symbols_are_binary_only(self):
        """Símbolos padrão são apenas binários (R_100, R_75, R_50)."""
        settings = get_settings()
        assert set(settings.symbols) == {"R_100"}
        assert "XYZ1" not in settings.symbols
        assert "XYZ2" not in settings.symbols

    def test_get_default_symbols_binary(self):
        """get_default_symbols(BINARY) retorna apenas símbolos binários."""
        symbols = get_default_symbols(MarketDomain.BINARY)
        assert symbols == frozenset(["R_100", "R_75", "R_50"])



class TestBinaryNeverReceivesVolumeIndicators:
    """Modo BINARY nao processa indicadores com volume."""

    def test_vwap_not_called_for_binary_symbols_in_orchestrator(self):
        """
        VWAP intradiário é usa volume.
        Símbolos binários (R_*) não têm volume na Deriv.
        Este teste garante que o VWAP retorna None para candles sem volume,
        que é o caso dos símbolos binários.
        """
        # Simular candles binários (sem volume - volume=0 ou None)
        candles = [
            CandleWithVolume("R_100", 60, 1000, 100, 110, 90, 100, 0),
            CandleWithVolume("R_100", 60, 1060, 100, 110, 90, 100, 0),
        ]
        
        result = compute_vwap_intraday(candles, current_epoch=1200)
        
        # Sem volume válido => VWAP indisponível
        assert result.vwap is None
        assert result.upper_band is None
        assert result.lower_band is None
        assert result.std_dev is None
        assert result.cumulative_volume == 0.0

    def test_foreign_symbols_not_in_binary_allowlist(self):
        """Simbolos fora da lista nao estao na allowlist binaria."""
        binary_symbols = get_default_symbols(MarketDomain.BINARY)
        assert "XYZ1" not in binary_symbols
        assert "XYZ2" not in binary_symbols



class TestDomainIsolationEnforced:
    """Isolamento de domínio é forçado em tempo de execução."""

    def test_validate_symbol_rejects_foreign_in_binary(self):
        """validate_symbol rejeita simbolo fora da lista quando allowlist é binária."""
        binary_symbols = get_default_symbols(MarketDomain.BINARY)
        assert validate_symbol("XYZ1", binary_symbols) is False
        assert validate_symbol("XYZ2", binary_symbols) is False
        assert validate_symbol("R_100", binary_symbols) is True

    def test_filter_symbols_removes_cross_domain(self):
        """filter_symbols remove símbolos de domínio incorreto."""
        binary_symbols = get_default_symbols(MarketDomain.BINARY)
        mixed = ["R_100", "XYZ1", "R_75", "XYZ2"]
        filtered = filter_symbols(mixed, binary_symbols)
        assert filtered == ["R_100", "R_75"]

    def test_market_domain_enum_values(self):
        """MarketDomain enum tem valores corretos."""
        assert MarketDomain.BINARY.value == "binary"
        assert [m.value for m in MarketDomain] == ["binary"]
