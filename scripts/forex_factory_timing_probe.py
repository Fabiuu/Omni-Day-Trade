"""Factory timing probe for forex directional agents (diagnostic only)."""
from __future__ import annotations

import math
from types import SimpleNamespace


async def run_factory_probe(client, model, *, cycles, candle_s, collector, clock):
    """Diagnostic factory probe for forex directional agent timing.

    Args:
        client: LlmClient-like with complete() method.
        model: Model identifier string (bounded, non-empty).
        cycles: Number of probe cycles (int 1..10).
        candle_s: Candle duration in seconds (finite int/float >= 2).
        collector: Async callable returning dict with synthetic=True, candidate,
            contexts (dict), trusted_scope (dict).
        clock: Callable returning finite non-decreasing monotonic time.

    Returns:
        Plain dict with timing, status, and configuration diagnostics.
    """
    # ---- input validation (fail closed) ----
    if not isinstance(cycles, int) or isinstance(cycles, bool) or not (1 <= cycles <= 10):
        raise ValueError("cycles must be int 1..10")
    if not isinstance(candle_s, (int, float)) or isinstance(candle_s, bool) or not math.isfinite(candle_s) or candle_s < 2:
        raise ValueError("candle_s must be finite int/float >= 2")
    if not isinstance(model, str) or not model or len(model) > 200:
        raise ValueError("model must be non-empty string <= 200")
    if client is None or not callable(getattr(client, "complete", None)):
        raise ValueError("client must have callable complete()")
    if not callable(collector):
        raise ValueError("collector must be callable")
    if not callable(clock):
        raise ValueError("clock must be callable")

    # ---- checked_clock wrapper for monotonicity (moved before adapter) ----
    last_mono = -1.0
    def checked_clock():
        nonlocal last_mono
        now = clock()
        if not math.isfinite(now) or now < last_mono:
            raise RuntimeError("injected clock not finite/non-decreasing")
        last_mono = now
        return now

    # ---- imports inside function ----
    from engine.agents.model_adapter import ModelAdapter
    from engine.agents.team import build_team
    from engine.orchestrator import Orchestrator
    from engine.agents.directional_contract import AGENT_IDS
    from scripts.forex_llm_timing_probe import summarize_latencies, timeout_policy

    # ---- factory setup ----
    deadline_s = min(25.0, 0.6 * candle_s)
    adapter = ModelAdapter(client, provider="probe", deadline_s=deadline_s, _clock=checked_clock)
    team = build_team(adapter, model, profile="forex_v1", directional_enabled=True,
                      numeric_directional_enabled=True, azathoth_directional_enabled=True, memory_enabled=False)
    if len(team) != 11 or {a.name for a in team} != set(AGENT_IDS):
        raise ValueError("factory must produce exactly 11 agents matching AGENT_IDS")

    # ---- orchestrator bound to inert namespace ----
    inert = SimpleNamespace(agents=team)
    bound_collect = Orchestrator.collect_forex_votes.__get__(inert, Orchestrator)

    # ---- legacy numeric agents (no analyze_direction) ----
    legacy_numeric = {"entry_timer", "analyst_context_score"}

    # ---- per-cycle accumulation ----
    per_agent_latencies = {aid: [] for aid in AGENT_IDS}
    per_agent_status = {aid: {} for aid in AGENT_IDS}
    reason_counts = {aid: {} for aid in AGENT_IDS}
    cycle_summaries = []
    cycle_id = 0

    for _ in range(cycles):
        cycle_id += 1
        cycle_start = checked_clock()

        # ---- collector (caller-owned fixtures) ----
        try:
            collected = await collector()
        except Exception:
            collection_latency = checked_clock() - cycle_start
            total_latency = collection_latency
            cycle_summaries.append({"cycle_id": f"timing-{cycle_id}", "collection_latency_s": round(collection_latency, 6),
                "directional_latency_s": 0.0, "legacy_latency_s": 0.0, "total_latency_s": round(total_latency, 6),
                "collector_failed": True})
            for aid in AGENT_IDS:
                per_agent_status[aid]["collector_error"] = per_agent_status[aid].get("collector_error", 0) + 1
            continue

        if not isinstance(collected, dict) or collected.get("synthetic") is not True:
            collection_latency = checked_clock() - cycle_start
            total_latency = collection_latency
            cycle_summaries.append({"cycle_id": f"timing-{cycle_id}", "collection_latency_s": round(collection_latency, 6),
                "directional_latency_s": 0.0, "legacy_latency_s": 0.0, "total_latency_s": round(total_latency, 6),
                "collector_invalid": True})
            for aid in AGENT_IDS:
                per_agent_status[aid]["collector_invalid"] = per_agent_status[aid].get("collector_invalid", 0) + 1
            continue

        collection_end = checked_clock()
        collection_latency = collection_end - cycle_start

        candidate = collected["candidate"]
        contexts = {k: dict(v) for k, v in collected["contexts"].items()}
        trusted_scope = dict(collected["trusted_scope"])
        trusted_scope["decision_id"] = f"timing-{cycle_id}"

        # ---- wrap analyze_direction for timing ----
        original_methods = {}
        for agent in team:
            if hasattr(agent, "analyze_direction"):
                original_methods[agent.name] = agent.analyze_direction
                async def timed_analyze(cand, ctx, _name=agent.name, _fn=agent.analyze_direction):
                    t0 = checked_clock()
                    try:
                        return await _fn(cand, ctx)
                    finally:
                        dur = checked_clock() - t0
                        per_agent_latencies[_name].append(dur)
                agent.analyze_direction = timed_analyze

        # ---- directional collection (9 agents) ----
        directional_start = checked_clock()
        try:
            result = await bound_collect(candidate, trusted_scope=trusted_scope,
                eligible_symbols=frozenset({"frxEURUSD"}), contexts=contexts, monotonic=checked_clock)
        except Exception:
            for aid in AGENT_IDS:
                if aid not in legacy_numeric:
                    per_agent_status[aid]["error"] = per_agent_status[aid].get("error", 0) + 1
            raise
        directional_end = checked_clock()
        directional_latency = directional_end - directional_start

        # ---- restore original methods ----
        for agent in team:
            if agent.name in original_methods:
                agent.analyze_direction = original_methods[agent.name]

        # ---- record statuses from result ----
        records = result.get("records", {})
        for aid in AGENT_IDS:
            if aid in legacy_numeric:
                continue
            rec = records.get(aid, {})
            status = rec.get("status", "missing")
            per_agent_status[aid][status] = per_agent_status[aid].get(status, 0) + 1
            reason = rec.get("reason_code", "missing")
            reason_counts[aid][reason] = reason_counts[aid].get(reason, 0) + 1

        # ---- legacy numeric agents (2 agents) ----
        legacy_start = checked_clock()
        for leg in legacy_numeric:
            agent = next((a for a in team if a.name == leg), None)
            if agent and hasattr(agent, "analyze"):
                t0 = checked_clock()
                try:
                    inner = agent.inner if hasattr(agent, "inner") else agent
                    await inner.analyze(candidate, contexts.get(leg, {}))
                    dur = checked_clock() - t0
                    per_agent_latencies[leg].append(dur)
                    per_agent_status[leg]["legacy_numeric_only"] = per_agent_status[leg].get("legacy_numeric_only", 0) + 1
                except Exception:
                    per_agent_status[leg]["error"] = per_agent_status[leg].get("error", 0) + 1
                    raise
        legacy_end = checked_clock()
        legacy_latency = legacy_end - legacy_start

        total_latency = checked_clock() - cycle_start
        cycle_summaries.append({"cycle_id": f"timing-{cycle_id}",
            "collection_latency_s": round(collection_latency, 6), "directional_latency_s": round(directional_latency, 6),
            "legacy_latency_s": round(legacy_latency, 6), "total_latency_s": round(total_latency, 6),
            "collector_failed": False, "collector_invalid": False})

    # ---- per-agent latency summaries (handle empty samples) ----
    def safe_summarize(values):
        if not values:
            return {"n": 0, "p50_s": 0.0, "p95_s": 0.0, "max_s": 0.0}
        return summarize_latencies(values)

    per_agent = {}
    for aid in AGENT_IDS:
        s = safe_summarize(per_agent_latencies[aid])
        per_agent[aid] = {"n": s["n"], "p50_s": s["p50_s"], "p95_s": s["p95_s"], "max_s": s["max_s"]}

    # ---- status counts ----
    status_counts = {aid: dict(per_agent_status[aid]) for aid in AGENT_IDS}

    # ---- timeout policy ----
    cycle_metrics = summarize_latencies([c['total_latency_s'] for c in cycle_summaries])
    collection_metrics = summarize_latencies([c['collection_latency_s'] for c in cycle_summaries])
    policy_result = timeout_policy({'cycle': cycle_metrics, 'per_agent': per_agent}, candle_s)

    # ---- final report ----
    return {"mode": "DEMO", "diagnostic_only": True, "input_data_synthetic": True, "live_trading": False,
        "orders": 0, "full_directional_cycle_complete": False, "missing_directional_agents": ["entry_timer", "analyst_context_score"],
        "factory_agents": 11, "ia_agents": 6, "numeric_agents": 5, "legacy_numeric_agents": 2,
        "provenance": {"cycles_requested": cycles, "cycles_completed": len(cycle_summaries),
            "candle_s": candle_s, "model": model},
        "per_agent": per_agent, "cycle": cycle_metrics,
        "collection": collection_metrics,
        "records": cycle_summaries, "status_counts": status_counts,
        "policy": policy_result, "cycle_metrics": cycle_metrics, "collection_metrics": collection_metrics,
        "reason_counts": {aid: dict(reason_counts[aid]) for aid in AGENT_IDS}}
