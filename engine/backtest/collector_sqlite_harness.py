"""Bounded read-only candle proxy replay; not a demo contract settlement.

Reuses BacktestRunner OHLC interpolation with explicit proxy labels. Strategy
receives closed past candles only. No output writes, broker/model client or CLI.
"""
from contextlib import closing
import math
from pathlib import Path
import sqlite3
from engine.backtest.payout_map import PAYOUT_PADRAO
from engine.backtest.runner import BacktestRunner
from engine.models import Candle


def replay_collector_sqlite(db, strategy, *, now_epoch, start_epoch, end_epoch):
    if any(type(x) is not int or x < 0 for x in (now_epoch,start_epoch,end_epoch)):
        raise ValueError('integer_UTC_range_required')
    if not start_epoch < end_epoch <= now_epoch:
        raise ValueError('past_replay_range_required')
    path=Path(db)
    if path.is_symlink() or not path.is_file():raise ValueError('regular_collector_db_required')
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as c:
        rows=c.execute('SELECT epoch,open,high,low,close FROM candles '
                       'WHERE symbol=? AND granularity_s=60 AND epoch+60<=? '
                       'ORDER BY epoch DESC LIMIT 513',('R_100',end_epoch)).fetchall()
    if not 64 <= len(rows) <= 512:raise ValueError('replay_requires_64_to_512_closed_candles')
    rows.reverse();candles=[]
    for epoch,op,high,low,close in rows:
        if type(epoch) is not int or epoch<0 or epoch%60:
            raise ValueError('aligned_integer_epoch_required')
        prices=(op,high,low,close)
        if any(type(x) not in (int,float) or not 0<x<=1e100 or not math.isfinite(x) for x in prices):
            raise ValueError('finite_positive_OHLC_required')
        if not low<=min(op,close)<=max(op,close)<=high:raise ValueError('OHLC_envelope')
        if candles and epoch-candles[-1].epoch!=60:raise ValueError('replay_gap_or_duplicate')
        candles.append(Candle('R_100',60,epoch,op,high,low,close))
    runner=BacktestRunner(str(path),delay_ms=500,slippage_pips=0.)
    # The old runner needs a payout argument only to compute a break-even flag.
    # Never export that artificial flag or any monetary output from this harness.
    r=runner._simulate(candles,strategy,start_epoch,end_epoch,PAYOUT_PADRAO,60)
    return dict(schema='omnidayt.collector_candle_proxy.v1',symbol='R_100',
                evidence_kind='candle_interpolation_proxy',candles=len(candles),
                trades=r.trades,directional_hits=r.wins,
                proxy_hit_rate=r.win_rate if r.trades else None,
                ci_low=r.ci_low if r.trades else None,ci_high=r.ci_high if r.trades else None,
                profit=None,payout=None,broker_settlement_verified=False,
                calibrated=False,orders_sent=0,model_calls=0,
                delay_ms=500,slippage_pips=0.,duration_s=60,
                confidence_interval_scope='proxy_direction_only_not_demo_winrate')
