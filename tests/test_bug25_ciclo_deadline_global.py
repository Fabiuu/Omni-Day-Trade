"""Bug 25: ciclo de 105s com deadline de 40s (bug 24).

Causas provadas no codigo: deadline so cobria a coleta a partir da
ancora tardia; prep/candle fetch sequencial fora do teto; ondas de
votacao em serie somando tetos de 40s; wait_for esperando agente que
ignora cancelamento; candle por poll de snapshot. Correcao:
profiling com timestamps por
etapa, cancelamento duro (agente/evidencia/cotacao), candle fetch
antes/em paralelo, onda unica com concorrencia+rate, reserva
paralela por ranking com timeout, candle por evento do feed
assinado e deadline global de 40s que cancela e decide.

Fixtures locais; nada toca rede, keyring, Deriv ou conta REAL.
"""
import asyncio
import json
import pathlib
import time

import pytest

import scripts.aceite_1_live_demo as runner
from engine.application.borda_fases import (
    executar_em_fases, reservar_em_fases)
from engine.application.ciclo_deadline import (
    ProfilerEtapas, aguardar_com_deadline_duro, onda_unica)
from engine.application.coleta_paralela_borda import (
    CONCORRENCIA_VOTACAO_BORDA, RATE_ARRANQUE_VOTACAO_S)
from engine.orchestrator import Orchestrator
from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team
from scripts.replay_ciclo40s import main as replay_main, resumo


def test_profiler_timestamps_etapa_e_deadline():
    relogio = {'mono': 100.0, 'utc': 1000.0}
    prof = ProfilerEtapas(
        deadline_mono=140.0, clock=lambda: relogio['mono'],
        utc=lambda: relogio['utc'])
    prof.abre('prep')
    relogio['mono'] += 5.0
    relogio['utc'] += 5.0
    prof.fecha('prep')
    prof.abre('coleta')
    relogio['mono'] += 36.0
    relogio['utc'] += 36.0
    prof.fecha('coleta', status='timeout')
    snap = prof.snapshot()
    assert snap['etapas']['prep']['duracao_s'] == 5.0
    assert snap['etapas']['prep']['inicio_utc'] == 1000.0
    assert snap['etapas']['coleta']['fim_utc'] == 1041.0
    assert snap['etapas']['coleta']['status'] == 'timeout'
    assert snap['deadline_s'] == 40.0
    assert snap['deadline_estourado'] is True
    assert prof.duracoes() == {'prep_s': 5.0, 'coleta_s': 36.0}


@pytest.mark.asyncio
async def test_cancelamento_duro_abandona_quem_ignora():
    async def teimoso():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            # Shield/retry: ignora o cancelamento (era o 105s).
            await asyncio.sleep(30)
        return 'tarde'

    t0 = time.monotonic()
    with pytest.raises(TimeoutError):
        await aguardar_com_deadline_duro(
            teimoso(), timeout_s=0.1, graca_s=0.05)
    assert time.monotonic() - t0 < 1.0


@pytest.mark.asyncio
async def test_onda_unica_deadline_global_decide_com_quem_fechou():
    inicios = []

    async def fn(item):
        inicios.append((item, time.monotonic()))
        await asyncio.sleep(0.05 if item < 3 else 30)
        return item * 10

    t0 = time.monotonic()
    out = await onda_unica(
        list(range(10)), fn, concorrencia=3, rate_intervalo_s=0.02,
        deadline_mono=t0 + 0.35, graca_s=0.05)
    assert time.monotonic() - t0 < 1.5
    assert list(out) == list(range(10))  # ordem do ranking
    assert [out[i][0] for i in range(3)] == ['ok'] * 3
    assert all(out[i][0] == 'timeout' for i in range(3, 10))
    # Rate: arranques espacados, nunca rajada de 10 de uma vez.
    tempos = sorted(t for _i, t in inicios)
    assert tempos[-1] - tempos[0] >= 0.04


@pytest.mark.asyncio
async def test_onda_unica_erro_isolado_e_duplicado_uma_vez():
    async def fn(item):
        if item == 'b':
            raise RuntimeError('falha')
        return item.upper()

    out = await onda_unica(['a', 'b', 'a', 'c'], fn, concorrencia=2)
    assert list(out) == ['a', 'b', 'c']
    assert out['a'] == ('ok', 'A')
    assert out['b'][0] == 'erro'
    assert out['c'] == ('ok', 'C')


def _scope():
    return dict(broker='deriv', asset_class='forex', product='options',
                contract_family='rise_fall', environment='demo',
                symbol='frxEURUSD', duration_s=900, decision_id='d1',
                signal_id='s1', horizon_id='h0',
                evidence_asof_ms=1795400000000, weight_version='fixed1',
                config_version='c1', memory_version='off')


@pytest.mark.asyncio
async def test_agente_teimoso_vira_abstain_no_deadline():
    team = build_team(FakeLlmClient(
        '{"direction":"CALL","confidence":0.7,"rationale":"fixture"}'),
        'fake', profile='forex_v1', directional_enabled=True,
        numeric_directional_enabled=True)
    for agente in team:
        agente.memory_enabled = False

        async def _teimoso(candidate, ctx):
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                await asyncio.sleep(30)
        agente.analyze_direction = _teimoso
    orch = Orchestrator(agents=team)
    fases = {}
    t0 = time.monotonic()
    col = await orch.collect_forex_votes(
        None, trusted_scope=_scope(),
        eligible_symbols=frozenset({'frxEURUSD'}),
        contexts={a.name: {} for a in team},
        parallel_specialists=True, parallel_concurrency=8,
        parallel_favor_contra=True, phase_timing=fases,
        agent_timeout_s=5.0, phase_deadline_mono=t0 + 0.32,
        phase_budget_s={'especialistas': 0.14, 'sintese': 0.09,
                        'favor_contra': 0.09},
        phase_gate_disponivel=True)
    # Sem cancelamento duro isto levaria 30s+ por fase.
    assert time.monotonic() - t0 < 3.0
    assert col['records']
    assert all(r['reason_code'] == 'collect_timeout'
               for r in col['records'].values())
    # Profiling por agente presente.
    assert any(k.startswith('agente_') and k.endswith('_motivo')
               for k in fases)


@pytest.mark.asyncio
async def test_reserva_paralela_ranking_timeout_nao_prende():
    ev = []
    entry = time.time() + 0.4

    async def aplicar(r, fase):
        i = fase['idx']
        f = fase['fases']
        f.a0_antes_s = 0.35
        f.a1_antes_s = 0.05

        async def quote():
            ev.append(('a0_ini', i, time.monotonic()))
            await asyncio.sleep(30 if i == 0 else 0.02)
            ev.append(('a0_fim', i, time.monotonic()))
            return dict(handle=i, recebido_mono=time.monotonic())

        def reserva(cot):
            ev.append(('a1', i, time.monotonic()))
            f.registra(i, did=100 + i)
            return dict(ok=True)

        st = await reservar_em_fases(
            f, i, quote=quote, gate=lambda: None,
            exposicao=lambda: (True, None), reserva=reserva)
        if st[0] == 'timeout':
            f.registra(i, bloqueio='quote_timeout')
            return
        assert st[0] == 'ok'
        await f.b_inicio(i)
        ev.append(('b', i, time.monotonic()))
        f.marca_despachada(i)
        f.b_fim(i)

    t0 = time.monotonic()
    out = await executar_em_fases(
        [dict(), dict(), dict()], gate=lambda: None, aplicar=aplicar,
        utc=time.time, sleep=asyncio.sleep, entry_s=entry,
        fechar_pendentes=lambda f: None,
        a0_paralelo=True, quote_timeout_s=0.15)
    assert time.monotonic() - t0 < 2.0
    # Cotacoes dispararam em paralelo (sem esperar a vez).
    inicios = [t for nome, _i, t in ev if nome == 'a0_ini']
    assert max(inicios) - min(inicios) < 0.1
    # Timeout so no contrato lento; os demais reservam/despacham em
    # ordem de ranking.
    assert [i for nome, i, _t in ev if nome == 'a1'] == [1, 2]
    assert [i for nome, i, _t in ev if nome == 'b'] == [1, 2]
    assert out['bloqueadas'] == [
        {'reserva': {}, 'motivo': 'quote_timeout'}]


@pytest.mark.asyncio
async def test_candle_evento_ultimo_fechado_feed():
    from datetime import datetime, timezone
    from engine.data.forex_public_feed import ForexPublicFeed

    feed = ForexPublicFeed('frxEURUSD', history_count=100)
    assert feed.ultimo_candle_fechado() is None
    assert await feed.aguarda_candle_fechado(
        1795400000, timeout_s=0.05) is None
    # Ingest real de candles (resposta do refresh pos-fechamento).
    base = 1795400000 - 1795400000 % 60
    rows = [dict(epoch=base - 120 + 60 * i, open=1.1, high=1.2,
                 low=1.0, close=1.15) for i in range(3)]
    feed.requests()
    resp = dict(msg_type='candles', req_id=1, candles=rows,
                echo_req=dict(ticks_history='frxEURUSD', count=100,
                              end='latest', style='candles',
                              granularity=60, req_id=1))
    recebido = datetime.fromtimestamp(base + 5, timezone.utc)
    feed.ingest_candles(resp, recebido)
    ult = feed.ultimo_candle_fechado()
    assert ult is not None
    assert ult[0] == base  # close do ultimo fechado (epoch+60)
    assert ult[1] == base + 5  # rx utc real
    assert ult[2] is not None  # rx mono
    ev = await feed.aguarda_candle_fechado(base, timeout_s=0.05)
    assert ev == ult
    snap = feed.snapshot(base + 5, time.monotonic())
    assert snap['ultimo_fechado_epoch'] == base


def test_replay_pipeline_historico_etapas_p50_p95_max():
    linhas = [
        {'timing_etapas_s': {'coleta_s': 10.0, 'ciclo_total_s': 12.0,
                             'prep_contextos_s': 2.0,
                             'especialistas_s': 6.0}},
        {'timing_etapas_s': {'coleta_s': 20.0, 'ciclo_total_s': 105.0,
                             'prep_contextos_s': 70.0,
                             'especialistas_s': 6.0}},
        {'profiling_etapas': {'etapas': {
            'onda_votacao': {'duracao_s': 39.0}},
            'decorrido_s': 39.5}},
    ]
    out = resumo(linhas)
    assert out['ciclo']['max_s'] == 105.0
    assert out['ciclo']['acima_limite'] == 1
    assert out['meta_zero_acima'] is False
    assert out['aprovado'] is False
    assert out['etapas']['prep_contextos_s']['max_s'] == 70.0
    assert out['etapas']['prep_contextos_s']['p95_s'] == 70.0
    assert out['etapas']['onda_votacao_s']['p95_s'] == 39.0
    assert out['etapa_gargalo'] == 'prep_contextos_s'


def test_replay_multiplos_arquivos_meta_zero(tmp_path, capsys):
    a = tmp_path / 'a.jsonl'
    b = tmp_path / 'b.jsonl'
    a.write_text(json.dumps(
        {'timing_etapas_s': {'ciclo_total_s': 30.0}}) + '\n')
    b.write_text(json.dumps(
        {'timing_etapas_s': {'ciclo_total_s': 38.0}}) + '\n')
    assert replay_main([str(a), str(b)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out['ciclo']['n'] == 2
    assert out['meta_zero_acima'] is True


def test_runner_fiacao_bug25():
    src = pathlib.Path(runner.__file__).read_text(encoding='utf-8')
    # Onda unica: sem cap de tamanho de onda.
    assert '_teto_onda = min(_restam' not in src
    assert 'RATE_ARRANQUE_VOTACAO_S' in src
    assert CONCORRENCIA_VOTACAO_BORDA == 13
    assert RATE_ARRANQUE_VOTACAO_S > 0
    # Corte 40s: fase sem fatia pro budget nao abre no runner
    # (registra sem quorum; voto parcial nunca finge quorum).
    assert 'phase_gate_disponivel=True' not in src
    # Candle por evento, prep paralelo, deadline global, reserva.
    assert 'aguarda_candle_fechado' in src
    assert 'prep_contexto_paralelo_s' in src
    assert "gate_reason='deadline_global_ciclo'" in src
    assert 'a0_paralelo=True' in src
    assert 'evidencia_timeout_s=EVIDENCIA_TIMEOUT_S' in src
    assert 'profiling_etapas' in src
    assert runner.DEADLINE_CICLO_S == 40.0


@pytest.mark.asyncio
async def test_filha_deadline_marcada_para_relogio_injetavel():
    # Harness com relogio de cenario: o sleep da filha do deadline/
    # onda e espera do ciclo e precisa avancar o relogio injetado;
    # sem marca o cenario trava ate o teto em segundos reais.
    from engine.application.ciclo_deadline import filha_deadline_ativa
    assert filha_deadline_ativa() is False
    vistos = []

    async def filha():
        vistos.append(filha_deadline_ativa())
        return 1

    assert await aguardar_com_deadline_duro(
        filha(), timeout_s=5) == 1
    out = await onda_unica(['a'], lambda _i: filha(), concorrencia=1)
    assert out['a'] == ('ok', 1)
    assert vistos == [True, True]
    assert filha_deadline_ativa() is False
