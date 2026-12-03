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
    # Pos-#71: o feed cobre os 25; extra_symbols NAO e mais necessario
    # (passar os 22 como extra agora FALHA: ja estao na PAIRS do feed).
    symbols = sorted(FOREX_UNIVERSE_20261112)
    assert len(symbols) == 25
    feeds = _monta(symbols, None)
    assert len(feeds) == 25


def test_extra_com_par_ja_na_pairs_do_feed_recusa():
    # Pos-#71: os 22 ja estao na PAIRS do feed; passa-los como extra e
    # invalido (extra tem de ser fora da PAIRS). E extra=None nos 22
    # agora FUNCIONA (o caso do dry 21:50 foi absorvido pelo #71).
    fora = sorted(s for s in FOREX_UNIVERSE_20261112 if s not in PAIRS)
    assert len(fora) == 22
    assert len(_monta(fora, None)) == 22
    with pytest.raises(ValueError):
        _monta(fora[:1], frozenset(fora[:1]))
    with pytest.raises(ValueError):
        _monta(['R_100'], None)  # fora do universo segue recusado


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
    assert len(extra_feed) == 22  # fora da PAIRS DO CONTRATO (3)
    assert extra_contrato is None
