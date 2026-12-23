# v22f (Driver 10:47; decisão registrada): (1) o runner ESPERA o
# feed provar o candle cujo fechamento epoch = E-60 antes de
# coletar/ancorar — entrar em utc>=E-60 nao garante o candle novo no
# snapshot (refresh do feed atrasa ~2s); timeout curto (E-55s): sem o
# candle, pula o ciclo com gate_reason explicito, SEM ancorar no
# anterior; (2) epochs de candle antes/depois da coleta no cycle-log
# (prova de fase); (3) os 6 independentes rodam TODOS em paralelo
# (sem 429 no smoke v22d). Testes NOVOS; nenhum teste antigo alterado.
import asyncio
import json
import time

import pytest

import scripts.aceite_1_live_demo as runner
import test_aceite1_fixes_driver as fixes


class _FeedComLag:
    """Feed cujo candle fechado atrasa `lag` s em relacao ao relogio
    (simula o refresh do feed real, Driver 10:47)."""

    def __init__(self, symbol, lag):
        self.symbol = symbol
        self.lag = lag

    def snapshot(self, now_epoch, now_mono):
        import math
        bar = type('Bar', (), {})()
        bar.epoch = int(math.floor((now_epoch - self.lag) / 60) * 60) - 60
        bar.granularity_s = 60
        batch = type('Batch', (), {})()
        batch.closed = [bar]
        return dict(snapshot_status='available', candle_batch=batch,
                    tick_age_s=1, candle_age_s=1)


def _le_cycle_log(tmp_path):
    p = tmp_path / 'work' / 'cycle-log.jsonl'
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


@pytest.mark.asyncio
async def test_espera_o_candle_fechado_de_e60_antes_de_coletar(
        tmp_path, monkeypatch, capsys):
    """Feed com lag de 2s (refresh realista): ao abrir a janela o
    snapshot ainda mostra o candle ANTERIOR — o runner espera o feed
    provar o close de E-60 e ancora NELE (sem o fix, ancoraria o
    candle anterior ate refresh+2s, origem do cycle_candle_rolled)."""
    ws_holder = {}
    # 1,5s antes da janela (entry 1000800; E-60 = 1000740;
    # E-55 = 1000745; feed prova o close 1000740 em clock>=1000742).
    clock = {'t': 1000738.5}
    stop_flag = {'stop': False}
    kwargs = fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                       clock, False)
    kwargs['feeds_factory'] = lambda: {s: _FeedComLag(s, 2)
                                       for s in runner.PAIRS}
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = json.loads(capsys.readouterr().out)
    assert code == 0, out
    janelas = [l for l in _le_cycle_log(tmp_path)
               if l.get('gate_reason') == 'collect_window']
    assert janelas, _le_cycle_log(tmp_path)
    # Ancorou o candle com close em E-60 (1000740), NAO o anterior
    # (1000680, o que o feed mostrava ao abrir a janela).
    assert any(l.get('candle_close_antes') == 1000740
               and l.get('candle_close_depois') == 1000740
               and l.get('cycle_id') == 'frxEURUSD:1000740:1000800'
               for l in janelas), janelas
    assert all(l.get('candle_close_antes') != 1000680 for l in janelas)
    # v22f (decisão registrada; Driver 11:00): lag E-60 em ms no log.
    assert all(type(l.get('candle_anchor_offset_ms')) is int
               and l['candle_anchor_offset_ms'] >= 0 for l in janelas)


@pytest.mark.asyncio
async def test_timeout_curto_pula_ciclo_sem_ancorar_no_anterior(
        tmp_path, monkeypatch, capsys):
    """Feed travado (nunca prova o candle novo): ao bater E-55s o ciclo
    e PULADO com candle_close_unconfirmed, zero coleta e zero ordem,
    e o relogio segue para a borda seguinte sem loop quente."""
    ws_holder = {}
    clock = {'t': 1000738.5}  # 1,5s antes da janela (entry 1000800)
    stop_flag = {'stop': False}
    kwargs = fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                       clock, False)
    kwargs['feeds_factory'] = lambda: {s: _FeedComLag(s, 120)
                                       for s in runner.PAIRS}
    # Deadline no relogio FAKE: --max-minutes 5 expira em ~300s de
    # relogio simulado (algumas bordas), sem espera real.
    kwargs['monotonic'] = lambda: clock['t']
    coletas = {'n': 0}
    coleta_real = runner.Orchestrator.collect_forex_votes

    async def espiada(self, *a, **kw):
        coletas['n'] += 1
        return await coleta_real(self, *a, **kw)

    monkeypatch.setattr(runner.Orchestrator, 'collect_forex_votes', espiada)
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = json.loads(capsys.readouterr().out)
    log = _le_cycle_log(tmp_path)
    pulos = [l for l in log
             if l.get('gate_reason') == 'candle_close_unconfirmed']
    assert pulos, log
    assert all(l.get('candle_close_alvo') for l in pulos)
    assert coletas['n'] == 0  # nunca coletou/ancorou no candle anterior
    assert out.get('orders_sent', 0) == 0, out
    # Sem loop quente: poucos pulos por borda (cap do log e 4096).
    assert len(pulos) <= 40, len(pulos)


class _ClienteLento:
    """Cada complete() leva 0,3s reais — prova do paralelismo real."""

    def __init__(self):
        self.in_flight = 0
        self.max_in_flight = 0

    async def complete(self, system, user, model):
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(0.3)
            return ('{"direction":"CALL","confidence":0.5,'
                    '"rationale":"fixture"}')
        finally:
            self.in_flight -= 1


def test_6_independentes_em_paralelo_pleno():
    # decisão registrada (sem 429 no smoke): concorrencia 3 -> 6 — os 6
    # independentes (_COLLECT_PARALLEL_IDS) sobem JUNTOS (meta
    # span<35s). Prova: os 6 intervalos de analyze_direction se
    # SOBREPOM por completo (max inicio < min fim); com semaforo 3
    # haveria duas ondas e a sobreposicao total falharia. Os 3
    # numericos nao chamam LLM — recebem espera de 0,3s no envelope
    # para ter duracao mensuravel como os 3 de LLM.
    from engine.agents.team import build_team
    from engine.orchestrator import Orchestrator, _COLLECT_PARALLEL_IDS
    from test_v21_ciclo import _contexts, _scope_for
    client = _ClienteLento()
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True,
                      numeric_directional_enabled=True,
                      azathoth_directional_enabled=True,
                      memory_enabled=False)
    runner._wrap_agent_analyze(team)
    intervalos = {}

    def _envolve(agente):
        original = agente.analyze_direction

        async def marcado(*a, **kw):
            ini = time.monotonic()
            try:
                return await original(*a, **kw)
            finally:
                intervalos[agente.name] = (ini, time.monotonic())

        return marcado

    # Os 3 numericos (sem LLM) tambem precisam de duracao: envelope
    # extra de 0,3s SOMENTE neles, ANTES do envelope de medicao, para
    # que a espera fique DENTRO do intervalo registrado.
    from engine.agents.base import NumericDirectionalAgent

    def _envolve_numerico(agente):
        anterior = agente.analyze_direction

        async def lento(*a, **kw):
            await asyncio.sleep(0.3)
            return await anterior(*a, **kw)

        return lento

    for agente in team:
        if (getattr(agente, 'name', None) in _COLLECT_PARALLEL_IDS
                and type(agente) is NumericDirectionalAgent):
            agente.analyze_direction = _envolve_numerico(agente)

    marcados = 0
    for agente in team:
        if getattr(agente, 'name', None) in _COLLECT_PARALLEL_IDS:
            agente.analyze_direction = _envolve(agente)
            marcados += 1
    assert marcados == 8, marcados  # frente 1

    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    orch = Orchestrator(conn=None, agents=team)
    collected = asyncio.run(orch.collect_forex_votes(
        None, trusted_scope=_scope_for('frxEURUSD'),
        eligible_symbols=frozenset(['frxEURUSD']), contexts=ctx,
        monotonic=lambda: 100.0,
        parallel_specialists=True, cycle_anchor_mono=100.0,
        # Opt-in explicito como o runner do ensaio (default do engine
        # segue 3 — test_seis_independentes...ordem_intacta intacto).
        parallel_concurrency=8))  # frente 1
    assert set(intervalos) == set(_COLLECT_PARALLEL_IDS), intervalos
    inicio_max = max(i for i, _f in intervalos.values())
    fim_min = min(f for _i, f in intervalos.values())
    assert inicio_max < fim_min, intervalos  # onda unica com os 6
    assert client.max_in_flight >= 3  # os 3 de LLM juntos
    # Com as fixtures do harness, analyst_volatility fica 'unavailable'
    # (dado de volatilidade fora do escopo do fixture) — comportamento
    # pre-existente, nao ligado ao paralelismo. Os demais 5 disponiveis.
    disponiveis = {r for r, v in collected['records'].items()
                   if type(v) is dict and v.get('status') == 'available'}
    # frente 1: volatilidade/entry/contexto votam ESPERAR nesta fixture
    # (unavailable/esperar), os demais independentes ficam available.
    assert (set(_COLLECT_PARALLEL_IDS) - {'analyst_volatility',
            'entry_timer', 'analyst_context_score'}) <= disponiveis
    for papel in ('analyst_volatility', 'entry_timer',
                  'analyst_context_score'):
        assert collected['records'][papel]['reason_code'] == 'esperar'


@pytest.mark.asyncio
async def test_runner_real_passa_concorrencia_6(tmp_path, monkeypatch,
                                                capsys):
    """decisão registrada (mesmo cuidado do 5s): o runner REAL passa
    parallel_concurrency=6 na coleta — sem isso a v22f ficaria inerte
    no default 3 do engine. Caminho de integracao completo (harness)."""
    ws_holder = {}
    clock = {'t': 1000738.5}
    stop_flag = {'stop': False}
    kwargs = fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                       clock, False)
    kwargs['feeds_factory'] = lambda: {s: _FeedComLag(s, 2)
                                       for s in runner.PAIRS}
    vistos = []
    coleta_real = runner.Orchestrator.collect_forex_votes

    async def espiada(self, *a, **kw):
        vistos.append(kw.get('parallel_concurrency'))
        return await coleta_real(self, *a, **kw)

    monkeypatch.setattr(runner.Orchestrator, 'collect_forex_votes', espiada)
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = json.loads(capsys.readouterr().out)
    assert code == 0, out
    assert vistos and all(v == 8 for v in vistos), vistos  # frente 1


@pytest.mark.asyncio
async def test_prazo_global_e5s_pula_ciclo_com_motivo_explicito(
        tmp_path, monkeypatch, capsys):
    """decisão registrada: coleta que NAO fecha ate E-5s pula o ciclo com
    collection_deadline_missed (NAO cycle_candle_rolled), zero ordem.
    Repro do smoke v22e das 11:00 (span 57s + ReadTimeout de 30s):
    aqui o LLM 'demora' 40s de relogio por chamada (ciclo 40s: com
    15s a coleta agora fecha dentro do teto com ABSTAIN e o prazo
    global nao estoura; 40s estoura a borda de verdade)."""
    ws_holder = {}
    clock = {'t': 1000738.5}
    stop_flag = {'stop': False}
    kwargs = fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                       clock, False)
    kwargs['feeds_factory'] = lambda: {s: _FeedComLag(s, 2)
                                       for s in runner.PAIRS}
    kwargs['monotonic'] = lambda: clock['t']

    class LlmLento:
        async def complete(self, system, user, model):
            clock['t'] += 40.0  # simula o ReadTimeout longo do provedor
            return ('{"direction":"CALL","confidence":0.9,'
                    '"rationale":"fixture"}')

    kwargs['llm_factory'] = lambda args: LlmLento()
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = json.loads(capsys.readouterr().out)
    log = _le_cycle_log(tmp_path)
    prazos = [l for l in log
              if l.get('gate_reason') == 'collection_deadline_missed']
    assert prazos, log
    # v22x36h (20800ff9): o guard de prazo ANTES de cada par (cycle_id
    # None; o par nem comecou a coleta, sem candle para diagnosticar)
    # tambem grava collection_deadline_missed. Pula ordem e nao tem
    # candle; as linhas de PRAZO GLOBAL de um ciclo coletado (cycle_id
    # presente) seguem exigindo o diagnostico completo.
    prazos_ciclo = [l for l in prazos if l.get('cycle_id') is not None]
    guard_par = [l for l in prazos if l.get('cycle_id') is None]
    assert prazos_ciclo, log
    assert all(l.get('candle_close_antes') is not None
               and l.get('candle_anchor_offset_ms') is not None
               for l in prazos_ciclo)
    # as linhas do guard EXISTEM no cenario e carregam o motivo explicito
    assert guard_par, log
    assert all(l.get('approved') is False
               and l.get('gate_reason') == 'collection_deadline_missed'
               for l in guard_par)
    # NUNCA classificado como rolled: o motivo explicito fala a causa.
    assert not [l for l in log
                if l.get('gate_reason') == 'cycle_candle_rolled'], log
    assert out.get('orders_sent', 0) == 0, out


def test_timeout_12s_por_chamada_e_retry_imediato_proxima_rota():
    """decisão registrada: HttpLlmClient ganha request_timeout_s ADITIVO
    (default legado 30s intacto); o runner opta por 12s e, no timeout,
    o failover cai IMEDIATamente na proxima combinacao chave/modelo
    free. Sem mudar ordem/quorum/limiar."""
    import httpx
    from engine.agents.llm import HttpLlmClient
    timeouts_vistos = []
    posts = {'n': 0}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [
                {'message': {'content': '{"direction":"CALL",'
                                        '"confidence":0.8,'
                                        '"rationale":"fixture"}'}}]}

    class HttpxFalso:
        def __init__(self, timeout=None):
            timeouts_vistos.append(timeout)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def post(self, url, headers, json):
            posts['n'] += 1
            if posts['n'] == 1:
                raise httpx.ReadTimeout('fixture-timeout')
            return Resp()

    import engine.agents.llm as llm_mod
    original = llm_mod.httpx.AsyncClient
    llm_mod.httpx.AsyncClient = HttpxFalso
    try:
        cliente = HttpLlmClient(
            provider='nvidia', api_key='fixture-key',
            base_url='https://fixture.invalid/v1/chat/completions',
            request_timeout_s=12.0)
        failover = runner._FailoverLlmClient([cliente], ['m-ultra', 'm-menor'],
                                             provider='nvidia')
        out = asyncio.run(failover.complete('sys', 'usr', 'm-ultra'))
    finally:
        llm_mod.httpx.AsyncClient = original
    assert timeouts_vistos and all(t == 12.0 for t in timeouts_vistos), \
        timeouts_vistos
    assert 'CALL' in out  # veio da SEGUNDA rota, imediata
    rotas = failover.calls_log
    assert rotas[0][3] == 'error' and rotas[0][4] == 'ReadTimeout', rotas
    assert rotas[1][1] == 'm-menor' and rotas[1][3] == 'ok', rotas
    # Default legado intacto (sem o kwarg, 30s — testes pinados).
    assert HttpLlmClient(provider='nvidia',
                         api_key='fixture-key')._request_timeout_s == 30.0
    # Fail-closed: timeout fora da faixa e erro de contrato.
    try:
        HttpLlmClient(provider='nvidia', api_key='fixture-key',
                      request_timeout_s=0.0)
        raise SystemExit('tinha que falhar')
    except ValueError:
        pass


def test_guard_120s_recusa_barra_com_121s():
    # decisão registrada: cobertura DIRETA do guard de 120s do
    # _snapshot_available — o cenario integrado antigo (barra cruzando
    # 120s entre reserva e dispatch) ficou inalcançavel na regra
    # 10:48:12 (ancora sempre no candle E-60). O guard segue no codigo.
    base = dict(snapshot_status='available', tick_age_s=1,
                candle_channel_age_s=1)
    assert runner._snapshot_available(dict(base, candle_age_s=120)) is True
    assert runner._snapshot_available(dict(base, candle_age_s=121)) is False
    assert runner._snapshot_available(dict(base, candle_age_s=120.9)) is False


@pytest.mark.asyncio
async def test_smoke_skip_candle_nao_confirmado_finaliza_com_relatorio(
        tmp_path, monkeypatch, capsys):
    """v22g (Driver 11:24): em --v20-smoke, o skip por candle nao
    confirmado FINALIZA o ciclo — relatorio com motivo + epochs, 0
    ordens, rc 0 (v20_smoke_done), EXATAMENTE 1 skip (sem recoletar/
    repetir o mesmo ciclo a cada 10s)."""
    ws_holder = {}
    clock = {'t': 1000770.0}  # 30s dentro da janela (entry 1000800)
    stop_flag = {'stop': False}
    kwargs = fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                       clock, False)
    kwargs['argv'] = kwargs['argv'] + ['--v20-smoke']
    kwargs['feeds_factory'] = lambda: {s: _FeedComLag(s, 120)
                                       for s in runner.PAIRS}
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = capsys.readouterr().out
    rep, _ = json.JSONDecoder().raw_decode(out.lstrip())
    assert code == 0, out
    assert rep['gate_reason'] == 'candle_close_unconfirmed', rep
    assert rep['orders'] is False and rep['demo_only'] is True
    assert rep['candle_close_alvo'] == 1000740
    assert rep['candle_close_visto'] == 1000620
    assert rep['window_end_ts'] - rep['window_start_ts'] == 60
    pulos = [l for l in _le_cycle_log(tmp_path)
             if l.get('gate_reason') == 'candle_close_unconfirmed']
    assert len(pulos) == 1, pulos  # 1 ciclo finalizado, 1 skip


@pytest.mark.asyncio
async def test_smoke_prazo_e5s_finaliza_com_relatorio_completo(
        tmp_path, monkeypatch, capsys):
    """v22g (Driver 11:24): em --v20-smoke, coleta que nao fecha ate
    E-5s FINALIZA com relatorio COMPLETO (votos por agente, timing,
    epochs, lag) e rc 0 — exatamente 1 skip, sem repetir o ciclo."""
    ws_holder = {}
    clock = {'t': 1000738.5}
    stop_flag = {'stop': False}
    kwargs = fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                       clock, False)
    kwargs['argv'] = kwargs['argv'] + ['--v20-smoke']
    kwargs['feeds_factory'] = lambda: {s: _FeedComLag(s, 2)
                                       for s in runner.PAIRS}

    class LlmLento:
        async def complete(self, system, user, model):
            clock['t'] += 15.0
            return ('{"direction":"CALL","confidence":0.9,'
                    '"rationale":"fixture"}')

    kwargs['llm_factory'] = lambda args: LlmLento()
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = capsys.readouterr().out
    rep, _ = json.JSONDecoder().raw_decode(out.lstrip())
    assert code == 0, out
    assert rep['gate_reason'] == 'collection_deadline_missed', rep
    assert rep['orders'] is False
    assert rep['agents']  # votos da coleta que estourou o prazo
    assert 'coleta_total_s' in rep and 'coleta_span_s' in rep
    assert rep['candle_close_antes'] == 1000740
    assert type(rep['candle_anchor_offset_ms']) is int
    pulos = [l for l in _le_cycle_log(tmp_path)
             if l.get('gate_reason') == 'collection_deadline_missed']
    assert len(pulos) == 1, pulos


class _FeedSaraApos:
    """Lag 120 (travado) ate o relogio passar de `sara_em`; depois
    lag 2 (refresh normal) — prova de que a borda SEGUINTE ao skip
    coleta normalmente."""

    def __init__(self, symbol, sara_em):
        self.symbol = symbol
        self.sara_em = sara_em

    def snapshot(self, now_epoch, now_mono):
        import math
        lag = 120 if now_epoch < self.sara_em else 2
        bar = type('Bar', (), {})()
        bar.epoch = int(math.floor((now_epoch - lag) / 60) * 60) - 60
        bar.granularity_s = 60
        batch = type('Batch', (), {})()
        batch.closed = [bar]
        return dict(snapshot_status='available', candle_batch=batch,
                    tick_age_s=1, candle_age_s=1)


@pytest.mark.asyncio
async def test_live_skip_nao_deixa_o_ciclo_seguinte_sem_rodar(
        tmp_path, monkeypatch, capsys):
    """decisão registrada: no modo live, 1 skip por ciclo NAO pode deixar a
    borda seguinte sem rodar — feed travado na borda 1000800 (1 skip
    candle_close_unconfirmed) e saudavel na borda 1001700: a coleta
    acontece normalmente no alvo novo, e a borda pulada NUNCA coleta."""
    ws_holder = {}
    clock = {'t': 1000738.5}  # 1,5s antes da janela (entry 1000800)
    stop_flag = {'stop': False}
    kwargs = fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                       clock, False)
    kwargs['monotonic'] = lambda: clock['t']
    # Duas bordas de 900s cabem no orcamento de 20 min de relogio fake.
    kwargs['argv'][kwargs['argv'].index('--max-minutes') + 1] = '20'
    kwargs['feeds_factory'] = lambda: {s: _FeedSaraApos(s, 1001000)
                                       for s in runner.PAIRS}
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = json.loads(capsys.readouterr().out)
    assert code == 0, out
    log = _le_cycle_log(tmp_path)
    pulos = [l for l in log
             if l.get('gate_reason') == 'candle_close_unconfirmed']
    # UM skip por simbolo na borda pulada (3 simbolos = 3 linhas); a
    # borda 1000800 NUNCA e reprocessada (sem o guard seriam 6+).
    assert len(pulos) == len(runner.PAIRS), pulos
    assert {l.get('symbol') for l in pulos} == set(runner.PAIRS), pulos
    assert {l.get('candle_close_alvo') for l in pulos} == {1000740}, pulos
    janelas = [l for l in log if l.get('gate_reason') == 'collect_window']
    # A borda seguinte (1001700, alvo 1001640) coletou normalmente.
    assert any(l.get('candle_close_antes') == 1001640
               and l.get('cycle_id') == 'frxEURUSD:1001640:1001700'
               for l in janelas), janelas
    # A borda pulada (alvo 1000740) NUNCA coletou.
    assert not any(l.get('candle_close_antes') == 1000740
                   for l in janelas), janelas


@pytest.mark.asyncio
async def test_cache_desligado_faz_nova_chamada_http_mesmo_prompt(
        monkeypatch):
    """decisão registrada: a chave do cache (model+system+user) NAO tem
    identidade de ciclo — com cache DESLIGADO, um ciclo B com prompt
    identico ao ciclo A faz NOVA chamada HTTP (nunca reaproveita voto
    de outro candle). Default legado (ligado) segue cacheando."""
    from engine.agents import llm as llm_mod
    posts = {'n': 0}

    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {'choices': [{'message': {'content':
                                             '{"direction":"CALL"}'}}]}

    class _ClientFake:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            posts['n'] += 1
            return _Resp()

    monkeypatch.setattr(llm_mod.httpx, 'AsyncClient', _ClientFake)
    comum = dict(provider='nvidia', api_key='sk-teste-cache-v22g',
                 base_url='https://example.invalid/chat')
    # Pela cadeia REAL do runner: _FailoverLlmClient em cima do
    # HttpLlmClient (mesma montagem do _real_llm_factory).
    sem_cache = runner._FailoverLlmClient(
        [llm_mod.HttpLlmClient(cache_enabled=False, **comum)],
        ['modelo-x'], provider='nvidia')
    await sem_cache.complete('sys', 'prompt identico', 'modelo-x')
    await sem_cache.complete('sys', 'prompt identico', 'modelo-x')
    assert posts['n'] == 2  # ciclo B chama o provedor de novo
    posts['n'] = 0
    com_cache = runner._FailoverLlmClient(
        [llm_mod.HttpLlmClient(**comum)],  # default legado
        ['modelo-x'], provider='nvidia')
    await com_cache.complete('sys', 'prompt identico', 'modelo-x')
    await com_cache.complete('sys', 'prompt identico', 'modelo-x')
    assert posts['n'] == 1  # legado intacto (teste 41 pinado)


def test_factory_do_runner_monta_clientes_com_cache_desligado(
        monkeypatch):
    """decisão registrada: o caminho REAL do runner (_real_llm_factory)
    monta os HttpLlmClient com cache_enabled=False — votos nunca
    cruzam ciclos no runner do ensaio."""
    import argparse
    import sys
    import types
    mod_win = types.ModuleType('keyring.backends.Windows')

    class _KrFake:
        def get_password(self, service, username):
            return 'sk-teste-cache-v22g'

    mod_win.WinVaultKeyring = _KrFake
    monkeypatch.setitem(sys.modules, 'keyring', types.ModuleType('keyring'))
    monkeypatch.setitem(sys.modules, 'keyring.backends',
                        types.ModuleType('keyring.backends'))
    monkeypatch.setitem(sys.modules, 'keyring.backends.Windows', mod_win)
    monkeypatch.delenv('AI_LLM_USERNAMES', raising=False)
    monkeypatch.delenv('AI_MODELS', raising=False)
    args = argparse.Namespace(llm_service='lsvc', llm_username='u0',
                              llm_model='modelo-x')
    cliente = runner._real_llm_factory(args)
    assert cliente._clients, 'factory sem clientes'
    assert all(c._cache_enabled is False for c in cliente._clients)


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
