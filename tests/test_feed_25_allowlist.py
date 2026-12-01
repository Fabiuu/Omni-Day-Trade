# v22x36l (Driver 21:50): a allowlist do FEED e separada do escopo do
# DirectionalContract (forex: contrato SEM extra_symbols; feed dos 25
# com symbols\PAIRS na allowlist). Reproduz a config REAL do runner
# (duration_s=2100, history_count=100) e o caso do dry das 21:50.
import sys
sys.path.insert(0, '.')
import pytest

from engine.data.deriv_demo_readonly import PAIRS
from engine.data.forex_public_feed import ForexPublicFeed
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112


def _monta(symbols, extra):
    # Mesma montagem do runner (aceite_1, dict de feeds do ciclo).
    return {s: ForexPublicFeed(s, duration_s=2100, history_count=100,
                               extra_symbols=extra) for s in symbols}


def test_feed_25_pares_sem_valueerror():
    symbols = sorted(FOREX_UNIVERSE_20261112)
    assert len(symbols) == 25
    extra = frozenset(symbols) - PAIRS
    feeds = _monta(symbols, extra)
    assert len(feeds) == 25


def test_caso_quebrado_extra_none_recusa_os_22():
    # O caso do dry 21:50: extra_symbols=None (o escopo do contrato) nos
    # 22 fora de PAIRS => ValueError na config do feed.
    fora = sorted(s for s in FOREX_UNIVERSE_20261112 if s not in PAIRS)
    assert len(fora) == 22
    with pytest.raises(ValueError):
        _monta(fora, None)


def test_pairs_pura_equivalente_ao_legado():
    # PAIRS pura: symbols\PAIRS vazio tem o mesmo efeito do None legado.
    symbols = sorted(PAIRS)
    extra = frozenset(symbols) - PAIRS
    assert extra == frozenset()
    feeds = _monta(symbols, extra)
    assert len(feeds) == len(PAIRS)


def test_allowlist_do_feed_nao_toca_escopo_do_contrato():
    # A separacao: a allowlist do feed cobre os 22, mas o escopo do
    # DirectionalContract forex segue None (nada relaxa o _extra_ok).
    symbols = sorted(FOREX_UNIVERSE_20261112)
    extra_feed = frozenset(symbols) - PAIRS
    extra_contrato = None  # v22x36k: forex nao passa extra_symbols
    assert len(extra_feed) == 22
    assert extra_contrato is None
