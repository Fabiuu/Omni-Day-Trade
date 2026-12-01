"""Market domain enumeration: o Omni e so de opcoes binarias (Deriv).

Enum de um unico valor mantido para nao mudar as assinaturas existentes.
No network calls, no order execution, no model inference.
"""
from __future__ import annotations

from enum import Enum


class MarketDomain(str, Enum):
    """Market domain identifier.

    BINARY - Deriv binary options (forex, synthetic indices)
    """
    BINARY = "binary"


# Default allowed symbols (can be overridden via injection)
DEFAULT_BINARY_SYMBOLS = frozenset(["R_100", "R_75", "R_50"])


def get_default_symbols(domain: MarketDomain) -> frozenset[str]:
    """Return default allowed symbols for a domain."""
    if domain == MarketDomain.BINARY:
        return DEFAULT_BINARY_SYMBOLS
    raise ValueError(f"Unknown domain: {domain}")


def validate_symbol(symbol: str, allowed: frozenset[str]) -> bool:
    """Check if symbol is in allowed set."""
    return symbol in allowed


def filter_symbols(symbols: list[str], allowed: frozenset[str]) -> list[str]:
    """Return only symbols that are in the allowed set, preserving order."""
    return [s for s in symbols if s in allowed]
