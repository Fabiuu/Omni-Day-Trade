"""Backtest offline comparativo entre o debate antigo e o time completo."""
from __future__ import annotations

from contextlib import closing
import argparse
import asyncio
import csv
import json
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path

from engine.agents.debaters import ContraAgent, FavorAgent
from engine.agents.scoreboard import MIN_WEIGHT, Scoreboard
from engine.agents.team import build_team
from engine.backtest.runner import BacktestRunner
from engine.models import Candle, Candidate, Direction, Regime, SignalSet
from engine.signals.filters import break_even_win_rate
from engine.storage.medidor_estatistica import lucro_vitoria
from engine.signals.indicators import compute_indicators, detect_regime
from engine.storage.db import SCHEMA_PATH


@dataclass(frozen=True)
class AgentAccuracy:
    agent_name: str
    eligible: int
    correct: int
    accuracy: float


@dataclass(frozen=True)
class TeamMetrics:
    signals: int
    trades: int
    wins: int
    win_rate: float
    simulated_profit: float


@dataclass(frozen=True)
class ComparisonReport:
    data_source: str
    start_epoch: int
    end_epoch: int
    old_team: TeamMetrics
    full_team: TeamMetrics
    shadow_agents: list[AgentAccuracy]
    pair_metrics: list[tuple[str, int, TeamMetrics, TeamMetrics]] | None = None
    agent_groups: list["GroupedAccuracy"] | None = None
    omitted_pairs: list[tuple[str, int, str]] | None = None


@dataclass(frozen=True)
class GroupedAccuracy:
    agent_name: str
    regime: str
    symbol: str
    eligible: int
    correct: int
    accuracy: float


class TeamComparisonBacktest:
    def __init__(self, db_path: str | None = None, delay_ms: int = 500,
                 slippage_pips: float = 1.0, stake: float = 1.0) -> None:
        if delay_ms < 0 or slippage_pips < 0 or stake <= 0:
            raise ValueError("atraso/slippage não negativos e stake positiva são obrigatórios")
        self.db_path = db_path
        self.delay_ms = delay_ms
        self.slippage_pips = slippage_pips
        self.stake = stake

    @staticmethod
    def load_csv(path: str, symbol: str, granularity_s: int) -> list[Candle]:
        file = Path(path)
        if not file.is_file():
            raise FileNotFoundError(f"CSV local não encontrado: {file}")
        candles = []
        with file.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                field = next((name for name in ("epoch", "time", "timestamp", "open_time_ms") if row.get(name) not in (None, "")), None)
                if field is None:
                    raise ValueError("CSV precisa da coluna epoch, time, timestamp ou open_time_ms")
                raw_epoch = int(row[field])
                epoch = raw_epoch // (1_000_000 if raw_epoch > 100_000_000_000_000 else 1_000 if field == "open_time_ms" or raw_epoch > 100_000_000_000 else 1)
                candles.append(Candle(symbol, granularity_s, epoch,
                                      float(row["open"]), float(row["high"]),
                                      float(row["low"]), float(row["close"])))
        if not candles:
            raise ValueError(f"CSV sem candles: {file}")
        return sorted(candles, key=lambda candle: candle.epoch)

    @staticmethod
    def load_sqlite(path: str, symbol: str, granularity_s: int,
                    start_epoch: int, end_epoch: int) -> list[Candle]:
        file = Path(path)
        if not file.is_file():
            raise FileNotFoundError(f"SQLite local não encontrado: {file}")
        with closing(sqlite3.connect(f"file:{file}?mode=ro", uri=True)) as conn:
            rows = conn.execute(
                "SELECT epoch,open,high,low,close FROM candles WHERE symbol=? AND granularity_s=? "
                "AND epoch<=? ORDER BY epoch", (symbol, granularity_s, end_epoch + granularity_s + 1)
            ).fetchall()
        candles = [Candle(symbol, granularity_s, int(row[0]), *map(float, row[1:])) for row in rows]
        if not any(start_epoch <= c.epoch + granularity_s <= end_epoch for c in candles):
            raise ValueError("período selecionado não contém candles elegíveis")
        return candles

    def _scoreboard_at(self, path: str | None, signal_epoch: int, regime: Regime) -> Scoreboard | None:
        if not path or not Path(path).is_file():
            return None
        source = sqlite3.connect(f"file:{Path(path)}?mode=ro", uri=True)
        source.row_factory = sqlite3.Row
        memory = sqlite3.connect(":memory:")
        memory.row_factory = sqlite3.Row
        try:
            memory.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            # Apenas resultados explicitamente comprovados antes do sinal podem pontuar.
            rows = source.execute("SELECT id,payload FROM journal WHERE kind='result' ORDER BY id").fetchall()
            valid = {}
            for row in rows:
                try:
                    data = json.loads(row["payload"])
                    if data.get("epoch_close") is not None and int(data["epoch_close"]) < signal_epoch:
                        valid[int(data["contract_id"])] = (int(row["id"]), data)
                except (ValueError, TypeError, KeyError, json.JSONDecodeError):
                    continue
            for contract, (_, data) in valid.items():
                memory.execute("INSERT INTO journal(ts,kind,payload) VALUES(0,'result',?)",
                               (json.dumps(data),))
                # Copy only matching vote/decision/order evidence, preserving the
                # shape consumed by Scoreboard.weight.
                evidence = source.execute(
                    """SELECT s.symbol,s.epoch,s.regime,s.indicators,v.agent_name,v.approve,v.confidence,v.rationale,
                              d.direction,d.payout,d.duration_s,d.approved,d.stake,d.reasons,
                              o.contract_id,o.buy_price,o.epoch_open,o.duration_s,o.status
                       FROM orders o JOIN decisions d ON d.id=o.decision_id
                       JOIN signals s ON s.id=d.signal_id JOIN votes v ON v.signal_id=s.id
                       WHERE o.contract_id=? AND o.status IN ('won','lost')""", (contract,)).fetchall()
                for item in evidence:
                    cur = memory.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES(?,?,?,?)",
                                         tuple(item[:4]))
                    sid = cur.lastrowid
                    memory.execute("INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?,?,?,?,?)",
                                   (sid, *item[4:8]))
                    cur = memory.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,?,?,?,?,?,?)",
                                         (sid, *item[8:14]))
                    memory.execute("INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,?,?,?,?,?)",
                                   (cur.lastrowid, *item[14:]))
            memory.commit()
            return Scoreboard(memory)
        finally:
            source.close()

    async def _votes(self, agents, candidate, context):
        votes = []
        for agent in agents:
            context["votes"] = [{"agent": vote.agent_name, "approve": vote.approve,
                                  "confidence": vote.confidence, "rationale": vote.rationale}
                                 for vote in votes]
            votes.append(await agent.analyze(candidate, context))
        return votes

    def run(self, candles, symbol: str, granularity_s: int, start_epoch: int,
            end_epoch: int, payout: float, duration_s: int, client, model: str,
            db_path: str | None = None) -> ComparisonReport:
        candles = sorted(list(candles), key=lambda c: c.epoch)
        if not candles or not any(start_epoch <= c.epoch + granularity_s <= end_epoch for c in candles):
            raise ValueError("período selecionado não contém candles elegíveis")
        if not isinstance(payout, (int, float)) or payout <= 1 or duration_s <= 0:
            raise ValueError("payout TOTAL (>1) e duration_s positivo são obrigatórios")
        path = db_path or self.db_path
        pip = BacktestRunner._pip_size(candles)
        slippage = self.slippage_pips * pip
        old_agents = [FavorAgent(client, model), ContraAgent(client, model)]
        full_agents = build_team(client, model)
        old_trades, old_wins, old_profit = 0, 0, 0.0
        full_trades, full_wins, full_profit = 0, 0, 0.0
        shadow = {agent.name.removeprefix("shadow:"): [0, 0] for agent in full_agents if getattr(agent, "shadow", False)}
        candidates = 0
        for index, candle in enumerate(candles):
            signal_epoch = candle.epoch + granularity_s
            if not start_epoch <= signal_epoch <= end_epoch:
                continue
            proposed_entry = signal_epoch + self.delay_ms / 1000
            if proposed_entry + duration_s > end_epoch:
                continue
            history = candles[:index + 1]
            try:
                indicators = compute_indicators(history)
                regime = detect_regime(history, indicators)
            except (ValueError, KeyError):
                continue
            candidates += 1
            direction = Direction.CALL if indicators.get("macd_hist", 0) >= 0 else Direction.PUT
            signal = SignalSet(symbol, signal_epoch, indicators, regime)
            candidate = Candidate(signal, direction, payout, duration_s)
            context = {"symbol": symbol, "direction": direction.value, "payout": payout,
                       "duration_s": duration_s, "regime": regime.value, "indicators": indicators,
                       "granularity_s": granularity_s, "close": float(candle.close),
                       "returns": [float(history[i].close / history[i-1].close - 1)
                                   for i in range(1, len(history))][-120:], "news_summary": ""}
            old_votes = asyncio.run(self._votes(old_agents, candidate, dict(context)))
            full_votes = asyncio.run(self._votes(full_agents, candidate, dict(context)))
            board = self._scoreboard_at(path, signal_epoch, regime)
            weight = lambda name: board.weight(name, regime) if board else MIN_WEIGHT
            def approved(votes):
                active = [v for v in votes if v.agent_name in {"favor", "contra"}]
                yes = sum(weight(v.agent_name) * v.confidence for v in active if v.approve)
                no = sum(weight(v.agent_name) * v.confidence for v in active if not v.approve)
                historical = 0.0
                if path and Path(path).is_file():
                    try:
                        with closing(sqlite3.connect(f"file:{Path(path)}?mode=ro", uri=True)) as conn:
                            row = conn.execute("SELECT SUM(wins),SUM(samples) FROM stats_regime_hour WHERE symbol=? AND regime=?",
                                               (symbol, regime.value)).fetchone()
                        historical = float(row[0]) / float(row[1]) if row and row[1] else 0.0
                    except sqlite3.Error:
                        pass
                return bool(active and yes > no and historical > break_even_win_rate(payout) + 0.02)
            old_approved, full_approved = approved(old_votes), approved(full_votes)
            # Score sombra contra o mesmo resultado futuro do runner.
            entry_epoch = signal_epoch + self.delay_ms / 1000
            exit_epoch = entry_epoch + duration_s
            entry_candle = next((c for c in candles if c.epoch <= entry_epoch < c.epoch + c.granularity_s), None)
            exit_candle = next((c for c in candles if c.epoch <= exit_epoch < c.epoch + c.granularity_s), None)
            if entry_candle is None or exit_candle is None or exit_epoch > end_epoch:
                continue
            entry = BacktestRunner._price_at(entry_candle, entry_epoch) + (slippage if direction == Direction.CALL else -slippage)
            exit_price = BacktestRunner._price_at(exit_candle, exit_epoch)
            won = exit_price > entry if direction == Direction.CALL else exit_price < entry
            for vote in full_votes:
                name = vote.agent_name.removeprefix("shadow:")
                if name in shadow:
                    shadow[name][0] += 1
                    shadow[name][1] += int(vote.approve == won)
            if old_approved:
                old_trades += 1; old_wins += int(won); old_profit += lucro_vitoria(self.stake, payout) if won else -self.stake
            if full_approved:
                full_trades += 1; full_wins += int(won); full_profit += lucro_vitoria(self.stake, payout) if won else -self.stake
        def metrics(trades, wins, profit):
            return TeamMetrics(candidates, trades, wins, wins / trades if trades else 0.0, profit)
        source = f"candles em memória; filtro {symbol}/{granularity_s}s; intervalo [{start_epoch},{end_epoch}]"
        if path:
            source += f"; pesos/histórico SQLite {path}"
        self._stake, self._payout = self.stake, payout
        return ComparisonReport(source, start_epoch, end_epoch,
                               metrics(old_trades, old_wins, old_profit),
                               metrics(full_trades, full_wins, full_profit),
                               [AgentAccuracy(name, counts[0], counts[1], counts[1] / counts[0] if counts[0] else 0.0)
                                for name, counts in shadow.items()])

    def run_multi(self, start_epoch: int, end_epoch: int, payout: float,
                  duration_s: int, client, model: str, db_path: str | None = None) -> ComparisonReport:
        path = db_path or self.db_path
        if not path:
            raise ValueError("caminho do SQLite é obrigatório")
        file = Path(path)
        if not file.is_file():
            raise FileNotFoundError(f"SQLite local não encontrado: {file}")
        with closing(sqlite3.connect(f"file:{file}?mode=ro", uri=True)) as conn:
            pairs = conn.execute("SELECT DISTINCT symbol,granularity_s FROM candles ORDER BY symbol,granularity_s").fetchall()
        results = []
        omitted = []
        grouped: dict[tuple[str, str, str], list[int]] = {}
        for symbol, granularity in pairs:
            try:
                candles = self.load_sqlite(str(file), symbol, granularity, start_epoch, end_epoch)
            except ValueError as exc:
                omitted.append((symbol, granularity, str(exc)))
                continue
            try:
                result = self.run(candles, symbol, granularity, start_epoch, end_epoch,
                                  payout, duration_s, client, model, str(file))
            except Exception as exc:
                raise RuntimeError(f"falha no par {symbol}/{granularity}s: {exc}") from exc
            if result.old_team.signals == 0:
                omitted.append((symbol, granularity, "candles insuficientes para gerar candidato completo"))
                continue
            results.append((symbol, granularity, result))
            # Recreate eligible shadow observations against the exact causal candles
            # and outcomes used by run, retaining the symbol/regime dimensions.
            agents = build_team(client, model)
            ordered = sorted(candles, key=lambda c: c.epoch)
            pip = BacktestRunner._pip_size(ordered)
            for index, candle in enumerate(ordered):
                signal_epoch = candle.epoch + granularity
                entry_epoch = signal_epoch + self.delay_ms / 1000
                exit_epoch = entry_epoch + duration_s
                if not (start_epoch <= signal_epoch <= end_epoch and exit_epoch <= end_epoch):
                    continue
                history = ordered[:index + 1]
                try:
                    indicators = compute_indicators(history)
                    regime = detect_regime(history, indicators)
                except (ValueError, KeyError):
                    continue
                entry_candle = next((c for c in ordered if c.epoch <= entry_epoch < c.epoch + c.granularity_s), None)
                exit_candle = next((c for c in ordered if c.epoch <= exit_epoch < c.epoch + c.granularity_s), None)
                if entry_candle is None or exit_candle is None:
                    continue
                direction = Direction.CALL if indicators.get("macd_hist", 0) >= 0 else Direction.PUT
                entry = BacktestRunner._price_at(entry_candle, entry_epoch) + (self.slippage_pips * pip if direction == Direction.CALL else -self.slippage_pips * pip)
                exit_price = BacktestRunner._price_at(exit_candle, exit_epoch)
                won = exit_price > entry if direction == Direction.CALL else exit_price < entry
                candidate = Candidate(SignalSet(symbol, signal_epoch, indicators, regime), direction, payout, duration_s)
                context = {"symbol": symbol, "direction": direction.value, "payout": payout,
                           "duration_s": duration_s, "regime": regime.value, "indicators": indicators,
                           "granularity_s": granularity, "close": float(candle.close),
                           "returns": [float(history[i].close / history[i-1].close - 1) for i in range(1, len(history))][-120:], "news_summary": ""}
                votes = asyncio.run(self._votes(agents, candidate, context))
                for vote in votes:
                    normalized = vote.agent_name.removeprefix("shadow:")
                    if not any(getattr(a, "shadow", False) and a.name.removeprefix("shadow:") == normalized for a in agents):
                        continue
                    key = (normalized, regime.value, symbol)
                    counts = grouped.setdefault(key, [0, 0])
                    counts[0] += 1
                    counts[1] += int(vote.approve == won)
        if not results:
            detail = "; ".join(f"{s}/{g}s: {why}" for s, g, why in omitted)
            raise ValueError("nenhum par símbolo/granularidade elegível" + (f" ({detail})" if detail else ""))
        def total(which):
            items = [getattr(report, which) for _, _, report in results]
            candidates = sum(x.signals for x in items); trades = sum(x.trades for x in items); wins = sum(x.wins for x in items)
            return TeamMetrics(candidates, trades, wins, wins / trades if trades else 0.0, sum(x.simulated_profit for x in items))
        groups = [GroupedAccuracy(name, regime, symbol, v[0], v[1], v[1] / v[0] if v[0] else 0.0)
                  for (name, regime, symbol), v in sorted(grouped.items())]
        shadow_totals: dict[str, list[int]] = {}
        for row in groups:
            item = shadow_totals.setdefault(row.agent_name, [0, 0]); item[0] += row.eligible; item[1] += row.correct
        shadows = [AgentAccuracy(name, v[0], v[1], v[1] / v[0] if v[0] else 0.0) for name, v in sorted(shadow_totals.items())]
        start = min(r.start_epoch for _, _, r in results); end = max(r.end_epoch for _, _, r in results)
        return ComparisonReport(f"candles persistidos no SQLite local: {file}", start, end,
            total("old_team"), total("full_team"), shadows,
            [(s, g, r.old_team, r.full_team) for s, g, r in results], groups, omitted)


def _print_report(report: ComparisonReport, stake: float, payout: float) -> None:
    print(f"Origem: {report.data_source}\nPeríodo: {report.start_epoch}–{report.end_epoch}")
    print(f"Stake: {stake:.2f}; payout: {payout:.2%}")
    print("Time | sinais | trades | vitórias | acerto | lucro simulado")
    for name, item in (("Antigo", report.old_team), ("Completo", report.full_team)):
        print(f"{name} | {item.signals} | {item.trades} | {item.wins} | {item.win_rate:.2%} | {item.simulated_profit:.2f}")
    print("Agente sombra | elegíveis | corretos | acurácia")
    for item in report.shadow_agents:
        print(f"{item.agent_name} | {item.eligible} | {item.correct} | {item.accuracy:.2%}")
    if report.pair_metrics is not None:
        print("\nSímbolo | granularidade | time | candidatos | trades | vitórias | acerto | lucro simulado")
        for symbol, granularity, old, full in report.pair_metrics:
            for name, item in (("Antigo", old), ("Completo", full)):
                print(f"{symbol} | {granularity}s | {name} | {item.signals} | {item.trades} | {item.wins} | {item.win_rate:.2%} | {item.simulated_profit:.2f}")
        print("TOTAL GERAL")
        for name, item in (("Antigo", report.old_team), ("Completo", report.full_team)):
            print(f"{name} | {item.signals} candidatos | {item.trades} trades | {item.wins} vitórias | {item.win_rate:.2%} | {item.simulated_profit:.2f}")
        print("\nAgente | regime | símbolo | elegíveis | corretos | acurácia")
        for item in report.agent_groups or []:
            print(f"{item.agent_name} | {item.regime} | {item.symbol} | {item.eligible} | {item.correct} | {item.accuracy:.2%}")
        print("Pares omitidos: " + ("; ".join(f"{s}/{g}s ({why})" for s, g, why in report.omitted_pairs or []) or "nenhum"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Backtest offline comparativo de equipes")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv")
    source.add_argument("--db")
    parser.add_argument("--symbol"); parser.add_argument("--granularity", type=int)
    parser.add_argument("--start", type=int, required=True); parser.add_argument("--end", type=int, required=True)
    parser.add_argument("--payout", type=float, default=1.9); parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--delay-ms", type=int, default=500); parser.add_argument("--slippage-pips", type=float, default=1)
    parser.add_argument("--stake", type=float, default=1); parser.add_argument("--model", default="offline")
    args = parser.parse_args()
    try:
        from engine.agents.llm import FakeLlmClient
        runner = TeamComparisonBacktest(args.db, args.delay_ms, args.slippage_pips, args.stake)
        if args.csv:
            if not args.symbol or not args.granularity:
                parser.error("--csv exige --symbol e --granularity")
            candles = TeamComparisonBacktest.load_csv(args.csv, args.symbol, args.granularity)
            report = runner.run(candles, args.symbol, args.granularity, args.start, args.end,
                                args.payout, args.duration, FakeLlmClient(), args.model)
            report = replace(report, data_source=f"CSV local {args.csv}; símbolo={args.symbol}; granularidade={args.granularity}s")
        elif args.symbol and args.granularity:
            candles = TeamComparisonBacktest.load_sqlite(args.db, args.symbol, args.granularity, args.start, args.end)
            report = runner.run(candles, args.symbol, args.granularity, args.start, args.end,
                                args.payout, args.duration, FakeLlmClient(), args.model, args.db)
            report = replace(report, data_source=f"SQLite local {args.db}; símbolo={args.symbol}; granularidade={args.granularity}s")
        else:
            report = runner.run_multi(args.start, args.end, args.payout, args.duration,
                                      FakeLlmClient(), args.model, args.db)
        _print_report(report, args.stake, args.payout)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(2, f"Erro: {exc}\n")


if __name__ == "__main__":
    main()
