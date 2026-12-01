"""Guardas do item 4 rev4 (payout como peso)."""
import pytest

from engine.data.payout_peso import breakeven_payout, peso_payout


def test_breakeven_formula_aprovada():
    # payout 2.0 -> 0.50 + 0.03 = 0.53
    assert abs(breakeven_payout(2.0) - 0.53) < 1e-9
    # payout 1.94 -> ~0.5155 + 0.03
    assert abs(breakeven_payout(1.94) - (1 / 1.94 + 0.03)) < 1e-9


def test_peso_clampado_080_125():
    assert peso_payout(1.94, 1.94) == 1.0
    assert peso_payout(3.0, 1.94) == 1.25   # teto
    assert peso_payout(1.2, 1.94) == 0.80   # piso


def test_entrada_invalida_fail_closed():
    for ruim in (None, '1.94', float('nan'), float('inf'), True):
        with pytest.raises(ValueError):
            breakeven_payout(ruim)
        with pytest.raises(ValueError):
            peso_payout(ruim, 1.94)
    with pytest.raises(ValueError):
        breakeven_payout(1.0)   # payout deve ser > 1
    with pytest.raises(ValueError):
        breakeven_payout(0.94)  # convencao liquida NAO aceita
    with pytest.raises(ValueError):
        peso_payout(1.94, 0.5)
