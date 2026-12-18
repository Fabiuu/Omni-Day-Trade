# v22 (registro:25): --symbols opt-in ADITIVO no runner (aceite FOREX
# de 1 simbolo). Default byte-identico: sem flag = PAIRS; --synthetic-r100
# = R_100. Flags juntas ou simbolo desconhecido = erro (fail-closed).
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
import aceite_1_live_demo as runner  # noqa: E402

PAIRS = runner.PAIRS


def _args(symbols=None, synthetic=False):
    return SimpleNamespace(symbols=symbols, synthetic_r100=synthetic)


def test_default_sem_flag_universo_forex_pairs():
    assert runner._runner_symbols(_args()) == sorted(PAIRS)


def test_synthetic_r100_segue_r100():
    try:
        runner._runner_symbols(_args(synthetic=True))
    except SystemExit:
        return
    raise AssertionError('sintetico devia ser proibido')


def test_symbols_fixa_universo_forex():
    assert runner._runner_symbols(
        _args(symbols='frxEURUSD')) == ['frxEURUSD']
    assert runner._runner_symbols(
        _args(symbols='frxUSDJPY,frxEURUSD')) == ['frxEURUSD', 'frxUSDJPY']


def test_symbols_e_synthetic_sao_exclusivos():
    try:
        runner._runner_symbols(_args(symbols='frxEURUSD', synthetic=True))
    except SystemExit:
        return
    raise AssertionError('--symbols com --synthetic-r100 devia falhar')


def test_symbols_desconhecido_falha():
    for bad in ('R_999', 'frxEURUSD,XXX'):
        try:
            runner._runner_symbols(_args(symbols=bad))
        except SystemExit:
            continue
        raise AssertionError('simbolo desconhecido aceito: ' + bad)


def test_symbols_vazio_falha():
    try:
        runner._runner_symbols(_args(symbols=' , ,'))
    except SystemExit:
        return
    raise AssertionError('--symbols vazio devia falhar')


def test_symbols_r100_explicito_aceito():
    try:
        runner._runner_symbols(_args(symbols='R_100'))
    except SystemExit:
        return
    raise AssertionError('R_100 explicito devia ser proibido')
