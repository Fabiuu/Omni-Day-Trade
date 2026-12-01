# v22x36h (decisão registrada): universo forex COMPLETO (25 pares)
# por flag ADITIVA --universo-forex-25. Default OFF byte-identico;
# exclusiva com --symbols e --synthetic-r100 (fail-closed); os pares
# fora da PAIRS pinada entram pela allowlist extra_symbols do feed.
from types import SimpleNamespace

import pytest

import scripts.aceite_1_live_demo as runner
from engine.data.forex_public_feed import PAIRS, ForexPublicFeed
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112


def _args(symbols=None, synthetic=False, universo25=False):
    return SimpleNamespace(symbols=symbols, synthetic_r100=synthetic,
                           universo_forex_25=universo25)


def test_default_sem_flag_segue_pairs_de_3():
    assert runner._runner_symbols(_args()) == sorted(PAIRS)


def test_universo25_devolve_os_25_ordenados():
    out = runner._runner_symbols(_args(universo25=True))
    assert out == sorted(FOREX_UNIVERSE_20261112)
    assert len(out) == 25
    assert set(PAIRS) <= set(out)


def test_universo25_exclui_symbols_e_synthetic():
    with pytest.raises(SystemExit):
        runner._runner_symbols(_args(symbols='frxEURUSD', universo25=True))
    with pytest.raises(SystemExit):
        runner._runner_symbols(_args(synthetic=True, universo25=True))


def test_producao_argv_runner_liga_universo25():
    # v22x36h fix (decisão registrada): o caminho de PRODUCAO
    # (tray/launcher) TAMBEM liga os 25 pares (e com eles a ancora
    # T-90 do runner); sem a flag o continuo caia na PAIRS de 3.
    from scripts.launcher_demo_continuo import (ConfigContinuo,
                                                argv_runner)
    cfg = ConfigContinuo(runner_root='/R', runner_commit='a' * 40,
                         work_root='/W', db_path='/D',
                         evidence_path='/E', pin='123456')
    argv = argv_runner(cfg)
    assert '--universo-forex-25' in argv
    assert '--symbols' not in argv and '--synthetic-r100' not in argv


def test_extra_syms_do_universo_25_amplia_allowlist():
    # Mesma expressao do runner: PAIRS pura = None (byte-identico);
    # universo 25 = os 22 extras na allowlist aditiva do feed.
    symbols = runner._runner_symbols(_args(universo25=True))
    extra = frozenset(s for s in symbols if s not in PAIRS) or None
    assert extra is not None and len(extra) == 22
    feed = ForexPublicFeed('frxAUDUSD', duration_s=2100,
                           history_count=100, extra_symbols=extra)
    assert feed.config.symbol == 'frxAUDUSD'
    # Sem a allowlist segue fail-closed (comportamento legado intacto).
    with pytest.raises(ValueError):
        ForexPublicFeed('frxAUDUSD', duration_s=2100, history_count=100)
