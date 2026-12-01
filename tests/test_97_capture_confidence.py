from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from engine.models import Candle, Vote


@dataclass(frozen=True)
class Dataset:
    candles: tuple[Candle, ...]
    symbol: str = "R_100"
    granularity_s: int = 60
    mode: str = "binary"
    source_kind: str = "synthetic"
    excluded_open_count: int = 0
    gaps: tuple[tuple[int, int], ...] = ()
    source_sha256: str = "fixture-sha"
    provenance: dict = None

    def __post_init__(self):
        if self.provenance is None:
            object.__setattr__(self, "provenance", {"fixture": True})


def candles(count: int, *, tie_at: int | None = None, gap_at: int | None = None) -> tuple[Candle, ...]:
    result = []
    for index in range(count):
        epoch = 1_767_225_540 + index * 60
        if gap_at is not None and index >= gap_at:
            epoch += 60
        close = 100.0 + index * 0.1
        if tie_at == index:
            close = result[-1].close
        result.append(Candle("R_100", 60, epoch, close if tie_at == index else close - 0.02, close + 0.03, close - 0.04, close))
    return tuple(result)


def approving_stub(candidate, context):
    del candidate, context
    return [Vote("stub", True, 0.8, "teste")]


def test_rejects_minimum_test_samples_below_policy():
    from engine.backtest.capture_confidence import run_confidence_pipeline

    with pytest.raises(ValueError, match="min_test_samples"):
        run_confidence_pipeline(Dataset(candles(200)), min_test_samples=99, prediction_fn=approving_stub)


def test_prediction_context_never_contains_outcome_candle():
    from engine.backtest.capture_confidence import run_confidence_pipeline

    seen = []

    def prediction(candidate, context):
        seen.append((candidate.signal.epoch, max(c.epoch for c in context["candles"])))
        return approving_stub(candidate, context)

    run_confidence_pipeline(Dataset(candles(190)), lookback=50, prediction_fn=prediction)

    assert seen
    assert all(last_input_epoch == decision_epoch for decision_epoch, last_input_epoch in seen)


def test_test_scores_do_not_change_when_only_test_closes_change():
    from engine.backtest.capture_confidence import run_confidence_pipeline

    source = candles(220)
    changed = list(source)
    for index in range(170, len(changed)):
        candle = changed[index]
        changed[index] = Candle(candle.symbol, candle.granularity_s, candle.epoch,
                                candle.open, candle.high + 50, candle.low, candle.close + 50)

    first = run_confidence_pipeline(Dataset(source), lookback=50, prediction_fn=approving_stub)
    second = run_confidence_pipeline(Dataset(tuple(changed)), lookback=50, prediction_fn=approving_stub)

    assert first["modes"]["binary"]["training_stats"] == second["modes"]["binary"]["training_stats"]


def test_only_binary_mode_and_proxy_never_calibrates():
    from engine.backtest.capture_confidence import run_confidence_pipeline

    report = run_confidence_pipeline(Dataset(candles(260), source_kind="public_capture"),
                                     lookback=50, prediction_fn=approving_stub)

    assert report["modes"]["binary"]["status"] == "evaluated"
    assert set(report["modes"]) == {"binary"}
    assert report["calibrated"] is False
    assert report["modes"]["binary"]["calibrated"] is False
    assert all(record["calibrated"] is False for record in report["modes"]["binary"]["records"])


def test_gap_and_tie_are_excluded_without_bridge():
    from engine.backtest.capture_confidence import run_confidence_pipeline

    source = candles(320, tie_at=260, gap_at=280)
    gap = (source[279].epoch, source[280].epoch)
    report = run_confidence_pipeline(Dataset(source, gaps=(gap,)), lookback=50,
                                     prediction_fn=approving_stub)
    metrics = report["modes"]["binary"]["metrics"]

    assert metrics["ties"] >= 1
    assert metrics["gaps"] >= 1
    assert all(not (record["decision_epoch"] < gap[1] and record["outcome_close_epoch"] >= gap[1])
               for record in report["modes"]["binary"]["records"])


def test_actual_analysts_indicators_and_confidence_integrate_offline():
    from engine.backtest.capture_confidence import run_confidence_pipeline

    report = run_confidence_pipeline(Dataset(candles(205)), lookback=50)

    binary = report["modes"]["binary"]
    assert binary["status"] == "evaluated"
    assert binary["reference_policy"]["prediction"] == "três analistas determinísticos reais"
    assert binary["calibrated"] is False


def test_input_limit_and_report_format_are_useful_for_no_samples():
    from engine.backtest.capture_confidence import format_pipeline_report, run_confidence_pipeline

    with pytest.raises(ValueError, match="5000"):
        run_confidence_pipeline(Dataset(candles(5001)), prediction_fn=approving_stub)

    report = run_confidence_pipeline(Dataset(candles(50)), prediction_fn=approving_stub)
    assert report["modes"]["binary"]["metrics"]["accuracy"] is None
    assert "não calibrado" in format_pipeline_report(report).lower()


@pytest.fixture
def fast_pipeline(monkeypatch):
    import engine.backtest.capture_confidence as cp
    from engine.models import Regime
    monkeypatch.setattr(cp,'compute_indicators',lambda history: {'ema_20':2.,'ema_50':1.})
    monkeypatch.setattr(cp,'detect_regime',lambda history,indicators: Regime.TREND)
    return cp


def test_review_split_stable_when_future_candidates_disappear(fast_pipeline,monkeypatch):
    cp=fast_pipeline
    source=candles(250)
    first=cp.run_confidence_pipeline(Dataset(source),lookback=50,prediction_fn=approving_stub)['modes']['binary']
    boundary=source[first['split_input_index']].epoch
    def indicators(history):
        if history[-1].epoch >= boundary:
            raise ValueError('synthetic unavailable features')
        return {'ema_20':2.,'ema_50':1.}
    monkeypatch.setattr(cp,'compute_indicators',indicators)
    second=cp.run_confidence_pipeline(Dataset(source),lookback=50,prediction_fn=approving_stub)['modes']['binary']
    assert second['split_input_index']==first['split_input_index']
    assert second['training_stats']==first['training_stats']
    assert second['train']==first['train']
    assert second['metrics']['n'] < first['metrics']['n']


def test_review_unseen_regime_cannot_borrow_weight(fast_pipeline,monkeypatch):
    from engine.models import Regime
    cp=fast_pipeline; source=candles(250)
    boundary=source[190].epoch
    monkeypatch.setattr(cp,'detect_regime',lambda history,indicators: Regime.SIDEWAYS if history[-1].epoch >= boundary else Regime.TREND)
    binary=cp.run_confidence_pipeline(Dataset(source),lookback=50,prediction_fn=approving_stub)['modes']['binary']
    assert set(binary['training_stats'])=={'trend'}
    assert binary['metrics']['skips'] > 0
    assert all(record['regime']=='trend' for record in binary['records'])


def test_review_zero_confidence_does_not_gain_history(fast_pipeline):
    cp=fast_pipeline
    def abstain(candidate,context):
        return [Vote('zero',True,0.,'synthetic abstention')]
    binary=cp.run_confidence_pipeline(Dataset(candles(250)),lookback=50,prediction_fn=abstain)['modes']['binary']
    assert binary['training_stats']['trend']=={}
    assert binary['metrics']['n']==0 and binary['metrics']['brier'] is None
    assert binary['metrics']['skips']==binary['test']['candidates']


def test_review_outcomes_and_decisions_are_close_instants(fast_pipeline):
    cp=fast_pipeline
    binary=cp.run_confidence_pipeline(Dataset(candles(450)),lookback=50,prediction_fn=approving_stub)['modes']['binary']
    assert binary['sample_sufficient'] is True
    assert binary['minimum_test_samples']==100
    for record in binary['records']:
        assert record['outcome_close_epoch']-record['decision_epoch']==60
    assert sum(band['n'] for band in binary['metrics']['per_confidence_bands'].values())==binary['metrics']['n']
    assert binary['metrics']['baseline_brier']==0.
    assert binary['calibrated'] is False


@pytest.mark.parametrize('bad',[True,100.5,None,float('nan')])
def test_review_threshold_type_is_strict(fast_pipeline,bad):
    with pytest.raises(ValueError):
        fast_pipeline.run_confidence_pipeline(Dataset(candles(50)),min_test_samples=bad)


@pytest.mark.parametrize('confidence',[float('nan'),float('inf'),-1.,2.])
def test_review_bad_vote_confidence_rejected(fast_pipeline,confidence):
    with pytest.raises(ValueError):
        fast_pipeline.run_confidence_pipeline(Dataset(candles(60)),lookback=50,prediction_fn=lambda c,x:[Vote('a',True,confidence,'bad')])


def test_review_duplicate_votes_cannot_double_weight(fast_pipeline):
    with pytest.raises(ValueError):
        fast_pipeline.run_confidence_pipeline(Dataset(candles(60)),lookback=50,prediction_fn=lambda c,x:[Vote('a',True,.5,''),Vote('a',False,.5,'')])


def test_review_cli_synthetic_end_to_end(tmp_path):
    import csv,importlib.util,json
    from pathlib import Path
    script=Path(__file__).resolve().parents[1]/'scripts'/'validate_capture.py'
    spec=importlib.util.spec_from_file_location('validate_capture_review',script)
    cli=importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
    source=tmp_path/'capture.csv'; output=tmp_path/'reports'
    rows=candles(105)
    with source.open('w',newline='') as stream:
        writer=csv.writer(stream); writer.writerow(['symbol','granularity_s','epoch','open','high','low','close'])
        writer.writerows((c.symbol,c.granularity_s,c.epoch,c.open,c.high,c.low,c.close) for c in rows)
    before=source.read_bytes()
    from datetime import datetime,timezone
    cutoff=datetime.fromtimestamp(rows[-1].epoch+60,timezone.utc).isoformat()
    assert cli.main(['--input',str(source),'--format','csv','--as-of',cutoff,'--source-kind','synthetic','--out-dir',str(output)])==0
    report=json.loads((output/'report.json').read_text())
    assert report['source']['source_kind']=='synthetic' and report['calibrated'] is False
    assert report['source']['provenance']['closed_count']==105
    assert source.read_bytes()==before
    assert 'Mínimo de teste: 100' in (output/'report.txt').read_text()
    assert not list(output.glob('*.tmp'))
    assert not list(output.glob('.*.tmp'))


@pytest.mark.parametrize('total,eligible,has_score',[(92,29,False),(93,30,True)])
def test_review_exact_training_minimum_is_enforced(fast_pipeline,total,eligible,has_score):
    binary=fast_pipeline.run_confidence_pipeline(Dataset(candles(total)),lookback=50,prediction_fn=approving_stub)['modes']['binary']
    assert binary['training_stats']['trend']['stub'][0]==eligible
    assert (binary['metrics']['n']>0) is has_score


def test_review_zero_confidence_vote_does_not_dilute_scored_vote(fast_pipeline):
    def mixed(candidate,context):
        votes=[Vote('yes',True,.8,'')]
        # Both have training history; agent no stops speaking only in test.
        votes.append(Vote('no',True,.8 if context['candles'][-1].epoch < candles(250)[190].epoch else 0.,''))
        return votes
    binary=fast_pipeline.run_confidence_pipeline(Dataset(candles(250)),lookback=50,prediction_fn=mixed)['modes']['binary']
    assert binary['metrics']['n']>0
    assert all(record['score']==80 for record in binary['records'])
