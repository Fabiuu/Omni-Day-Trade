#!/usr/bin/env python3
"""CLI runner for synthetic two-role LLM timing microbenchmark."""
from __future__ import annotations
import argparse, asyncio, subprocess, time
from datetime import datetime, timezone
from pathlib import Path
import httpx
from scripts.timing_probe_run import run_probe
from scripts.forex_llm_timing_probe import save_report

PROXY_URL = "http://127.0.0.1:8082/v1/chat/completions"
MODEL = "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"
SCOPE = "synthetic_two_role_microbenchmark_not_full_team11"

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

async def synthetic_collector() -> dict: return {"synthetic": True, "candles_fake": [100, 101, 100]}

async def main_async(cycles: int, candle_s: int, output: Path) -> None:
    result = subprocess.run(["fcc-codex", "--print-proxy-auth-token"], capture_output=True, check=True, text=True)
    auth_token = result.stdout.strip()
    async with httpx.AsyncClient(timeout=30.0) as client:
        proxy_client = ProxyLlmClient(client, auth_token)
        report = await run_probe(agent_clients={"voter": proxy_client, "synthesis": proxy_client},
            model=MODEL, cycles=cycles, candle_s=float(candle_s), collector=synthetic_collector, clock=time.monotonic)
    report.update(scope=SCOPE, model=MODEL, thinking_off_requested=True, utc_time=datetime.now(timezone.utc).isoformat())
    save_report(report, output)
    print(f"scope={SCOPE} model={MODEL} cycles={cycles} candle_s={candle_s}")
    print(f"cycle_p50={report['cycle']['p50_s']:.3f}s p95={report['cycle']['p95_s']:.3f}s")
    for role in ("voter", "synthesis", "collection"):
        m = report["per_agent"][role]; print(f"  {role}: n={m['n']} p50={m['p50_s']:.3f}s p95={m['p95_s']:.3f}s")
    for role, counts in report["statuscounts"].items(): print(f"  {role}_status: {counts}")
    if p := report.get("policy"): print(f"policy: cycle_p95_exceeded={p['cycle_p95_exceeded']} threshold={p['threshold_s']:.1f}s")

def main() -> None:
    parser = argparse.ArgumentParser(description="Synthetic two-role LLM timing microbenchmark")
    parser.add_argument("--cycles", type=int, default=10, choices=range(1, 11))
    parser.add_argument("--candle-s", type=int, default=60)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(main_async(**vars(parser.parse_args())))

if __name__ == "__main__": main()
