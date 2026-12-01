"""v22x4 (decisão registrada): llm_unavailable NUNCA derruba o runner.

O ping de startup vira sonda: falhou, emite LLM_UNAVAILABLE_STARTUP
(classe do erro, sem segredo) e o robo segue — cada voto abstem com
model_unavailable na borda (base.py). Antes: ping falho = rc 1
(llm_unavailable) e o watchdog relancava em loop.
"""
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner
import tests.test_aceite1_live_dry_run as f
from tests.test_v22x3_piso_demo import _responder_payout


class _LlmPingFora(f.FakeLlm):
    """Ping falha (provedor fora); os votos seguem respondendo."""

    async def complete(self, system, user, model):
        if system == 'ping':
            from engine.agents.model_adapter import ModelUnavailable
            raise ModelUnavailable('provedor fora', provider='fake', model=model)
        return await super().complete(system, user, model)


@pytest.mark.asyncio
async def test_ping_falho_nao_derruba_runner(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, '_feed_contexts', f._fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        f._make_role_inputs(clock))

    async def sleep(d):
        if d != 1:
            clock['t'] += max(d, .001)
        await asyncio.sleep(0)

    async def pump(feeds, sf):
        return None

    holder = {}
    flag = {'stop': False}
    responder = asyncio.create_task(
        _responder_payout(holder, flag, clock, 1.69))
    work = tmp_path / 'work'
    db = tmp_path / 'run.sqlite'
    try:
        code = await runner.run(
            session_factory=f._session_factory_with(holder),
            llm_factory=lambda a: _LlmPingFora(),
            calendar_factory=lambda: None,
            sleep=sleep, feed_pump=pump,
            monotonic=lambda: clock['t'],
            utc=lambda: clock['t'],
            now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=lambda: {s: f.FakeFeed() for s in runner.PAIRS},
            argv=['--aceite1-live-demo', '--service', 'svc',
                  '--username', 'usr', '--pin', 'DOT_TEST',
                  '--llm-service', 'lsvc', '--llm-username', 'lusr',
                  '--db-path', str(db), '--work-root', str(work),
                  '--max-minutes', '1'])
    finally:
        flag['stop'] = True
        responder.cancel()
    out = capsys.readouterr().out
    assert code != 1, 'ping falho NAO pode derrubar o runner (rc 1)'
    eventos = [json.loads(l) for l in out.splitlines() if l.startswith('{')]
    alvo = [e for e in eventos if e.get('type') == 'LLM_UNAVAILABLE_STARTUP']
    assert len(alvo) == 1
    assert alvo[0]['error_class'] == 'ModelUnavailable'
    assert alvo[0]['account'] == 'DEMO'
    # a borda foi processada: o runner chegou ao ciclo (gate registrado)
    linhas = [json.loads(l) for l in
              (work / 'cycle-log.jsonl').read_text().splitlines()]
    assert any(l.get('gate_reason') == 'payout_below_min' for l in linhas)


@pytest.mark.asyncio
async def test_voto_sem_modelo_abstem_e_runner_segue(tmp_path, monkeypatch,
                                                     capsys):
    """Provedor cai no MEIO: complete() falha nos votos tambem — cada
    agente abstem (model_unavailable) e o runner segue ate a janela."""

    class _LlmTodoFora(f.FakeLlm):
        async def complete(self, system, user, model):
            from engine.agents.model_adapter import ModelUnavailable
            raise ModelUnavailable('provedor fora', provider='fake', model=model)

    monkeypatch.setattr(runner, '_feed_contexts', f._fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        f._make_role_inputs(clock))

    async def sleep(d):
        if d != 1:
            clock['t'] += max(d, .001)
        await asyncio.sleep(0)

    async def pump(feeds, sf):
        return None

    holder = {}
    flag = {'stop': False}
    responder = asyncio.create_task(
        _responder_payout(holder, flag, clock, 1.69))
    work = tmp_path / 'work'
    db = tmp_path / 'run.sqlite'
    try:
        code = await runner.run(
            session_factory=f._session_factory_with(holder),
            llm_factory=lambda a: _LlmTodoFora(),
            calendar_factory=lambda: None,
            sleep=sleep, feed_pump=pump,
            monotonic=lambda: clock['t'],
            utc=lambda: clock['t'],
            now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=lambda: {s: f.FakeFeed() for s in runner.PAIRS},
            argv=['--aceite1-live-demo', '--service', 'svc',
                  '--username', 'usr', '--pin', 'DOT_TEST',
                  '--llm-service', 'lsvc', '--llm-username', 'lusr',
                  '--db-path', str(db), '--work-root', str(work),
                  '--max-minutes', '1'])
    finally:
        flag['stop'] = True
        responder.cancel()
    capsys.readouterr()
    # Sem nenhum voto: abstencao total -> sem sinal -> rc 8 limpo,
    # NUNCA rc 1 nem crash.
    assert code == 8, code


@pytest.mark.asyncio
async def test_cycle_log_registra_provedor_e_motivo_por_borda(
        tmp_path, monkeypatch, capsys):
    """decisão registrada: cada linha de ciclo carrega as rotas LLM tentadas
    desde a linha anterior — provider/model/outcome/error/status, sem
    chave nem prompt."""

    class _LlmComRotas(f.FakeLlm):
        def __init__(self):
            self.calls_log = []
            self.route_providers = ['nvidia', 'groq']
            self._chamadas = 0

        async def complete(self, system, user, model):
            self._chamadas += 1
            if system == 'ping':
                self.calls_log.append(
                    (0, model, 0.1, 'ok', None, None))
                return 'ok'
            self.calls_log.append(
                (0, model, 0.2, 'error', 'RateLimit', 429))
            self.calls_log.append(
                (1, model, 0.3, 'ok', None, None))
            return await super().complete(system, user, model)

    monkeypatch.setattr(runner, '_feed_contexts', f._fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        f._make_role_inputs(clock))

    async def sleep(d):
        if d != 1:
            clock['t'] += max(d, .001)
        await asyncio.sleep(0)

    async def pump(feeds, sf):
        return None

    holder = {}
    flag = {'stop': False}
    responder = asyncio.create_task(
        _responder_payout(holder, flag, clock, 1.69))
    work = tmp_path / 'work'
    db = tmp_path / 'run.sqlite'
    try:
        code = await runner.run(
            session_factory=f._session_factory_with(holder),
            llm_factory=lambda a: _LlmComRotas(),
            calendar_factory=lambda: None,
            sleep=sleep, feed_pump=pump,
            monotonic=lambda: clock['t'],
            utc=lambda: clock['t'],
            now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=lambda: {s: f.FakeFeed() for s in runner.PAIRS},
            argv=['--aceite1-live-demo', '--service', 'svc',
                  '--username', 'usr', '--pin', 'DOT_TEST',
                  '--llm-service', 'lsvc', '--llm-username', 'lusr',
                  '--db-path', str(db), '--work-root', str(work),
                  '--max-minutes', '1'])
    finally:
        flag['stop'] = True
        responder.cancel()
    capsys.readouterr()
    linhas = [json.loads(l) for l in
              (work / 'cycle-log.jsonl').read_text().splitlines()]
    com_rotas = [l for l in linhas if l.get('llm_routes')]
    assert com_rotas, 'nenhuma linha de ciclo com llm_routes'
    rotas = [r for l in com_rotas for r in l['llm_routes']]
    assert any(r['provider'] == 'nvidia' and r['outcome'] == 'error'
               and r['error'] == 'RateLimit' and r['status'] == 429
               for r in rotas), rotas
    assert any(r['provider'] == 'groq' and r['outcome'] == 'ok'
               for r in rotas), rotas
    # sem campo fora do contrato sanitizado
    for r in rotas:
        assert set(r) == {'provider', 'model', 'latency_s', 'outcome',
                          'error', 'status'}
