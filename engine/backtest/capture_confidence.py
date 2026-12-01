"""Avaliação causal e offline da confiança sobre candles capturados.

Isto é uma referência de pesquisa com desfecho OHLC-proxy; não simula
contratos da Deriv, não executa ordens e não atualiza nenhum journal.
"""
from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from engine.agents.analysts import EntryTimerAgent, TechnicalAnalyst, VolatilityAnalyst
from engine.agents.confidence import compute_confidence
from engine.data.market_domain import MarketDomain
from engine.models import Candle, Candidate, Direction, SignalSet, Vote
from engine.signals.indicators import compute_indicators, detect_regime


MAX_INPUT_CANDLES = 5000
MIN_LOOKBACK = 50
MIN_TRAIN_VOTES = 30
PIPELINE_VERSION = "capture-confidence-v1"
_Prediction = Callable[[Candidate, dict[str, Any]], list[Vote]]


@dataclass(frozen=True)
class _Decision:
    epoch: int
    outcome_index: int
    outcome_epoch: int
    votes: list[Vote]
    regime: Any
    won: bool | None
    tied: bool


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "status": "unavailable", "reason": reason, "calibrated": False,
        "calibration_reason": "sem resultados reais de contratos demo verificados",
        "records": [], "training_stats": {}, "metrics": {
            "n": 0, "wins": 0, "losses": 0, "ties": 0, "skips": 0, "gaps": 0,
            "accuracy": None, "brier": None, "baseline_brier": None,
            "per_confidence_bands": {},
        },
    }


def _has_gap(candles: list[Candle], start: int, end: int, granularity_s: int,
             gaps: tuple[tuple[int, int], ...]) -> bool:
    window = candles[start:end + 1]
    if any(right.epoch - left.epoch != granularity_s for left, right in zip(window, window[1:])):
        return True
    first, last = window[0].epoch, window[-1].epoch
    return any(previous < last and following > first for previous, following in gaps)


async def _actual_votes(candidate: Candidate, context: dict[str, Any]) -> list[Vote]:
    return [await agent.analyze(candidate, context) for agent in (
        TechnicalAnalyst(), VolatilityAnalyst(), EntryTimerAgent()
    )]


def _predict(candidate: Candidate, context: dict[str, Any], prediction_fn: _Prediction | None) -> list[Vote]:
    if prediction_fn is not None:
        votes = prediction_fn(candidate, context)
    else:
        votes = asyncio.run(_actual_votes(candidate, context))
    if not isinstance(votes, list) or not all(isinstance(vote, Vote) for vote in votes):
        raise ValueError("prediction_fn deve retornar list[Vote]")
    names = [vote.agent_name for vote in votes]
    if len(set(names)) != len(names):
        raise ValueError("votos duplicados de um agente")
    if any(not math.isfinite(v.confidence) or not 0 <= v.confidence <= 1 for v in votes):
        raise ValueError("confiança do voto inválida")
    return votes


def _make_decisions(dataset: Any, lookback: int, prediction_fn: _Prediction | None) -> tuple[list[_Decision], list[int]]:
    candles = list(dataset.candles)
    gaps = tuple(getattr(dataset, "gaps", ()))
    decisions: list[_Decision] = []
    skipped_gaps = []
    for outcome_index in range(lookback, len(candles)):
        # O candle outcome_index é estritamente o próximo candle e não entra no contexto.
        start = outcome_index - lookback
        if _has_gap(candles, start, outcome_index, dataset.granularity_s, gaps):
            skipped_gaps.append(outcome_index)
            continue
        history = candles[start:outcome_index]
        try:
            indicators = compute_indicators(history)
        except (KeyError, ValueError, ArithmeticError):
            continue
        if not all(math.isfinite(value) for value in indicators.values()):
            continue
        if indicators["ema_20"] == indicators["ema_50"]:
            continue
        direction = Direction.CALL if indicators["ema_20"] > indicators["ema_50"] else Direction.PUT
        regime = detect_regime(history, indicators)
        signal = SignalSet(dataset.symbol, history[-1].epoch, indicators, regime, True, [])
        candidate = Candidate(signal, direction, payout=0.0, duration_s=dataset.granularity_s)
        context = {
            "candles": tuple(history), "indicators": indicators, "regime": regime.value,
            "close": history[-1].close, "symbol": dataset.symbol,
        }
        votes = _predict(candidate, context, prediction_fn)
        outcome = candles[outcome_index]
        tied = outcome.close == outcome.open
        won = None if tied else ((outcome.close > outcome.open) == (direction == Direction.CALL))
        decisions.append(_Decision(history[-1].epoch + dataset.granularity_s, outcome_index, outcome.epoch + dataset.granularity_s, votes, regime, won, tied))
    return decisions, skipped_gaps


def _stats(train: Iterable[_Decision]) -> dict[str, tuple[int, int, float]]:
    counts: dict[str, list[int]] = {}
    for decision in train:
        if decision.won is None:
            continue
        for vote in decision.votes:
            if vote.confidence <= 0:
                continue
            count = counts.setdefault(vote.agent_name, [0, 0])
            count[0] += 1
            count[1] += int(vote.approve == decision.won)
    return {name: (eligible, correct, correct / eligible)
            for name, (eligible, correct) in counts.items()}


def _band(score: int) -> str:
    return f"{score // 10 * 10:02d}-{min(score // 10 * 10 + 9, 100):02d}"


def _metrics(records: list[dict[str, Any]], ties: int, gaps: int, train_winrate: float | None) -> dict[str, Any]:
    wins = sum(record["won"] for record in records)
    n = len(records)
    losses = n - wins
    bands: dict[str, dict[str, Any]] = {}
    for record in records:
        bucket = bands.setdefault(_band(record["score"]), {"n": 0, "wins": 0, "accuracy": None})
        bucket["n"] += 1
        bucket["wins"] += int(record["won"])
    for bucket in bands.values():
        bucket["accuracy"] = bucket["wins"] / bucket["n"] if bucket["n"] else None
    brier = (sum(((record["score"] / 100) - int(record["won"])) ** 2 for record in records) / n) if n else None
    baseline = (sum((train_winrate - int(record["won"])) ** 2 for record in records) / n
                if n and train_winrate is not None else None)
    return {"n": n, "wins": wins, "losses": losses, "ties": ties, "skips": 0,
            "gaps": gaps, "accuracy": wins / n if n else None, "brier": brier,
            "baseline_brier": baseline, "per_confidence_bands": bands}


def run_confidence_pipeline(dataset: Any, *, min_test_samples: int = 100, lookback: int = 100,
                            prediction_fn: _Prediction | None = None) -> dict[str, Any]:
    """Avalia candles em ordem cronológica, sem usar o candle de desfecho na previsão.

    ``prediction_fn`` é uma injeção exclusiva de teste; em produção a função usa os
    três analistas determinísticos reais. O objeto ``dataset`` segue o contrato T96.
    """
    if type(min_test_samples) is not int or min_test_samples < 100:
        raise ValueError("min_test_samples deve ser pelo menos 100")
    if type(lookback) is not int or not MIN_LOOKBACK <= lookback <= MAX_INPUT_CANDLES:
        raise ValueError("lookback deve ser pelo menos 50")
    candles = tuple(dataset.candles)
    if len(candles) > MAX_INPUT_CANDLES:
        raise ValueError("o pipeline aceita no máximo 5000 candles")
    required = ("symbol", "granularity_s", "mode", "source_kind", "excluded_open_count",
                "gaps", "source_sha256", "provenance")
    if any(not hasattr(dataset, name) for name in required):
        raise ValueError("dataset não segue o contrato CandleDataset")
    source = {
        "symbol": dataset.symbol, "granularity_s": dataset.granularity_s, "mode": dataset.mode,
        "source_kind": dataset.source_kind, "source_sha256": dataset.source_sha256,
        "provenance": dataset.provenance, "excluded_open_count": dataset.excluded_open_count,
        "unverified_contract_outcomes": True,
    }
    report: dict[str, Any] = {
        "version": PIPELINE_VERSION, "source": source, "calibrated": False,
        "calibration_reason": "OHLC-proxy não é resultado de contrato demo verificado",
        "assumptions": {"payout": "não modelado", "horizon": "um candle seguinte",
                        "price_model": "sem spread, slippage ou liquidação de contrato"},
        "modes": {},
    }
    if dataset.mode != "binary":
        report["modes"]["binary"] = _unavailable("dataset não está no modo binary")
        return report
    decisions, gap_indices = _make_decisions(dataset, lookback, prediction_fn)
    # Fix the temporal boundary from input positions BEFORE filtering by features,
    # missing history, gaps or outcomes. Future candidate availability cannot move it.
    split_index = lookback + int(max(0, len(candles) - lookback) * 0.70)
    raw_train = [d for d in decisions if d.outcome_index < split_index]
    raw_test = [d for d in decisions if d.outcome_index >= split_index]
    first_test_epoch = candles[split_index].epoch if split_index < len(candles) else None
    train = [item for item in raw_train if item.won is not None and
             (first_test_epoch is None or item.outcome_epoch <= first_test_epoch)]
    purged = sum(item.won is not None for item in raw_train) - len(train)
    regimes = {item.regime.value for item in train}
    stats = {regime: _stats(item for item in train if item.regime.value == regime)
             for regime in sorted(regimes)}
    train_wins = sum(item.won for item in train)
    train_winrate = train_wins / len(train) if train else None
    records: list[dict[str, Any]] = []
    tie_count = sum(item.tied for item in raw_test)
    abstentions = 0
    for item in raw_test:
        if item.won is None:
            continue
        confidence = compute_confidence([v for v in item.votes if v.confidence > 0], stats.get(item.regime.value, {}), item.regime, MarketDomain.BINARY, [])
        # A função compartilhada pode marcar o limiar de 30; aqui os resultados são só proxy.
        if confidence.score == 0:
            abstentions += 1
            continue
        records.append({"decision_epoch": item.epoch, "outcome_close_epoch": item.outcome_epoch,
                        "score": confidence.score, "won": item.won, "regime": item.regime.value, "calibrated": False,
                        "calibration_reason": "OHLC-proxy; não é resultado de contrato demo"})
    metrics = _metrics(records, tie_count, sum(i >= split_index for i in gap_indices), train_winrate)
    metrics["skips"] = abstentions
    bounds = lambda items: None if not items else {"first_decision_epoch": items[0].epoch,
                                                    "last_decision_epoch": items[-1].epoch}
    report["modes"]["binary"] = {
        "status": "evaluated", "calibrated": False,
        "calibration_reason": "OHLC-proxy; resultados reais de contratos demo não foram verificados",
        "sample_sufficient": len(records) >= min_test_samples,
        "training_minimum_per_agent": MIN_TRAIN_VOTES,
        "minimum_test_samples": min_test_samples, "split_input_index": split_index,
        "weight_policy": "train only; frozen independently per regime; zero-confidence votes excluded",
        "training_stats": stats, "train": {"eligible": len(train), "time_bounds": bounds(raw_train),
                                           "gap_windows_excluded": sum(i < split_index for i in gap_indices)},
        "test": {"candidates": len(raw_test), "time_bounds": bounds(raw_test)},
        "purged_train_labels": purged, "records": records, "metrics": metrics,
        "reference_policy": {"lookback": lookback, "prediction": "três analistas determinísticos reais" if prediction_fn is None else "stub de teste injetado",
                             "causal": "somente candles fechados; entrada e desfecho no próximo candle contíguo",
                             "not_a_live_engine": True, "not_a_profitability_backtest": True,
                             "no_measured_trading_advantage": True},
    }
    return report


def format_pipeline_report(report: dict[str, Any]) -> str:
    """Formata um resumo humano em português sem alegar calibração ou vantagem."""
    binary = report["modes"]["binary"]
    metrics = binary["metrics"]
    lines = ["Pipeline de confiança de captura (offline)",
             "Status binário: " + binary["status"],
             "Calibração: não calibrado - resultados OHLC-proxy não são contratos demo verificados.",
             f"Amostras medidas no teste: {metrics['n']}",
             f"Mínimo de teste: {binary.get('minimum_test_samples', 100)}; amostra suficiente: {binary.get('sample_sufficient', False)}",
             f"Vitórias/perdas: {metrics['wins']}/{metrics['losses']}",
             f"Empates excluídos: {metrics['ties']}; lacunas excluídas: {metrics['gaps']}",
             "Brier é diagnóstico do score, não prova de probabilidade calibrada.",
             "Sem spread, slippage, payout ou liquidação de contrato; sem vantagem de trading medida."]
    if metrics["accuracy"] is not None:
        lines.append(f"Acurácia proxy no teste: {metrics['accuracy']:.3f}")
    return "\n".join(lines) + "\n"
