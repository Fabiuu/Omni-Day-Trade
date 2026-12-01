#!/usr/bin/env python3
"""CLI runner for factory LLM timing probe (diagnostic only)."""
from __future__ import annotations
import argparse, asyncio, subprocess, time
from datetime import datetime, timezone
from pathlib import Path
import httpx
from scripts.forex_factory_timing_probe import run_factory_probe
from scripts.forex_llm_timing_probe import save_report

PROXY_URL = "http://127.0.0.1:8082/v1/chat/completions"
MODEL = "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"
SCOPE = "actual_factory_11_9directional_2legacy_synthetic"

class ProxyLlmClient:
    def __init__(self, client: httpx.AsyncClient, auth_token: str):
        self._client, self._auth, self._inflight = client, auth_token, {}
    async def complete(self, system: str, user: str, model: str) -> str:
        key = f"{model}\0{system}\0{user}"
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.create_task(self._call_once(system, user, model))
            self._inflight[key] = task
            task.add_done_callback(lambda t, k=key: self._inflight.pop(k, None))
        return await task
    async def _call_once(self, system: str, user: str, model: str) -> str:
        payload = {"model": MODEL, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                   "reasoning_effort": "none", "max_tokens": 256, "temperature": 0, "stream": False}
        headers = {"Authorization": f"Bearer {self._auth}", "Content-Type": "application/json"}
        resp = await self._client.post(PROXY_URL, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        try: return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError): raise ValueError("unexpected proxy response")

def _make_candidate():
    from engine.models import Candidate, Direction, SignalSet
    return Candidate(signal=SignalSet(symbol="frxEURUSD", epoch=1700000000, indicators={}),
                     direction=Direction.CALL, payout=0.9, duration_s=900)

def _make_contexts():
    indicators = {"ema_20": 1.1, "ema_50": 1.0, "macd_hist": 0.01, "adx_14": 30.0, "rsi_14": 55.0, "atr_14": 0.001}
    returns = [0.001] * 30
    return {
        "favor": {"indicators": dict(indicators), "close": 1.1, "regime": "normal", "forex_news_packet": ["syntheticfixture"]},
        "contra": {"indicators": dict(indicators), "close": 1.1, "regime": "normal", "forex_news_packet": ["syntheticfixture"]},
        "analyst_technical": {"indicators": dict(indicators), "close": 1.1, "regime": "normal"},
        "analyst_volatility": {"indicators": dict(indicators), "close": 1.1, "regime": "normal"},
        "analyst_news": {"forex_news_packet": ["syntheticfixture"], "specialist_votes": []},
        "entry_timer": {"indicators": dict(indicators), "close": 1.1, "regime": "normal"},
        "timemachine": {"returns": list(returns), "duration_s": 900, "granularity_s": 60, "gross_payout": 1.9},
        "analyst_context_score": {"indicators": dict(indicators), "close": 1.1, "regime": "normal"},
        "synthesis": {"synthesis_vote": {"agent": "synthesis", "status": "available", "action": "CALL", "confidence": 0.9, "rationale": "fixture"}},
        "multiround_debate": {"indicators": dict(indicators), "specialist_votes": []},
        "risk_debate": {"indicators": dict(indicators), "specialist_votes": []},
    }

def _make_trusted_scope():
    return {"broker": "deriv", "asset_class": "forex", "product": "options", "contract_family": "rise_fall",
            "environment": "demo", "symbol": "frxEURUSD", "duration_s": 900, "decision_id": "d1",
            "signal_id": "s1", "horizon_id": "h1", "evidence_asof_ms": 1000,
            "weight_version": "w1", "config_version": "c1", "memory_version": "m1"}

async def synthetic_collector():
    collected_data = _make_contexts()
    return {"synthetic": True, "candidate": _make_candidate(),
            "contexts": {k: dict(v) for k, v in collected_data.items()},
            "trusted_scope": dict(_make_trusted_scope())}

async def main_async(cycles: int, candle_s: int, output: Path) -> None:
    result = subprocess.run(["fcc-codex", "--print-proxy-auth-token"], capture_output=True, check=True, text=True)
    auth_token = result.stdout.strip()
    async with httpx.AsyncClient(timeout=30.0) as client:
        proxy_client = ProxyLlmClient(client, auth_token)
        report = await run_factory_probe(proxy_client, MODEL, cycles=cycles, candle_s=candle_s,
                                         collector=synthetic_collector, clock=time.monotonic)

    assert report["factory_agents"] == 11
    assert report["ia_agents"] == 6
    assert report["numeric_agents"] == 5
    assert report["missing_directional_agents"] == ["entry_timer", "analyst_context_score"]
    assert report["live_trading"] is False

    report.update(scope=SCOPE, model=MODEL, thinking_off_requested=True,
                  utc_time=datetime.now(timezone.utc).isoformat())
    save_report(report, output)

    print(f"scope={SCOPE} model={MODEL} cycles={cycles} candle_s={candle_s}")
    for role, m in report["per_agent"].items():
        print(f"  {role}: n={m['n']} p50={m['p50_s']:.3f}s p95={m['p95_s']:.3f}s")
    c = report["cycle"]; print(f"  cycle: n={c['n']} p50={c['p50_s']:.3f}s p95={c['p95_s']:.3f}s")
    col = report["collection"]; print(f"  collection: n={col['n']} p50={col['p50_s']:.3f}s p95={col['p95_s']:.3f}s")
    for role, counts in report["status_counts"].items():
        print(f"  {role}_status: {counts}")
    if p := report.get("policy"):
        print(f"policy: cycle_p95_exceeded={p['cycle_p95_exceeded']} threshold={p['threshold_s']:.1f}s")

def main() -> None:
    parser = argparse.ArgumentParser(description="Factory LLM timing probe (diagnostic only)")
    parser.add_argument("--cycles", type=int, default=3, choices=range(1, 4))
    parser.add_argument("--candle-s", type=int, default=900)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(main_async(**vars(parser.parse_args())))

if __name__ == "__main__": main()
