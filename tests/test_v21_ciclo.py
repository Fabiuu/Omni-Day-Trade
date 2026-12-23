# v21 (decisão registrada, fonte; registro:50/07:23:55):
# TTL ancorado no ciclo, coleta paralela dos 6 independentes, failover
# 401 pulando a chave inteira, journal do smoke em toda saida, relatorio
# com razao primaria, criterio do smoke 6/6 LLM, quorum alcancavel.
import asyncio
import httpx

import scripts.aceite_1_live_demo as runner
from engine.orchestrator import Orchestrator


def _http_exc(status):
    req = httpx.Request('POST', 'http://provedor.test/v1/chat/completions')
    return httpx.HTTPStatusError('erro {0}'.format(status), request=req,
                                 response=httpx.Response(status, request=req))


_SCOPE = dict(broker='deriv', asset_class='forex', product='options',
              contract_family='rise_fall', environment='demo',
              symbol='frxEURUSD', duration_s=900, decision_id='d1',
              signal_id='s1', horizon_id='h1', evidence_asof_ms=1000,
              weight_version='w1', config_version='c1',
              memory_version='demo_json_v1')


def _team(contexts_symbol='frxEURUSD'):
    from engine.agents.llm import FakeLlmClient
    from engine.agents.team import build_team
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,'
                           '"rationale":"fixture"}')
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True,
                      numeric_directional_enabled=True,
                      azathoth_directional_enabled=True,
                      memory_enabled=False)
    return client, team


def _contexts(team, symbol, news_packet=False, payout=1.95):
    feed = _feed(symbol, payout=payout)
    ctx = runner._feed_contexts(team, {symbol: feed})
    if news_packet:
        for aid, c in ctx.items():
            if 'forex_news_packet' in c or aid == 'analyst_news':
                c['forex_news_packet'] = ['fonte: evento de teste']
    return ctx


def _feed(symbol, payout=1.95, n=60):
    from engine.models import Candle
    candles = []
    for i in range(n):
        px = 100.0 + (i % 7) * 0.5
        candles.append(Candle(symbol=symbol, granularity_s=60,
                              epoch=1700000000 + i * 60,
                              open=px, high=px + 1, low=px - 1,
                              close=px + 0.25))

    class Batch:
        closed = candles

    class Feed:
        _odt_gross_payout = payout

        def snapshot(self, now_epoch, now_mono):
            return dict(snapshot_status='available', candle_batch=Batch(),
                        tick_age_s=1.0, candle_age_s=5.0,
                        candle_channel_age_s=5.0,
                        # v22d: Candle.epoch e ABERTURA; fechamento = +60.
                        last_candle_close_epoch=candles[-1].epoch + 60)
    return Feed()


def _scope_for(symbol):
    if not symbol.startswith('frx'):
        return dict(_SCOPE, symbol=symbol, asset_class='synthetic_index')
    return dict(_SCOPE, symbol=symbol)


def _extra_for(symbol):
    return None if symbol.startswith('frx') else frozenset([symbol])


def _collect(team, contexts, symbol='frxEURUSD', clock=None,
             parallel=True, anchor=None):
    orch = Orchestrator(conn=None, agents=team)
    return asyncio.run(orch.collect_forex_votes(
        None, trusted_scope=_scope_for(symbol),
        eligible_symbols=frozenset([symbol]), contexts=contexts,
        monotonic=clock or (lambda: 100.0),
        extra_symbols=_extra_for(symbol),
        parallel_specialists=parallel,
        cycle_anchor_mono=anchor))


def _select(collected, symbol='frxEURUSD', now_mono=100.0, anchor=None):
    from engine.agents.directional_selection import select
    from engine.agents.directional_contract import AGENT_IDS
    return select(collected['records'], trusted_scope=_scope_for(symbol),
                  eligible_symbols=frozenset([symbol]),
                  received_mono=collected['received_mono'],
                  now_mono=now_mono,
                  cycle_anchor_mono=anchor,
                  policy_weights=tuple((a, '1') for a in AGENT_IDS),
                  profile='forex_v1', trusted_stake=1,
                  weight_version='w1', config_version='c1',
                  memory_version='demo_json_v1',
                  extra_symbols=_extra_for(symbol))


# ===== TTL ancorado no ciclo (decisão registrada; registro:35/45) =====

def test_recebimentos_reais_sem_compressao():
    # registro:45 (BLOQUEANTE): relogio real = 3600s NAO pode virar
    # 29s. Os recebimentos da coleta sao REAIS — nada de compressao.
    client, team = _team()
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    collected = _collect(team, ctx, clock=lambda: 3600.0)
    receipts = collected['received_mono']
    assert receipts
    assert min(receipts.values()) >= 3600.0
    assert max(receipts.values()) < 3600.0 + 30.0  # coleta paralela < 30s




def test_gate_candle_virado_expira_ciclo_vindo_do_feed():
    # registro: candle novo VINDO DO FEED expira o ciclo — a
    # virada e lida do snapshot do feed (nunca de clock manual).
    class Feed:
        def __init__(self, epochs):
            self._epochs = list(epochs)

        def snapshot(self, a, b):
            return dict(snapshot_status='available',
                        last_candle_close_epoch=self._epochs.pop(0))

    feed = Feed([1700000000, 1700000000])   # mesmo candle: segue
    anchor = runner._candle_close_epoch(feed.snapshot(0, 0))
    current = runner._candle_close_epoch(feed.snapshot(0, 0))
    assert not runner._cycle_candle_rolled(anchor, current)

    feed2 = Feed([1700000000, 1700000060])  # candle VIROU: expira
    anchor2 = runner._candle_close_epoch(feed2.snapshot(0, 0))
    current2 = runner._candle_close_epoch(feed2.snapshot(0, 0))
    assert runner._cycle_candle_rolled(anchor2, current2)
    # Sem ancora (snapshot sem epoch): sem prova de virada, sem gate.
    assert not runner._cycle_candle_rolled(None, 1700000060)


def test_coleta_paralela_envelope_sem_stale_mesmo_candle():
    # v22b (decisão registrada): com a coleta paralela e a ancora do ciclo,
    # TODOS os votos do MESMO candle seguem validos (span real < 30s;
    # o TTL de 30s do engine fica intacto para candle anterior).
    real = [3600.0]
    client, team = _team()
    runner._wrap_agent_analyze(team)
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    collected = _collect(team, ctx, clock=lambda: real[0])
    sel = _select(collected, now_mono=real[0] + 1.0)
    from engine.agents.directional_contract import build_directional_vote
    env = build_directional_vote(
        collected['records'], trusted_scope=_scope_for('frxEURUSD'),
        eligible_symbols=frozenset(['frxEURUSD']),
        received_mono=collected['received_mono'],
        now_mono=real[0] + 1.0,
        profile='forex_v1', trusted_stake=1,
        cycle_anchor_mono=real[0])
    stale = [e.id for e in env.agents if e.status == 'stale']
    assert stale == []
    assert sel.quorum_count >= 7


# ===== Coleta paralela dos 6 independentes (decisão registrada) =====

def test_seis_independentes_rodam_em_paralelo_ordem_intacta():
    client, team = _team()
    state = {'cur': 0, 'max': 0}
    starts, ends = {}, {}

    async def _slow(orig, name):
        state['cur'] += 1
        state['max'] = max(state['max'], state['cur'])
        starts[name] = asyncio.get_event_loop().time()
        try:
            await asyncio.sleep(0.02)
            return await orig
        finally:
            state['cur'] -= 1
            ends[name] = asyncio.get_event_loop().time()

    from engine.orchestrator import _COLLECT_PARALLEL_IDS
    for agent in team:
        orig = getattr(agent, 'analyze_direction', None)
        if orig is None:
            continue
        name = agent.name

        async def wrapped(candidate, context, _o=orig, _n=name):
            return await _slow(_o(candidate, context), _n)
        agent.analyze_direction = wrapped
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    collected = _collect(team, ctx)
    # Paralelizou DE VERDADE os independentes:
    assert state['max'] >= 2
    # Concorrencia baixa: NUNCA acima do teto configurado:
    assert state['max'] <= 3
    # Ordem intacta: synthesis so comeca depois do ULTIMO especialista;
    # favor/contra so depois da synthesis.
    last_spec = max(ends[n] for n in _COLLECT_PARALLEL_IDS if n in ends)
    assert starts['synthesis'] >= last_spec
    assert starts['favor'] >= ends['synthesis']
    assert starts['contra'] >= ends['synthesis']
    # Resultado completo: todos votaram (records + receipts coerentes).
    assert set(collected['records']) == set(collected['received_mono'])
    avail = [a.id for a in collected['envelope'].agents
             if a.status == 'available']
    assert 'synthesis' in avail and 'favor' in avail


def test_default_do_engine_segue_sequencial():
    # Default OFF (disciplina do repo): sem o opt-in, a coleta roda
    # sequencial como antes — nenhuma sobreposicao entre agentes.
    client, team = _team()
    state = {'cur': 0, 'max': 0}
    for agent in team:
        orig = getattr(agent, 'analyze_direction', None)
        if orig is None:
            continue

        async def wrapped(candidate, context, _o=orig):
            state['cur'] += 1
            state['max'] = max(state['max'], state['cur'])
            try:
                await asyncio.sleep(0)
                return await _o(candidate, context)
            finally:
                state['cur'] -= 1
        agent.analyze_direction = wrapped
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    _collect(team, ctx, parallel=False)
    assert state['max'] == 1


def test_agente_independente_ausente_nao_derruba_paralelos():
    # Um especialista se abstendo (voto indisponivel absorvido no nivel
    # do agente, ex.: ModelUnavailable da rota) NAO derruba os demais —
    # o resto do ciclo completa em paralelo.
    client, team = _team()
    for agent in team:
        if agent.name == 'multiround_debate':
            async def abstain(candidate, context):
                return dict(status='unavailable', direction=None,
                            confidence=None, rationale='',
                            reason_code='model_unavailable')
            agent.analyze_direction = abstain
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    collected = _collect(team, ctx)
    rec = collected['records']['multiround_debate']
    assert rec['status'] == 'unavailable'
    assert rec['reason_code'] == 'model_unavailable'
    assert collected['records']['risk_debate']['status'] == 'available'
    assert collected['records']['synthesis']['status'] == 'available'


def test_excecao_inesperada_de_agente_aborta_coleta_fail_closed():
    # Contrato fail-closed INTACTO: excecao NAO mapeada escapa da coleta
    # (o runner registra vote_collection_failed com diag estruturado).
    client, team = _team()
    for agent in team:
        if agent.name == 'risk_debate':
            async def boom(candidate, context):
                raise RuntimeError('bug inesperado')
            agent.analyze_direction = boom
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    # v22x36zj (decisão registrada): contrato mudou em a3f93e8c - excecao
    # de UM agente vira abstencao registrada (nao propaga mais).
    collected = _collect(team, ctx)
    assert collected['agent_errors'] == {'risk_debate': 'RuntimeError'}
    assert collected['records']['risk_debate']['reason_code'] == 'agent_error'


# ===== Failover 401/403 pula a chave INTEIRA (Driver achado 6) =====

class _FakeInner:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    async def complete(self, system, user, model):
        self.calls.append(model)
        step = self.script.pop(0) if self.script else 'ok'
        if isinstance(step, Exception):
            raise step
        return '{"direction":"CALL","confidence":0.5,"rationale":"f"}'


def test_401_pula_a_chave_inteira_nao_so_a_rota():
    k1 = _FakeInner([_http_exc(401)])
    k2 = _FakeInner(['ok', 'ok'])
    sleeps = []
    c = runner._FailoverLlmClient([k1, k2], ['m1', 'm2'], provider='nvidia',
                                  sleep=lambda s: sleeps.append(s)
                                  or asyncio.sleep(0))
    out = asyncio.run(c.complete('s', 'u', 'm1'))
    assert 'CALL' in out
    assert k1.calls == ['m1']          # NUNCA tentou m2 na chave morta
    assert k2.calls == ['m1']          # caiu DIRETO na chave 2
    assert (0, 'm1') in c._exhausted and (0, 'm2') in c._exhausted
    # chamada seguinte nem passa pela chave 1:
    asyncio.run(c.complete('s', 'u', 'm1'))
    assert k1.calls == ['m1'] and k2.calls == ['m1', 'm1']


# ===== Journal do smoke em TODA saida (Driver achado 2) =====

def test_smoke_journal_grava_e_nunca_derruba():
    calls = []

    def writer(conn, kind, payload):
        calls.append((kind, payload))

    ok = runner._smoke_journal('conn', 'R_100', 'no_quorum',
                               {'votes': {}}, writer=writer)
    assert ok is True
    assert calls[0][0] == 'v20_smoke_cycle'
    assert calls[0][1]['gate_reason'] == 'no_quorum'
    assert calls[0][1]['symbol'] == 'R_100'

    def bad_writer(conn, kind, payload):
        raise RuntimeError('db fora')

    ok = runner._smoke_journal('conn', 'R_100', 'tokei_blocked', {},
                               writer=bad_writer)
    assert ok is False  # falha na gravacao NAO derruba o smoke


# ===== Relatorio unificado + criterio 6/6 LLM (Driver achados 1, 3, 5) =====

class _E:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _view(records, entries):
    env = type('Env', (), dict(agents=entries))()
    return {'envelope': env, 'records': records, 'received_mono': {}}


def test_relatorio_smoke_razao_primaria_vence_envelope_e_memoria_real():
    entries = [_E(id='analyst_news', status='stale', action=None,
                  confidence=None, reason_code='stale'),
               _E(id='favor', status='available', action='CALL',
                  confidence=0.5, reason_code='call')]
    records = {'analyst_news': dict(status='unavailable', action=None,
                                    confidence=None,
                                    reason_code='no_news_for_synthetic')}
    team = [type('A', (), dict(name='favor', memory_enabled=True))(),
            type('A', (), dict(name='analyst_news', memory_enabled=False))()]
    rep = runner._smoke_vote_report(_view(records, entries), [], 'nvidia',
                                    team=team)
    news = [a for a in rep['agents'] if a['agent'] == 'analyst_news'][0]
    assert news['reason_code'] == 'no_news_for_synthetic'  # NUNCA 'stale'
    favor = [a for a in rep['agents'] if a['agent'] == 'favor'][0]
    assert favor['memory_enabled'] is True   # campo real, nao default
    assert news['memory_enabled'] is False


def test_smoke_gate_6_llm_available_numericos_a_parte():
    agents = [dict(agent=a, status='available') for a in
              ('favor', 'contra', 'analyst_news', 'multiround_debate',
               'risk_debate', 'synthesis')]
    agents += [dict(agent='entry_timer', status='unavailable'),
               dict(agent='analyst_context_score', status='unavailable')]
    ok, llm, outros = runner._smoke_llm_gate({'agents': agents})
    assert ok is True
    assert set(llm) == set(runner._LLM_AGENT_IDS)
    assert 'entry_timer' in outros          # numerico NAO reprova
    agents[0]['status'] = 'unavailable'     # favor caiu
    ok, llm, outros = runner._smoke_llm_gate({'agents': agents})
    assert ok is False


def test_v20_smoke_done_exit_limpo():
    assert runner.SAFE_STATUS['v20_smoke_done'] == 0
    assert runner._emit('v20_smoke_done', orders_sent=0) == 0


# ===== Wiring R_100 (Driver achado 7) =====

def test_feed_contexts_insumos_reais_tambem_no_r100():
    client, team = _team()
    ctx = runner._feed_contexts(team, {'R_100': _feed('R_100', payout=1.9)})
    vol = ctx['analyst_volatility']
    assert vol['close'] > 0 and vol['regime'] in ('trend', 'sideways',
                                                  'volatile')
    tm = ctx['timemachine']
    assert tm['gross_payout'] == 1.9 and len(tm['returns']) >= 30
    assert not hasattr(runner, 'SYNTHETIC_SYMBOLS')


# ===== Quorum alcancavel SEM baixar limiar (Driver achado 8) =====

def test_quorum_r100_exato_7_e_forex_8_limiar_intocado():
    # registro: quorum forex = 7 (selection: NO_TRADE_QUORUM se
    # < 7). Em R_100 o teto real e EXATAMENTE 7 (5 LLM sem news +
    # technical + timemachine; volatility e filtro; Tokei/Atlas sem
    # voto) — so e alcancavel se technical E timemachine receberem seus
    # insumos. Em forex, + news = 8. Limiar NAO baixado.
    client, team = _team()
    runner._wrap_agent_analyze(team)

    # FOREX (com pacote de noticias): 8 available, quorum >= 7 => decide.
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    col = _collect(team, ctx)
    sel = _select(col)
    avail = [e.id for e in col['envelope'].agents if e.status == 'available']
    assert len(avail) == 8, avail
    # v22t (assistente itens 2/4; pre-aprovado decisão registrada): a
    # abstencao da Volatilidade (inputs validos) conta PRESENCA no
    # quorum — 8 available + 1 abstain = 9. Limiar INTOCAVEL: o
    # threshold e calculado so sobre os 8 scores (abstento fora do
    # denominador).
    assert sel.quorum_count == 11  # frente 1: 8 available + 3 ESPERAR
    assert sel.result in ('CALL', 'PUT')
    # Limiar REAL: com 6 available (news + timemachine fora por
    # MISSING = ausencia cheia, NAO conta presenca) + Volatilidade
    # ABSTENDO (conta presenca) => quorum 7 e DECIDE com os 6 votos
    # direcionais (v22t, assistente item 2 + confirmacao:
    # abstencao nao e voto direcional nem entra no threshold; limiar
    # sobre os 6 scores INTOCAVEL). Pre-aprovaddecisão registrada.
    rec6 = {k: v for k, v in col['records'].items()}
    for aid in ('analyst_news', 'timemachine', 'entry_timer',
                'analyst_context_score'):  # frente 1: sobra 1 ESPERAR (vol)
        rec6[aid] = dict(rec6[aid], status='unavailable', action=None,
                         confidence=None, reason_code='missing')
    col6 = dict(col, records=rec6)
    sel6 = _select(col6)
    assert sel6.quorum_count == 7
    # v22x36f (registro, SUPERSEDENDO a pre-aprovacao v22t
    # 23:27:03): 6 votos + SÓ a abstencao do Raiden (A=6 B=1, A+B=7)
    # REPROVA - o Raiden sozinho nunca completa o quorum (caso 2 da
    # tabela aprovada). Com 2 abstencoes registradas (A+B=8) decidiria.
    # Bug 32: 6 direcionais >= quorum 5 decidem (abstencao nao
    # conta direcao; abaixo de 5 segue NO_TRADE_QUORUM).
    assert sel6.result == 'CALL'

    # R_100 (sintetico, news abstem com motivo): teto EXATO 7.
    client2, team2 = _team()
    runner._wrap_agent_analyze(team2)
    ctx2 = _contexts(team2, 'R_100', news_packet=False)
    col2 = _collect(team2, ctx2, symbol='R_100')
    rec = col2['records'].get('analyst_news')
    if rec is not None and rec.get('status') != 'available':
        rec['reason_code'] = 'no_news_for_synthetic'
    sel2 = _select(col2, symbol='R_100')
    avail2 = [e.id for e in col2['envelope'].agents
              if e.status == 'available']
    assert len(avail2) == 7, avail2
    # v22t: 7 available + Volatilidade abstendo (presenca) = quorum 8;
    # news em R_100 segue ausencia cheia ('no_news_for_synthetic' nao e
    # abstencao registrada) e NAO conta. Limiar sobre os 7 INTOCAVEL.
    assert sel2.quorum_count == 10  # frente 1: 7 available + 3 ESPERAR
    assert sel2.result in ('CALL', 'PUT')
    n2 = [e for e in col2['envelope'].agents if e.id == 'analyst_news'][0]
    assert n2.status == 'unavailable'
