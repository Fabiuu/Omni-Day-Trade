# v22x36h (decisão registrada): universo forex COMPLETO (25 pares)
# por flag ADITIVA --universo-forex-25. Default OFF byte-identico;
# exclusiva com --symbols e --synthetic-r100 (fail-closed); os pares
# fora da PAIRS pinada entram pela allowlist extra_symbols do feed.
from types import SimpleNamespace

import pytest

import scripts.aceite_1_live_demo as runner
# PAIRS do RUNNER (universo default de 3) vem de deriv_demo_readonly;
# forex_public_feed.PAIRS virou os 25 no #71 e nao e o default do ciclo.
from engine.data.deriv_demo_readonly import PAIRS
from engine.data.forex_public_feed import ForexPublicFeed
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
    # Helper do runner pos-#71: forex conhecido nao vira extra (o feed ja
    # cobre os 25); PAIRS pura = frozenset() (efeito do None legado).
    assert runner._extra_syms_feed(runner._runner_symbols(_args(universo25=True))) == frozenset()
    assert runner._extra_syms_feed(runner._runner_symbols(_args())) == frozenset()
    extra = runner._extra_syms_feed(runner._runner_symbols(_args(universo25=True)))
    feed = ForexPublicFeed('frxAUDUSD', duration_s=2100,
                           history_count=100, extra_symbols=extra)
    assert feed.config.symbol == 'frxAUDUSD'
    # Fora do universo segue fail-closed (R_100 sem opt-in).
    with pytest.raises(ValueError):
        ForexPublicFeed('R_100', duration_s=2100, history_count=100)


def test_universo25_monta_feeds_sem_valueerror():
    # Guarda do bug pos-#71: o runner passava os 22 frx como extra_symbols
    # do feed e o ForexPublicConfig recusava (ValueError 'forex config').
    # Usa o helper REAL do runner (mutante: volta a subtrair so a PAIRS do
    # runner -> ValueError aqui).
    symbols = runner._runner_symbols(_args(universo25=True))
    extra = runner._extra_syms_feed(symbols)
    feeds = {s: ForexPublicFeed(s, duration_s=2100, history_count=100,
                                extra_symbols=extra) for s in symbols}
    assert len(feeds) == 25
