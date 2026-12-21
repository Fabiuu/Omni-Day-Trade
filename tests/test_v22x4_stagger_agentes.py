# v22x4 (decisão registrada, fonte): arranques escalonados dos
# especialistas LLM na coleta paralela (stagger_specialists_s) para
# nao estourar o TPM da rota free (429 de tokens no DRY 02:33).
# Ordem, quorum e limiares INTOCAVES; default None = legado
# byte-identico (sem sleep algum).
import asyncio
import time

import scripts.aceite_1_live_demo as runner
from engine.agents.synthesis import _FOREX_SPECIALISTS
from engine.orchestrator import _COLLECT_PARALLEL_IDS, Orchestrator
from tests.test_v21_ciclo import _contexts, _scope_for, _team


def _wrap_recorder(team, rec):
    for agent in team:
        name = agent.name
        orig = getattr(agent, 'analyze_direction', None)
        if orig is None:
            continue

        def _make(n, o):
            async def _wrapped(candidate, ctx):
                rec.append((n, time.monotonic()))
                return await o(candidate, ctx)
            return _wrapped
        agent.analyze_direction = _make(name, orig)


def _collect(team, ctx, stagger):
    orch = Orchestrator(conn=None, agents=team)
    return asyncio.run(orch.collect_forex_votes(
        None, trusted_scope=_scope_for('frxEURUSD'),
        eligible_symbols=frozenset(['frxEURUSD']), contexts=ctx,
        monotonic=time.monotonic, extra_symbols=None,
        parallel_specialists=True, parallel_concurrency=6,
        stagger_specialists_s=stagger))


_PAR = [n for n in _FOREX_SPECIALISTS if n in _COLLECT_PARALLEL_IDS]


def test_stagger_sleeps_em_progressao_exata():
    # Deterministico: com stagger=0.05 cada especialista paralelo
    # arranca i*0.05s depois do inicio da fase (i = indice na ordem
    # dos especialistas), e TODOS os registros saem completos.
    import engine.orchestrator as orch_mod
    delays = []
    real_sleep = asyncio.sleep

    async def _fake_sleep(d):
        delays.append(d)
        await real_sleep(0)
    orch_mod.asyncio.sleep = _fake_sleep
    try:
        client, team = _team()
        runner._wrap_agent_analyze(team)
        ctx = _contexts(team, 'frxEURUSD', news_packet=True)
        collected = _collect(team, ctx, 0.05)
    finally:
        orch_mod.asyncio.sleep = real_sleep
    # frente 1: stagger so nos 3 LLM paralelos (news/debates)
    assert delays == [0.05, 0.10]
    avail = [e.id for e in collected['envelope'].agents
             if e.status == 'available']
    assert len(avail) >= 7


def test_stagger_arranques_reais_espalhados():
    # Relogio real: o spread dos arranques dos especialistas paralelos
    # cobre a faixa do stagger (tolerancia p/ jitter de agendamento).
    stagger = 0.08
    rec = []
    client, team = _team()
    runner._wrap_agent_analyze(team)
    _wrap_recorder(team, rec)
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    collected = _collect(team, ctx, stagger)
    starts = [t for n, t in rec if n in _COLLECT_PARALLEL_IDS]
    assert len(starts) == len(_PAR)
    assert starts == sorted(starts) or all(
        b >= a - 0.02 for a, b in zip(starts, starts[1:]))
    assert starts[-1] - starts[0] >= 2 * stagger * 0.6  # frente 1
    avail = [e.id for e in collected['envelope'].agents
             if e.status == 'available']
    assert len(avail) >= 7


def test_default_sem_stagger_nao_dorme():
    # Legado byte-identico: stagger None/0 nao chama asyncio.sleep.
    import engine.orchestrator as orch_mod
    calls = []
    real_sleep = asyncio.sleep

    async def _fake_sleep(d):
        calls.append(d)
        await real_sleep(0)
    orch_mod.asyncio.sleep = _fake_sleep
    try:
        for stagger in (None, 0):
            client, team = _team()
            runner._wrap_agent_analyze(team)
            ctx = _contexts(team, 'frxEURUSD', news_packet=True)
            collected = _collect(team, ctx, stagger)
            avail = [e.id for e in collected['envelope'].agents
                     if e.status == 'available']
            assert len(avail) >= 7
    finally:
        orch_mod.asyncio.sleep = real_sleep
    assert calls == []
