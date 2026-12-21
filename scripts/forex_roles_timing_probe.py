"""Timing diagnóstico DEMO: onze votos e duas leituras, dados sintéticos."""
import math
from types import SimpleNamespace
from engine.agents.team import build_team
from engine.agents.model_adapter import ModelAdapter
from engine.orchestrator import Orchestrator
from engine.data.ff_calendar import FF_CALENDAR_URL
from scripts.run_factory_llm_timing import _make_candidate, _make_contexts, _make_trusted_scope
from scripts.forex_llm_timing_probe import summarize_latencies
from engine.agents import forex_role_pipeline as pipeline


async def run_roles_probe(client, model, *, cycles, clock):
    if type(cycles) is not int or not 1 <= cycles <= 10 or not callable(clock):
        raise ValueError('invalid probe configuration')
    last = -1.0
    def stamp():
        nonlocal last
        value = clock()
        if type(value) not in (int,float) or not math.isfinite(value) or value < last:
            raise ValueError('invalid probe clock')
        last = value
        return value
    adapter = ModelAdapter(client, provider='probe', deadline_s=25, _clock=stamp)
    team = build_team(adapter, model, profile='forex_v1', directional_enabled=True,
                      numeric_directional_enabled=True, azathoth_directional_enabled=True,
                      memory_enabled=False)
    names = [a.name for a in team]
    times = {name: [] for name in names}
    statuses = {name: {} for name in names}
    vote_counts = dict.fromkeys(names, 0)
    cycle_times, rows = [], []
    original_guard, original_atlas = pipeline.tokei_context, pipeline.atlas_context
    def timed_guard(**kw):
        start = stamp()
        try:return original_guard(**kw)
        finally:times['entry_timer'].append(stamp()-start)
    def timed_atlas(**kw):
        start = stamp()
        try:return original_atlas(**kw)
        finally:times['analyst_context_score'].append(stamp()-start)
    originals = {}
    for agent in team:
        if hasattr(agent, 'analyze_direction'):
            originals[agent.name] = agent.analyze_direction
            async def timed(candidate, context, fn=agent.analyze_direction, name=agent.name):
                start = stamp()
                try:return await fn(candidate, context)
                finally:times[name].append(stamp()-start)
            agent.analyze_direction = timed
    pipeline.tokei_context, pipeline.atlas_context = timed_guard, timed_atlas
    try:
        for index in range(cycles):
            start = stamp()
            now = 1795089600
            event = dict(title='CPI fixture',currency='USD',impact='High',forecast='2',previous='1',
                         sourceURL=FF_CALENDAR_URL,source='forex_factory',epoch=now-1801)
            usd = {'available':True,'label':'PROXY','return':0.01,'as_of_epoch':now,'previous_epoch':now-60}
            inputs = dict(events=[event],as_of_epoch=now,broker_market_open=True,usd_context=usd,max_age_s=120)
            scope = dict(_make_trusted_scope(),decision_id=f'roles-timing-{index}')
            orch = SimpleNamespace(agents=team)
            collected = await Orchestrator.collect_forex_votes(orch,_make_candidate(),trusted_scope=scope,
                eligible_symbols=frozenset(['frxEURUSD']),contexts=_make_contexts(),monotonic=stamp,
                context_roles_enabled=True,context_role_inputs=inputs)
            if collected['block_new_entries']:raise AssertionError('clear fixture blocked')
            per_status = {}
            for name in names:
                # frente 1: entry_timer/contexto votam E tem leitura;
                # o voto conta mesmo com a leitura presente.
                _rec=collected['records'].get(name,{})
                if _rec.get('status') == 'available' and _rec.get('action') in ('CALL', 'PUT'):
                    vote_counts[name] += 1
                if name in collected['role_readings']:
                    reading=collected['role_readings'][name]
                    status='reading_available' if name=='entry_timer' or reading['available'] else 'reading_unavailable'
                    per_status[name]=dict(status=status,reason=reading.get('reason_code',reading.get('reason')))
                else:
                    record=collected['records'].get(name,{})
                    status=record.get('status','missing')
                    per_status[name]=dict(status=status,reason=record.get('reason_code','missing'))
                statuses[name][status]=statuses[name].get(status,0)+1
            cycle_times.append(stamp()-start)
            rows.append(dict(cycle=index+1,status=per_status,directional_records=len(collected['records']),
                             readings=collected['role_readings']))
    finally:
        pipeline.tokei_context, pipeline.atlas_context = original_guard, original_atlas
        for agent in team:
            if agent.name in originals:agent.analyze_direction=originals[agent.name]
    return dict(mode='DEMO',diagnostic_only=True,input_data_synthetic=True,orders=0,
                live_trading=False,participants=11,directional_agents=11,reading_agents=2,
                measured_scope='factory_collection_with_role_readings_not_full_runner_or_feed',
                cycle=summarize_latencies(cycle_times),
                per_agent={name: (summarize_latencies(values) if values else
                                  dict(n=0, p50_s=None, p95_s=None, max_s=None,
                                       reason='no_timing_samples'))
                           for name, values in times.items()},
                vote_counts=vote_counts,status_counts=statuses,records=rows)
