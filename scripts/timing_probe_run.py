"""
Synthetic DEMO-only latency probe for Omni Day Trade.

This module provides a skeleton for measuring end-to-end latency
in the trading pipeline. It is strictly for demo/account-virtual use.
"""

import asyncio
import json
import math
import time
from collections import Counter
from typing import Any


async def run_probe(agent_clients, model, *, cycles, candle_s, collector, clock):
    """
    Run a synthetic latency probe for DEMO diagnostic purposes.

    Args:
        agent_clients: Dict with 'synthesis' key and >=1 voter keys.
                       Each value is an LlmClient instance.
        model: Model identifier string (non-empty, <= 200 chars).
        cycles: Number of probe cycles (int 1..10).
        candle_s: Candle interval in seconds (finite float >= 2).
        collector: Async callable returning dict with synthetic=True.
        clock: Callable returning finite non-decreasing timestamps.

    Returns:
        Dict with mode, diagnostic_only, input_data_synthetic, live_trading,
        cycles, candle_s, per_agent/collection/cycle metrics, records,
        statuscounts, provenance from adapter.stats, policy from timeout_policy.
    """
    # Import inside function as required
    from scripts.forex_llm_timing_probe import summarize_latencies, timeout_policy
    from engine.agents.model_adapter import ModelAdapter
    from engine.agents.llm import parse_directional_json

    # ---------- Argument validation ----------
    if not isinstance(cycles, int) or isinstance(cycles, bool) or not (1 <= cycles <= 10):
        raise ValueError("cycles must be int in 1..10")

    if isinstance(candle_s, bool) or not isinstance(candle_s, (int, float)):
        raise ValueError("candle_s must be finite number >= 2")
    if not (candle_s == candle_s and candle_s != float('inf') and candle_s != float('-inf')):
        raise ValueError("candle_s must be finite")
    if candle_s < 2:
        raise ValueError("candle_s must be >= 2")

    if not callable(collector):
        raise ValueError("collector must be callable")
    if not callable(clock):
        raise ValueError("clock must be callable")

    if not isinstance(agent_clients, dict):
        raise ValueError("agent_clients must be dict")
    if "synthesis" not in agent_clients:
        raise ValueError("agent_clients must contain 'synthesis' key")
    voter_roles = [k for k in agent_clients.keys() if k != "synthesis"]
    if len(voter_roles) < 1:
        raise ValueError("agent_clients must have at least 1 voter role")
    all_roles = ["synthesis"] + voter_roles
    if len(all_roles) > 10:
        raise ValueError("at most 10 roles allowed")

    for role in all_roles:
        if not isinstance(role, str) or not role or len(role) > 64:
            raise ValueError(f"role '{role}' must be non-empty string <= 64 chars")
        if not hasattr(agent_clients[role], 'complete') or not callable(getattr(agent_clients[role], 'complete')):
            raise ValueError(f"agent_clients['{role}'] must have async complete method")

    if not isinstance(model, str) or not model or len(model) > 200:
        raise ValueError("model must be non-empty string <= 200 chars")

    # Validate clock is finite and non-decreasing
    clock_vals = [clock() for _ in range(3)]
    for v in clock_vals:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError("clock must return finite number")
        if not (v == v and v != float('inf') and v != float('-inf')):
            raise ValueError("clock must return finite number")
    if not (clock_vals[0] <= clock_vals[1] <= clock_vals[2]):
        raise ValueError("clock must be non-decreasing")

    # ---------- Setup ----------
    deadline_s = min(25.0, 0.6 * candle_s)
    adapters = {
        role: ModelAdapter(agent_clients[role], provider=f"probe-{role}", deadline_s=deadline_s, _clock=clock)
        for role in all_roles
    }

    # Storage for metrics
    collection_latencies = []
    cycle_latencies = []
    per_agent_latencies = {role: [] for role in all_roles}
    per_agent_status = {role: Counter() for role in (["collection"] + all_roles)}
    records = []  # list of dicts per cycle with votes and synthesis
    provenance = {role: [] for role in all_roles}  # raw adapter stats per cycle

    # ---------- Probe cycles ----------
    for cycle_idx in range(1, cycles + 1):
        cycle_start = clock()

        # ---- Collection phase ----
        collect_start = clock()
        try:
            collected = await collector()
        except Exception:
            collection_latencies.append(clock() - collect_start)
            per_agent_status["collection"]["error"] += 1
            # Still need to record cycle timing
            cycle_latencies.append(clock() - cycle_start)
            continue

        if not isinstance(collected, dict) or collected.get("synthetic") is not True:
            collection_latencies.append(clock() - collect_start)
            per_agent_status["collection"]["invalid"] += 1
            cycle_latencies.append(clock() - cycle_start)
            continue

        # Validate collector output size
        try:
            serialized = json.dumps(collected, separators=(",", ":"), ensure_ascii=False)
            if len(serialized) > 4000:
                collection_latencies.append(clock() - collect_start)
                per_agent_status["collection"]["oversize"] += 1
                cycle_latencies.append(clock() - cycle_start)
                continue
        except Exception:
            collection_latencies.append(clock() - collect_start)
            per_agent_status["collection"]["serialization_error"] += 1
            cycle_latencies.append(clock() - cycle_start)
            continue

        collection_latencies.append(clock() - collect_start)
        per_agent_status["collection"]["ok"] += 1

        # Build prompts for voters
        system_prompt = "You are a trading agent. Respond ONLY with valid JSON: {\"direction\": \"CALL\"|\"PUT\", \"confidence\": 0..1, \"rationale\": \"...\"}. No extra text."
        user_prompt = f"Market data: {serialized}\nCycle: {cycle_idx}/{cycles}\nProvide your directional vote."

        # ---- Concurrent voter phase ----
        voter_tasks = []
        for role in voter_roles:
            # Unique nonce per role/cycle/run to avoid dedup
            nonce = f"probe-{role}-c{cycle_idx}-r{cycle_idx}"
            user_with_nonce = f"{user_prompt}\n[nonce: {nonce}]"
            task = asyncio.create_task(_call_voter(adapters[role], system_prompt, user_with_nonce, model, role, cycle_idx, per_agent_latencies, per_agent_status, provenance))
            voter_tasks.append((role, task))

        votes = {}
        for role, task in voter_tasks:
            result = await task
            if result is not None:
                votes[role] = result

        # ---- Sequential synthesis phase ----
        if votes:
            # Synthesis receives only validated votes
            votes_json = json.dumps(votes, separators=(",", ":"), ensure_ascii=False)
            synth_system = "You are the synthesis agent. Given validated votes, produce final direction. Respond ONLY with valid JSON: {\"direction\": \"CALL\"|\"PUT\", \"confidence\": 0..1, \"rationale\": \"...\"}. No extra text."
            synth_user = f"Validated votes: {votes_json}\nCycle: {cycle_idx}/{cycles}\nProvide synthesis."

            synth_start = clock()
            synth_result = await _call_voter(adapters['synthesis'], synth_system, f'{synth_user}\n[nonce: probe-synthesis-c{cycle_idx}]', model, 'synthesis', cycle_idx, per_agent_latencies, per_agent_status, provenance)
            records.append({
                "cycle": cycle_idx,
                "votes": votes,
                "synthesis": synth_result,
            })
        else:
            # No valid votes, record empty synthesis
            per_agent_status["synthesis"]["no_votes"] += 1
            provenance["synthesis"].append(adapters["synthesis"].stats())
            records.append({
                "cycle": cycle_idx,
                "votes": {},
                "synthesis": None,
            })

        cycle_latencies.append(clock() - cycle_start)

    # ---------- Build metrics ----------
    def to_metrics(latencies: list[float]) -> dict:
        if not latencies:
            return {"n": 0, "p50_s": 0.0, "p95_s": 0.0, "max_s": 0.0}
        s = summarize_latencies(latencies)
        return {"n": s["n"], "p50_s": s["p50_s"], "p95_s": s["p95_s"], "max_s": s["max_s"]}

    per_agent_metrics = {role: to_metrics(per_agent_latencies[role]) for role in all_roles}
    per_agent_metrics["collection"] = to_metrics(collection_latencies)

    # Status counts
    status_counts = {role: dict(per_agent_status[role]) for role in all_roles}
    status_counts["collection"] = dict(per_agent_status["collection"])

    # Provenance from adapter.stats (cumulative)
    provenance_summary = {role: adapters[role].stats() for role in all_roles}

    # Policy evaluation
    report_for_policy = {
        "per_agent": per_agent_metrics,
        "cycle": to_metrics(cycle_latencies),
    }
    policy = timeout_policy(report_for_policy, candle_s)

    return {
        "mode": "DEMO",
        "diagnostic_only": True,
        "input_data_synthetic": True,
        "live_trading": False,
        "cycles": cycles,
        "candle_s": float(candle_s),
        "per_agent": per_agent_metrics,
        "collection": to_metrics(collection_latencies),
        "cycle": to_metrics(cycle_latencies),
        "records": records,
        "statuscounts": status_counts,
        "provenance": provenance_summary,
        "policy": policy,
    }


async def _call_voter(adapter, system, user, model, role, cycle_idx, per_agent_latencies, per_agent_status, provenance):
    """Call a single voter, parse and validate directional JSON."""
    from engine.agents.llm import parse_directional_json
    start = adapter._clock()  # Use adapter's clock (injected)
    try:
        raw = await adapter.complete(system, user, model)
    except Exception as e:
        latency = adapter._clock() - start
        per_agent_latencies[role].append(latency)

        # Classify error type for status count (sanitized, no exception text)
        err_type = type(e).__name__
        if "Timeout" in err_type:
            per_agent_status[role]["timeout"] += 1
        elif "Unavailable" in err_type:
            per_agent_status[role]["unavailable"] += 1
        elif "JSON" in err_type or "ValueError" in err_type:
            per_agent_status[role]["invalid_json"] += 1
        else:
            per_agent_status[role]["error"] += 1
        provenance[role].append(adapter.stats())
        return None
    else:
        latency = adapter._clock() - start
        per_agent_latencies[role].append(latency)

        try:
            parsed = parse_directional_json(raw)
        except Exception:
            # parse_directional_json raises ValueError on invalid JSON/schema
            per_agent_status[role]["invalid_json"] += 1
            provenance[role].append(adapter.stats())
            return None

        per_agent_status[role]["ok"] += 1
        provenance[role].append(adapter.stats())
        return parsed
