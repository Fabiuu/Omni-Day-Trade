"""Testes da validacao anti-overfitting offline (default OFF, payout real)."""
import pytest

from engine.application.forex_demo_anti_overfitting import (
    AntiOverfittingReport,
    create_anti_overfitting_validator,
    validate_anti_overfitting,
    _net_returns,
)

PAYOUT = 0.87


def _outcomes(wins, losses):
    return [1] * wins + [-1] * losses


def _strategies(n=3, wins_a=30, wins_other=20, total=40):
    s = {'alpha': _outcomes(wins_a, total - wins_a)}
    for i in range(n - 1):
        s['beta_%d' % i] = _outcomes(wins_other, total - wins_other)
    return s


def test_factory_off_and_strict_boolean():
    assert create_anti_overfitting_validator(strategies=_strategies(), n_folds=4, payout=PAYOUT) is None
    with pytest.raises(ValueError):
        create_anti_overfitting_validator(enabled=1, strategies=_strategies(), n_folds=4, payout=PAYOUT)


def test_payout_validation():
    for bad in (True, 0, 1, 1.5, -0.5, float('nan'), float('inf'), '0.87', 0):
        with pytest.raises(ValueError):
            validate_anti_overfitting(strategies=_strategies(), n_folds=4, payout=bad)


def test_net_returns_exact():
    assert _net_returns([1, -1, 1], payout=0.87) == [0.87, -1.0, 0.87]
    for bad in ([1, 0], [True, -1], [1, 2], ['1', -1]):
        with pytest.raises(ValueError):
            _net_returns(bad, payout=0.87)


def test_strategies_validation():
    with pytest.raises(ValueError):
        validate_anti_overfitting(strategies={'only_one': _outcomes(20, 20)}, n_folds=4, payout=PAYOUT)
    with pytest.raises(ValueError):
        validate_anti_overfitting(strategies={'a': _outcomes(10, 9), 'b': _outcomes(10, 9)}, n_folds=4, payout=PAYOUT)
    with pytest.raises(ValueError):
        validate_anti_overfitting(strategies={'Chave Ruim': _outcomes(20, 20), 'ok': _outcomes(20, 20)},
                                  n_folds=4, payout=PAYOUT)


def test_folds_validation():
    for bad in (3, 17, True, '4', 4.5):
        with pytest.raises(ValueError):
            validate_anti_overfitting(strategies=_strategies(), n_folds=bad, payout=PAYOUT)


def test_clear_winner_low_pbo_and_report_shape():
    report = validate_anti_overfitting(strategies=_strategies(n=3, wins_a=31, wins_other=19),
                                       n_folds=4, payout=PAYOUT)
    assert type(report) is AntiOverfittingReport
    assert report.folds == 4
    assert report.pbo == 0.0
    assert report.authority == 'none'
    assert isinstance(report.deflated_sharpe, float)
    diag = report.diagnostic()
    assert diag['authority'] == 'none'
    diag['injected'] = 1
    assert 'injected' not in report.diagnostic()


def test_overfit_seal_not_trustworthy():
    # Estrategias iguais: qualquer "melhor IS" e ruido; desempenho OOS do escolhido
    # nao supera a mediana na maioria dos folds => PBO alto => selo nao confiavel.
    import itertools

    base = list(itertools.islice(itertools.cycle([1, -1, -1, 1, -1, 1, 1, -1]), 40))
    strategies = {'s_%02d' % i: base[i:] + base[:i] for i in range(4)}
    report = validate_anti_overfitting(strategies=strategies, n_folds=4, payout=PAYOUT)
    assert report.seal == 'not_trustworthy'
    assert report.authority == 'none'


def test_no_io_signature():
    import inspect

    sig = inspect.signature(validate_anti_overfitting)
    assert list(sig.parameters) == ['strategies', 'n_folds', 'payout']
