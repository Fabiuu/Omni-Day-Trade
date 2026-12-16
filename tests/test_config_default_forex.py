"""Default vivo e forex; sintetico so por opt-in explicito."""
from engine.config import Settings


def test_deriv_symbols_default_e_forex(monkeypatch):
    monkeypatch.delenv('DERIV_SYMBOLS', raising=False)
    s = Settings(_env_file=None)
    assert s.deriv_symbols == 'frxEURUSD'
    assert s.symbols == ['frxEURUSD']
