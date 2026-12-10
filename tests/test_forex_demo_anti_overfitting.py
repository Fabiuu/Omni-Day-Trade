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


def test_nightly_proof_excludes_unobserved_side_and_future_settlement():
    from engine.application.forex_demo_anti_overfitting import compare_nightly_demo_fold

    rows = [
        dict(case='a', decided=1001, expires=1011, known=1012, stake=2,
             observed={'CALL': 1.4}, candidate='CALL', current='CALL'),
        dict(case='b', decided=1020, expires=1030, known=1031, stake=1,
             observed={'CALL': -1}, candidate='PUT', current='CALL'),
        dict(case='c', decided=1040, expires=1050, known=1999, stake=1,
             observed={'CALL': -1}, candidate='CALL', current='CALL'),
    ]
    proof = compare_nightly_demo_fold(rows, environment='demo', trained_through=980,
        test_start=1000, test_end=1100, as_of=1110, embargo_s=10, min_paired=2, min_coverage=0.5)
    assert proof['status'] == 'amostra_insuficiente'
    assert proof['n'] == 1 and proof['eligible'] == 3
    assert proof['retorno_nova'] == pytest.approx(0.7)
    assert proof['retorno_atual'] == pytest.approx(0.7)
    assert proof['authority'] == 'none'


@pytest.mark.parametrize('new,old,expected', [(0.72,-1,'melhor'),
                                               (-1,0.72,'pior'), (0.72,0.72,'empate')])
def test_nightly_paired_economics_inert_even_on_win(new, old, expected):
    from engine.application.forex_demo_anti_overfitting import compare_nightly_demo_fold

    rows = [dict(case='case', decided=1001, expires=1011, known=1012, stake=1,
                 observed={'CALL': new, 'PUT': old}, candidate='CALL', current='PUT')]
    opts = dict(environment='demo', trained_through=980, test_start=1000, test_end=1100,
                as_of=1110, embargo_s=10, min_paired=1, min_coverage=1)
    proof = compare_nightly_demo_fold(rows, **opts)
    assert proof == {'status': expected, 'n': 1, 'eligible': 1, 'cobertura': 1,
                     'retorno_nova': new, 'retorno_atual': old, 'authority': 'none'}
    with pytest.raises(ValueError, match='invalid_nightly_proof_window'):
        compare_nightly_demo_fold(rows, **dict(opts, trained_through=991))
    with pytest.raises(ValueError, match='demo_only'):
        compare_nightly_demo_fold(rows, **dict(opts, environment='real'))
    with pytest.raises(ValueError, match='invalid_nightly_proof_case'):
        compare_nightly_demo_fold(rows * 2, **opts)


def test_nightly_walk_forward_disjoint_folds_keep_low_coverage_from_winning():
    from engine.application.forex_demo_anti_overfitting import compare_nightly_demo_walk_forward

    def window(shift):
        return dict(trained_through=980+shift, test_start=1000+shift,
            test_end=1100+shift, as_of=1110+shift, cases=[dict(
                case=f'case{shift}', decided=1001+shift, expires=1011+shift,
                known=1012+shift, stake=1, observed={'CALL': 0.8, 'PUT': -1},
                candidate='CALL', current='PUT')])

    opts = dict(environment='demo', embargo_s=10, min_paired=1, min_coverage=1)
    good = compare_nightly_demo_walk_forward([window(0), window(100)], **opts)
    assert good['status'] == 'melhor' and good['estabilidade'] == 0
    partial = window(100)
    partial['cases'][0]['observed'] = {'CALL': 0.8}
    weak = compare_nightly_demo_walk_forward([window(0), partial], **opts)
    assert weak['status'] == 'amostra_insuficiente' and weak['cobertura'] == 0.5
    assert weak['authority'] == 'none'
    with pytest.raises(ValueError, match='overlapping'):
        compare_nightly_demo_walk_forward([window(0), window(99)], **opts)
