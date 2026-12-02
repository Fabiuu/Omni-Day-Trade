"""Backtest OHLC com atraso de execução e custos simulados."""
from __future__ import annotations

from engine.storage.medidor_estatistica import breakeven

import math
from contextlib import closing
import random
import subprocess
from dataclasses import asdict, dataclass
from typing import Callable

from engine.models import Candle, Direction
from engine.storage.db import connect, log_journal


@dataclass(frozen=True)
class SimResult:
    trades: int
    wins: int
    win_rate: float
    ci_low: float
    ci_high: float
    beats_random: bool
    beats_break_even: bool


class BacktestRunner:
    def __init__(self, db_path: str, delay_ms: int = 500, slippage_pips: float = 1.0) -> None:
        if delay_ms < 0 or slippage_pips < 0:
            raise ValueError("delay_ms e slippage_pips não podem ser negativos")
        self.db_path = db_path
        self.delay_ms = delay_ms
        self.slippage_pips = slippage_pips

    @staticmethod
    def _wilson(wins: int, trades: int) -> tuple[float, float]:
        if trades == 0:
            return 0.0, 0.0
        z = 1.959963984540054
        p = wins / trades
        denom = 1 + z * z / trades
        center = (p + z * z / (2 * trades)) / denom
        margin = z * math.sqrt(p * (1 - p) / trades + z * z / (4 * trades * trades)) / denom
        return max(0.0, center - margin), min(1.0, center + margin)

    @classmethod
    def _result(cls, outcomes: list[bool], beats_random: bool, payout: float) -> SimResult:
        trades = len(outcomes)
        wins = sum(outcomes)
        rate = wins / trades if trades else 0.0
        low, high = cls._wilson(wins, trades)
        return SimResult(trades, wins, rate, low, high, beats_random,
                         rate > breakeven(payout) if trades else False)

    @staticmethod
    def _price_at(candle: Candle, epoch: float) -> float:
        fraction = min(1.0, max(0.0, (epoch - candle.epoch) / candle.granularity_s))
        return candle.open + (candle.close - candle.open) * fraction

    @staticmethod
    def _pip_size(candles: list[Candle]) -> float:
        decimals = max((len(f"{c.close:.10f}".rstrip("0").split(".")[1]) for c in candles), default=0)
        return 10 ** (-max(0, decimals - 1))

    @staticmethod
    def _direction(value) -> str | None:
        if isinstance(value, Direction):
            value = value.value
        value = str(value).upper() if value is not None else ""
        return value if value in {"CALL", "PUT"} else None

    def _load(self, symbol: str, granularity_s: int, start_epoch: int, end_epoch: int) -> list[Candle]:
        with closing(connect(self.db_path)) as conn, conn:
            rows = conn.execute(
                "SELECT epoch, open, high, low, close FROM candles "
                "WHERE symbol=? AND granularity_s=? AND epoch <= ? ORDER BY epoch",
                (symbol, granularity_s, end_epoch + granularity_s + 1),
            ).fetchall()
        return [Candle(symbol, granularity_s, int(r[0]), *map(float, r[1:])) for r in rows]

    @staticmethod
    def _code_version() -> str:
        try:
            return subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True,
                                  text=True, timeout=2).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return "unknown"

    def _record(self, symbol: str, granularity_s: int, start_epoch: int, end_epoch: int,
                payout: float, duration_s: int, result: SimResult, mode: str,
                seed: int | None = None) -> None:
        with closing(connect(self.db_path)) as conn, conn:
            log_journal(conn, "backtest", {
                "symbol": symbol, "granularity_s": granularity_s, "start_epoch": start_epoch,
                "end_epoch": end_epoch, "payout": payout, "duration_s": duration_s,
                "delay_ms": self.delay_ms, "slippage_pips": self.slippage_pips,
                "mode": mode, "seed": seed, "code_version": self._code_version(),
                "result": asdict(result),
            })

    def _simulate(self, candles: list[Candle], strategy: Callable, start_epoch: int, end_epoch: int,
                  payout: float, duration_s: int, rng: random.Random | None = None) -> SimResult:
        if payout < 0 or duration_s <= 0:
            raise ValueError("payout deve ser não negativo e duration_s deve ser positivo")
        pip = self._pip_size(candles)
        slippage = self.slippage_pips * pip
        outcomes: list[bool] = []
        for index, candle in enumerate(candles):
            signal_epoch = candle.epoch + candle.granularity_s
            if not (start_epoch <= signal_epoch <= end_epoch):
                continue
            history = candles[:index + 1]
            direction = (rng.choice(("CALL", "PUT")) if rng is not None
                         else self._direction(strategy(history)))
            if direction is None:
                continue
            entry_epoch = signal_epoch + self.delay_ms / 1000
            exit_epoch = entry_epoch + duration_s
            entry_candle = next((c for c in candles if c.epoch <= entry_epoch < c.epoch + c.granularity_s), None)
            exit_candle = next((c for c in candles if c.epoch <= exit_epoch < c.epoch + c.granularity_s), None)
            if entry_candle is None or exit_candle is None:
                continue
            entry = self._price_at(entry_candle, entry_epoch) + (slippage if direction == "CALL" else -slippage)
            exit_price = self._price_at(exit_candle, exit_epoch)
            outcomes.append(exit_price > entry if direction == "CALL" else exit_price < entry)
        return self._result(outcomes, False, payout)

    def run(self, strategy, symbol: str, granularity_s: int, start_epoch: int,
            end_epoch: int, payout: float, duration_s: int) -> SimResult:
        candles = self._load(symbol, granularity_s, start_epoch, end_epoch)
        result = self._simulate(candles, strategy, start_epoch, end_epoch, payout, duration_s)
        baseline = self._simulate(candles, strategy, start_epoch, end_epoch, payout, duration_s,
                                  random.Random(42))
        result = SimResult(**{**asdict(result), "beats_random": result.win_rate > baseline.win_rate})
        self._record(symbol, granularity_s, start_epoch, end_epoch, payout, duration_s, result, "strategy")
        return result

    def run_random_baseline(self, symbol: str, granularity_s: int, start_epoch: int,
                            end_epoch: int, payout: float, duration_s: int, seed: int = 42) -> SimResult:
        candles = self._load(symbol, granularity_s, start_epoch, end_epoch)
        result = self._simulate(candles, lambda _: None, start_epoch, end_epoch, payout,
                                duration_s, random.Random(seed))
        self._record(symbol, granularity_s, start_epoch, end_epoch, payout, duration_s,
                     result, "random", seed)
        return result

    def run_walk_forward(self, strategy, windows: list[tuple[int, int]]) -> list[SimResult]:
        # Estratégias para walk-forward expõem os mesmos parâmetros do run como atributos.
        symbol = strategy.symbol
        granularity_s = strategy.granularity_s
        payout = strategy.payout
        duration_s = strategy.duration_s
        results = []
        for start_epoch, end_epoch in windows:
            candles = self._load(symbol, granularity_s, start_epoch, end_epoch)
            result = self._simulate(candles, strategy, start_epoch, end_epoch, payout, duration_s)
            self._record(symbol, granularity_s, start_epoch, end_epoch, payout, duration_s,
                         result, "walk_forward")
            results.append(result)
        return results
