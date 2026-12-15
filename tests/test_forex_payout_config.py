"""Tests for forex payout configuration (PAYOUT_BELOW_MIN foundation)."""
import pytest
from decimal import Decimal
from engine.config import Settings


def test_default_forex_min_payout_total(monkeypatch):
    """Default value is Decimal('1.75') without env var."""
    monkeypatch.delenv('FOREX_MIN_PAYOUT_TOTAL', raising=False)
    s = Settings(_env_file=None)
    assert s.forex_min_payout_total == Decimal('1.75')
    assert type(s.forex_min_payout_total) is Decimal


def test_env_override_forex_min_payout_total(monkeypatch):
    """Environment variable FOREX_MIN_PAYOUT_TOTAL overrides default."""
    monkeypatch.setenv('FOREX_MIN_PAYOUT_TOTAL', '1.80')
    s = Settings(_env_file=None)
    assert s.forex_min_payout_total == Decimal('1.80')


@pytest.mark.parametrize('value', ['1.75', '1.00', '2.5', '10', '99.99'])
def test_env_decimal_strings_accepted(monkeypatch, value):
    """Decimal strings are accepted and parsed."""
    monkeypatch.setenv('FOREX_MIN_PAYOUT_TOTAL', value)
    s = Settings(_env_file=None)
    assert s.forex_min_payout_total == Decimal(value)


@pytest.mark.parametrize('value,match', [
    ('NaN', 'finite'),
    ('Infinity', 'finite'),
    ('-Infinity', 'finite'),
    ('-0.5', '>= 1'),
    ('0', '>= 1'),
    ('0.9', '>= 1'),
    ('101', '<= 100'),
    ('200', '<= 100'),
    ('not-a-number', 'valid decimal'),
    ('', 'valid decimal'),
])
def test_invalid_env_values_rejected(monkeypatch, value, match):
    """Invalid env values are rejected with appropriate error."""
    monkeypatch.setenv('FOREX_MIN_PAYOUT_TOTAL', value)
    with pytest.raises(ValueError, match=match):
        Settings(_env_file=None)


@pytest.mark.parametrize('value', [True, False])
def test_bool_direct_rejected(value):
    """Boolean True/False passed directly to Settings constructor rejected."""
    with pytest.raises(ValueError, match='boolean'):
        Settings(_env_file=None, forex_min_payout_total=value)


@pytest.mark.parametrize('value', ['true', 'false', 'True', 'False'])
def test_bool_string_env_rejected(monkeypatch, value):
    """Boolean string env values rejected."""
    monkeypatch.setenv('FOREX_MIN_PAYOUT_TOTAL', value)
    with pytest.raises(ValueError, match='boolean'):
        Settings(_env_file=None)


@pytest.mark.parametrize('override, esperado', [(None, '1.75'), ('1.80', '1.80')])
def test_runner_conserva_o_piso_padrao_sem_consumir_override(monkeypatch, override, esperado):
    from scripts.aceite_1_live_demo import MIN_PAYOUT_TOTAL

    if override is None:
        monkeypatch.delenv('FOREX_MIN_PAYOUT_TOTAL', raising=False)
    else:
        monkeypatch.setenv('FOREX_MIN_PAYOUT_TOTAL', override)
    settings = Settings(_env_file=None)
    assert settings.forex_min_payout_total == Decimal(esperado)
    assert MIN_PAYOUT_TOTAL is Settings.model_fields['forex_min_payout_total'].default
    assert MIN_PAYOUT_TOTAL == Decimal('1.75')
