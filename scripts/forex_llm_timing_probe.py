"""Skeleton timing probe for LLM agent latency measurement."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
import asyncio
from dataclasses import dataclass
from typing import Any


@dataclass
class TimingMetrics:
    n: int
    p50_s: float
    p95_s: float
    max_s: float


@dataclass
class TimingReport:
    mode: str
    diagnostic_only: bool
    input_data_synthetic: bool
    cycles: int
    candle_s: float
    per_agent: dict[str, TimingMetrics]
    cycle: TimingMetrics
    collection: TimingMetrics
    policy: TimingMetrics


def summarize_latencies(values: list[float]) -> dict[str, float]:
    if not values:
        raise ValueError("values must be non-empty")
    if len(values) > 10000:
        raise ValueError("values length must be <= 10000")

    for v in values:
        if isinstance(v, bool):
            raise ValueError("values must not contain bool")
        if not isinstance(v, (int, float)):
            raise ValueError("values must be int or float")
        if not (v == v and v != float('inf') and v != float('-inf')):
            raise ValueError("values must be finite")
        if v < 0:
            raise ValueError("values must be >= 0")

    n = len(values)
    sorted_values = sorted(values)

    import math
    p50_idx = math.ceil(0.50 * n) - 1
    p95_idx = math.ceil(0.95 * n) - 1

    return {
        "n": n,
        "p50_s": sorted_values[p50_idx],
        "p95_s": sorted_values[p95_idx],
        "max_s": sorted_values[-1],
    }


def timeout_policy(report: dict[str, Any], candle_s: float) -> dict[str, Any] | None:
    """Evaluate timeout policy from a plain dict report and candle duration."""
    # Validate input is a dict
    if not isinstance(report, dict):
        return None

    # Validate candle_s
    if isinstance(candle_s, bool) or not isinstance(candle_s, (int, float)):
        return None
    if not (candle_s == candle_s and candle_s != float('inf') and candle_s != float('-inf')):
        return None
    if candle_s <= 0:
        return None

    # Validate cycle metrics
    cycle = report.get("cycle")
    if not isinstance(cycle, dict):
        return None
    cycle_p95 = cycle.get("p95_s")
    if isinstance(cycle_p95, bool) or not isinstance(cycle_p95, (int, float)):
        return None
    if not (cycle_p95 == cycle_p95 and cycle_p95 != float('inf') and cycle_p95 != float('-inf')):
        return None
    if cycle_p95 < 0:
        return None

    # Validate per_agent metrics
    per_agent = report.get("per_agent")
    if not isinstance(per_agent, dict):
        return None

    for name, metrics in per_agent.items():
        if not isinstance(metrics, dict):
            return None
        p95 = metrics.get("p95_s")
        if isinstance(p95, bool) or not isinstance(p95, (int, float)):
            return None
        if not (p95 == p95 and p95 != float('inf') and p95 != float('-inf')):
            return None
        if p95 < 0:
            return None

    threshold = 0.6 * candle_s
    cycle_p95_exceeded = cycle_p95 > threshold

    slow_agents = []
    if cycle_p95_exceeded:
        slow_agents = sorted(
            name for name, metrics in per_agent.items()
            if metrics.get("p95_s", 0) > threshold
        )

    status_by_agent = {}
    for name, metrics in per_agent.items():
        p95 = metrics.get("p95_s", 0)
        if cycle_p95_exceeded and p95 > threshold:
            status_by_agent[name] = "unavailable_timeout"
        else:
            status_by_agent[name] = "available"

    aggregate_over_budget = cycle_p95_exceeded and len(slow_agents) == 0

    return {
        "opt_in": True,
        "threshold_s": threshold,
        "cycle_p95_exceeded": cycle_p95_exceeded,
        "slow_agents": slow_agents,
        "status_by_agent": status_by_agent,
        "aggregate_over_budget": aggregate_over_budget,
    }


async def run_probe(
    agent_clients: dict[str, Any],
    model: str,
    *,
    cycles: int,
    candle_s: float,
    collector: Any,
    clock: Any,
) -> dict[str, Any]:
    from scripts.timing_probe_run import run_probe as impl
    return await impl(
        agent_clients, model, cycles=cycles, candle_s=candle_s, collector=collector, clock=clock
    )


def save_report(report: dict[str, Any], path: str | Path) -> None:
    if not isinstance(report, dict):
        raise ValueError("report must be a dict")
    if report.get("mode") != "DEMO":
        raise ValueError("report mode must be DEMO")
    if not report.get("diagnostic_only", False):
        raise ValueError("report must have diagnostic_only=True")
    if report.get("live_trading", False):
        raise ValueError("report must have live_trading=False")
    if not report.get("input_data_synthetic", False):
        raise ValueError("report must have input_data_synthetic=True")

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    data = json.dumps(report, allow_nan=False, ensure_ascii=False, indent=2)

    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        delete=False,
    ) as tmp:
        tmp_path = tmp.name
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())

    try:
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass
        raise

