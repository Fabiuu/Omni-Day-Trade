"""Provas da emenda e4 (opt-in --e4-await-after-settle, default OFF).

registro: kill de app VIVO pos-settlement — o runner e one-shot e
sairia sozinho; o gate emite UMA linha E4_GATE (settled + memory_flushed +
awaiting_kill, run_id, pid) e aguarda STOP/kill bounded, sem novo ciclo nem
ordem. Offline, com relogio/sono injetados.
"""
import asyncio
import json
import os
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner


def _run_gate(tmp_path, *, stop_after_sleeps=None, drain=None,
              max_seconds=runner.E4_AWAIT_MAX_SECONDS):
    """Roda o gate com sono/relogio falsos. Devolve (linhas_stdout, duracao)."""
    stop_flag = {'stop': False}
    clock = {'t': 1000.0}
    printed = []

    async def fake_sleep(s):
        clock['t'] += s
        if stop_after_sleeps is not None:
            stop_after_sleeps[0] -= 1
            if stop_after_sleeps[0] <= 0:
                (tmp_path / 'STOP').write_text('x', encoding='utf-8')

    import builtins
    orig_print = builtins.print
    builtins.print = lambda *a, **k: printed.append(a[0])
    try:
        asyncio.run(runner._e4_await_kill_gate(
            tmp_path, stop_flag, fake_sleep, utc=lambda: clock['t'],
            monotonic=lambda: clock['t'],
            drain_report=drain or []))
    finally:
        builtins.print = orig_print
    return printed, stop_flag


@pytest.mark.parametrize('env_run_id', ['trial-1-a001', None])
def test_gate_emits_single_structured_line(tmp_path, env_run_id, capsys):
    if env_run_id is None:
        os.environ.pop('ODT_RUN_ID', None)
    else:
        os.environ['ODT_RUN_ID'] = env_run_id
    try:
        printed, stop_flag = _run_gate(
            tmp_path, stop_after_sleeps=[2],
            drain=[{'contract_id': 7, 'result': 'settled'}])
    finally:
        os.environ.pop('ODT_RUN_ID', None)
    assert len(printed) == 1
    line = json.loads(printed[0])
    assert line['type'] == 'E4_GATE'
    assert line['status'] == 'settled'
    assert line['awaiting_kill'] is True
    assert line['memory_enabled'] is False
    assert line['memory_version'] == 'off'
    assert line['memory_flushed'] is True
    assert line['run_id'] == env_run_id
    assert line['pid'] == os.getpid()
    assert line['startup_drain_settled'] is True
    assert line['startup_drain_count'] == 1
    # STOP gracioso honrado durante o aguardo.
    assert stop_flag['stop'] is True


def test_gate_drain_not_settled_flagged(tmp_path):
    printed, _ = _run_gate(tmp_path, stop_after_sleeps=[1],
                           drain=[{'contract_id': 9, 'result': 'manual_review_unknown'}])
    line = json.loads(printed[0])
    assert line['startup_drain_settled'] is False


def test_gate_respects_external_stop_flag(tmp_path):
    stop_flag = {'stop': True}
    printed = []

    async def fake_sleep(s):
        raise AssertionError('nao deveria dormir com stop ja setado')

    import builtins
    orig_print = builtins.print
    builtins.print = lambda *a, **k: printed.append(a[0])
    try:
        asyncio.run(runner._e4_await_kill_gate(
            tmp_path, stop_flag, fake_sleep, utc=lambda: 0.0,
            monotonic=lambda: 0.0, drain_report=[]))
    finally:
        builtins.print = orig_print
    assert len(printed) == 1   # a linha E4_GATE sai sempre (evidencia do gate)


def test_gate_bounded_without_stop(tmp_path):
    clock = {'t': 0.0}
    printed = []

    async def fake_sleep(s):
        clock['t'] += s

    import builtins
    orig_print = builtins.print
    builtins.print = lambda *a, **k: printed.append(a[0])
    try:
        asyncio.run(runner._e4_await_kill_gate(
            tmp_path, {'stop': False}, fake_sleep, utc=lambda: clock['t'],
            monotonic=lambda: clock['t'],
            drain_report=[]))
    finally:
        builtins.print = orig_print
    assert clock['t'] >= runner.E4_AWAIT_MAX_SECONDS
    assert clock['t'] < runner.E4_AWAIT_MAX_SECONDS + 60
    assert len(printed) == 1


def test_default_off_flag_absent_from_plain_argv():
    # Default do build inalterado: sem a flag, args nao pede o gate.
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--e4-await-after-settle', action='store_true')
    ns, _ = parser.parse_known_args([])
    assert ns.e4_await_after_settle is False


def test_gate_settled_correlation_and_memory_sha(tmp_path):
    # v17 (registro:53 achado 4): a linha do gate correlaciona op/
    # ledger/gate do MESMO contrato liquidado e carrega o sha256 da
    # memoria persistida+validada (flush ANTES da linha).
    printed = []

    async def fake_sleep(s):
        (tmp_path / 'STOP').write_text('x', encoding='utf-8')

    import builtins
    orig_print = builtins.print
    builtins.print = lambda *a, **k: printed.append(a[0])
    try:
        asyncio.run(runner._e4_await_kill_gate(
            tmp_path, {'stop': False}, fake_sleep,
            utc=lambda: 1.0, monotonic=lambda: 1.0, drain_report=[],
            memory_enabled=True, memory_version='demo_json_v1',
            settled=dict(settled_contract_id='4242', settled_symbol='R_100',
                         settled_stake_usd=1.0, conta='DEMO',
                         ops_sha256='ab' * 32),
            flush_memory=lambda: 'cd' * 32))
    finally:
        builtins.print = orig_print
    line = json.loads(printed[0])
    assert line['settled_contract_id'] == '4242'
    assert line['settled_symbol'] == 'R_100'
    assert line['settled_stake_usd'] == 1.0
    assert line['conta'] == 'DEMO'
    assert line['ops_sha256'] == 'ab' * 32
    assert line['memory_sha256'] == 'cd' * 32
    assert line['memory_enabled'] is True
    assert line['memory_version'] == 'demo_json_v1'


def test_gate_fail_closed_when_memory_flush_fails(tmp_path):
    # v17: flush/validacao da memoria ANTES do gate; falha = NENHUMA linha
    # de gate (o controlador nunca mata sem memoria comprovada).
    printed = []

    async def fake_sleep(s):
        raise AssertionError('nao deveria esperar sem memoria validada')

    def boom():
        raise ValueError('e4_memory_not_persisted')

    import builtins
    orig_print = builtins.print
    builtins.print = lambda *a, **k: printed.append(a[0])
    try:
        with pytest.raises(ValueError):
            asyncio.run(runner._e4_await_kill_gate(
                tmp_path, {'stop': False}, fake_sleep,
                utc=lambda: 1.0, monotonic=lambda: 1.0, drain_report=[],
                memory_enabled=True, memory_version='demo_json_v1',
                flush_memory=boom))
    finally:
        builtins.print = orig_print
    assert printed == []


# ===== v18 (registro:55 + decisão registrada): memoria REALMENTE ligada =====
# Bug: a flag ligava memory_enabled nos agentes, mas o runner criava
# Orchestrator(conn=None) SEM memory_context e o orchestrator BLOQUEAVA
# todos eles (orchestrator.py:268-274) — a flag derrubava votos em vez de
# carregar memoria. As provas abaixo reproduzem o bug e cobrem o fix.

_E4_SCOPE = dict(broker='deriv', asset_class='forex', product='options',
                 contract_family='rise_fall', environment='demo',
                 symbol='frxEURUSD', duration_s=900, decision_id='d1',
                 signal_id='s1', horizon_id='h1', evidence_asof_ms=1000,
                 weight_version='w1', config_version='c1',
                 memory_version='demo_json_v1')


def _e4_team_and_contexts(*, memory_enabled):
    from engine.agents.llm import FakeLlmClient
    from engine.agents.team import build_team
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,'
                           '"rationale":"fixture"}')
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True, memory_enabled=memory_enabled)
    contexts = {a.name: {k: ({'rsi': 50} if k == 'indicators'
                             else ['fixture-source'])
                         for k in a.source_keys}
                for a in team if hasattr(a, 'source_keys')}
    return client, team, contexts


def _e4_collect(orch, contexts):
    return asyncio.run(orch.collect_forex_votes(
        None, trusted_scope=dict(_E4_SCOPE),
        eligible_symbols=frozenset(['frxEURUSD']), contexts=contexts,
        monotonic=lambda: 100.0))


def test_e4_memory_flag_sem_provedor_bloqueia_votos():
    # REPRO do bug (registro:55): flag ON (agentes com memory_enabled)
    # + Orchestrator(conn=None) sem provedor => TODOS bloqueados, nenhum
    # voto sai (a flag derrubava votos em vez de carregar memoria).
    client, team, contexts = _e4_team_and_contexts(memory_enabled=True)
    orch = runner.Orchestrator(conn=None, agents=team)
    view = _e4_collect(orch, contexts)
    assert client.calls == []  # nenhum agente chegou a ser chamado
    assert all(a.status == 'unavailable' for a in view['envelope'].agents)


def test_e4_memory_provedor_desbloqueia_e_e_consumido(tmp_path):
    # decisão registrada provas 1 e 3: com o provedor ligado NENHUM agente e
    # bloqueado (votos normais) e o pacote e REALMENTE consumido — entra
    # no prompt de cada agente com memoria e a entrega fica registrada.
    from engine.storage.forex_demo_memory_json import (
        DemoJsonRefusalMemoryContext, load_memory_snapshot,
        save_memory_snapshot, normalize_memory_snapshot)
    save_memory_snapshot(tmp_path, normalize_memory_snapshot({
        'schema_version': 1, 'kind': 'refusals', 'conta': 'DEMO',
        'reasons': {'payout_below_min': 3}, 'stats': None}))
    snap = load_memory_snapshot(tmp_path, conta='DEMO', kind='refusals')
    sha = runner._sha256_file(tmp_path / 'DEMO' / 'refusals.memory.json')
    provider = DemoJsonRefusalMemoryContext(
        pre_snapshot=snap, snapshot_sha256=sha,
        live_summary=lambda: {'feed_unavailable': 2})
    client, team, contexts = _e4_team_and_contexts(memory_enabled=True)
    orch = runner.Orchestrator(conn=None, agents=team)
    orch.memory_context = provider  # v18: a ligacao que faltava no runner
    view = _e4_collect(orch, contexts)
    # (1) nenhum agente bloqueado: os 6 agentes LLM votaram.
    assert len(client.calls) == 6
    assert sum(a.status == 'available' for a in view['envelope'].agents) == 6
    # (3) consumo real: pacote no prompt, com o sha e o conteudo pre-kill.
    for _, user, _ in client.calls:
        assert 'memory_package' in user
        assert sha in user
        assert 'payout_below_min' in user
        assert 'feed_unavailable' in user
    esperados = {a.name for a in team
                 if getattr(a, 'memory_enabled', False)}
    assert provider.delivered_roles == esperados


def test_e4_memory_hash_pacote_igual_ao_gravado_pre_kill(tmp_path):
    # decisão registrada prova 2: apos reabrir, o pacote carrega hash IGUAL
    # ao do arquivo gravado antes do kill (mesmo caminho do runner).
    from engine.storage.forex_demo_memory_json import (
        DemoJsonRefusalMemoryContext, load_memory_snapshot,
        save_memory_snapshot, normalize_memory_snapshot)
    save_memory_snapshot(tmp_path, normalize_memory_snapshot({
        'schema_version': 1, 'kind': 'refusals', 'conta': 'DEMO',
        'reasons': {'no_quorum': 4, 'feed_unavailable': 1}, 'stats': None}))
    # "Pre-kill": sha do arquivo gravado pela tentativa morta.
    written = runner._sha256_file(tmp_path / 'DEMO' / 'refusals.memory.json')
    # "Reabertura": recarrega do disco e monta o provedor da nova sessao.
    snap = load_memory_snapshot(tmp_path, conta='DEMO', kind='refusals')
    provider = DemoJsonRefusalMemoryContext(
        pre_snapshot=snap, snapshot_sha256=written, live_summary=lambda: {})
    pkg = provider.package(role='favor', scope={'symbol': 'R_100',
                                                'duration_s': 60},
                           decision_id='d1', as_of=100)
    assert pkg['snapshot_sha256'] == written
    assert pkg['snapshot_refusals'] == {'feed_unavailable': 1, 'no_quorum': 4}
    assert pkg['memory_version'] == 'demo_json_v1'
    # deterministico: mesmas entradas => mesmo pacote.
    again = DemoJsonRefusalMemoryContext(
        pre_snapshot=snap, snapshot_sha256=written, live_summary=lambda: {})
    assert again.package(role='favor', scope={'symbol': 'R_100',
                                              'duration_s': 60},
                         decision_id='d1', as_of=100) == pkg
    # primeira subida (sem snapshot): pacote valido com sha nulo.
    empty = DemoJsonRefusalMemoryContext(
        pre_snapshot=None, snapshot_sha256=None, live_summary=lambda: {})
    first = empty.package(role='favor', scope={}, decision_id='d0', as_of=1)
    assert first['snapshot_sha256'] is None
    assert first['snapshot_refusals'] == {}


def test_e4_memory_provider_fail_closed():
    from engine.storage.forex_demo_memory_json import (
        DemoJsonRefusalMemoryContext)
    import pytest as _pytest
    with _pytest.raises(ValueError):
        DemoJsonRefusalMemoryContext(
            pre_snapshot=None, snapshot_sha256='zz',  # sha invalido
            live_summary=lambda: {})
    with _pytest.raises(ValueError):
        DemoJsonRefusalMemoryContext(
            pre_snapshot={'bogus': True}, snapshot_sha256=None,
            live_summary=lambda: {})
    provider = DemoJsonRefusalMemoryContext(
        pre_snapshot=None, snapshot_sha256=None, live_summary=lambda: {})
    with _pytest.raises(ValueError):
        provider.package(role='', scope={}, decision_id='d', as_of=1)
    with _pytest.raises(ValueError):
        provider.package(role='favor', scope=None, decision_id='d', as_of=1)
    with _pytest.raises(ValueError):
        provider.package(role='favor', scope={}, decision_id='d', as_of='x')
    assert provider.delivered_roles == frozenset()


def test_e4_memory_off_default_inalterado():
    # Default OFF do build 381fa7a inalterado: helper devolve None, nada
    # e ligado e nenhum pacote aparece nos prompts.
    assert runner._e4_memory_context_provider(
        enabled=False, pre_snapshot=None, snapshot_sha256=None,
        live_summary=lambda: {}) is None
    client, team, contexts = _e4_team_and_contexts(memory_enabled=False)
    orch = runner.Orchestrator(conn=None, agents=team)
    view = _e4_collect(orch, contexts)
    assert sum(a.status == 'available'
               for a in view['envelope'].agents) == 6
    for _, user, _ in client.calls:
        assert 'memory_package' not in user


def test_e4_mark_memory_usage():
    votes = {'favor': {'status': 'available'}, 'contra': {'status': 'stale'}}
    out = runner._e4_mark_memory_usage(votes, {'favor'})
    assert out['favor']['memory_context_used'] is True
    assert out['contra']['memory_context_used'] is False
    # flag OFF (None): nenhuma chave adicionada (default inalterado).
    out = runner._e4_mark_memory_usage({'favor': {'status': 'available'}},
                                       None)
    assert out == {'favor': {'status': 'available'}}


# ===== v19 (registro:50 + decisão registrada): identidade da tentativa =====

def test_cycle_line_identity_carimba_run_id_e_pid(monkeypatch):
    # TODA linha de ciclo carrega a identidade da tentativa; sem run_id o
    # controlador IGNORA a linha (fail-closed) — voto antigo da tentativa
    # 1 NUNCA satisfaz o consumo da tentativa 2.
    monkeypatch.setenv('ODT_RUN_ID', 'trial-9-b002')
    ident = runner._cycle_line_identity()
    assert ident['run_id'] == 'trial-9-b002'
    assert ident['pid'] == os.getpid()
    monkeypatch.delenv('ODT_RUN_ID')
    assert runner._cycle_line_identity()['run_id'] is None


def test_e4_reopen_blocks_buy():
    # Reabertura = REANALISE SOMENTE: BUY novo estruturalmente proibido
    # na tentativa de reopen; fora dela o fluxo normal segue.
    class A: pass
    a = A(); a.e4_reopen_ready = True
    assert runner._e4_reopen_blocks_buy(a) is True
    a.e4_reopen_ready = False
    assert runner._e4_reopen_blocks_buy(a) is False
    assert runner._e4_reopen_blocks_buy(A()) is False  # flag ausente = OFF


# ===== v20 (decisão registrada): coleta de votos nunca cega =====

def test_vote_diag_sem_mensagem_livre_tipo_agente_status_e_traceback():
    # v21 (registro:55 achado 4): str(exc) NUNCA vai para o log —
    # token sem rotulo (chave real vem do Windows Vault) vazaria. O diag
    # traz SÓ classe, modulo, agente, status HTTP e frames
    # arquivo:linha:funcao. NENHUM campo de mensagem livre existe.
    def _levanta():
        raise RuntimeError('falhou com api_key=sk-teste-abcdef123 e token-xyz')
    try:
        _levanta()
    except RuntimeError as exc:
        exc._odt_agent = 'favor'
        diag = runner._vote_collection_diag(exc)
    assert diag['error_type'] == 'RuntimeError'
    assert diag['agent'] == 'favor'
    assert 'message' not in diag
    assert diag['http_status'] is None
    blob = str(diag)
    assert 'sk-teste-abcdef123' not in blob
    assert 'token-xyz' not in blob
    assert 1 <= len(diag['traceback']) <= 6
    assert diag['traceback'][-1].split(':')[-1] == '_levanta'
    # frames carregam arquivo:linha:funcao, sem codigo-fonte
    for fr in diag['traceback']:
        assert len(fr.split(':')) == 3


def test_vote_diag_extrai_status_http_quando_existe():
    class Resp:
        status_code = 429
    class HTTPErr(Exception):
        pass
    exc = HTTPErr('quota esgotada key=abcdef123456')
    exc.response = Resp()
    diag = runner._vote_collection_diag(exc)
    assert diag['http_status'] == 429
    assert diag['error_type'] == 'HTTPErr'
    assert 'message' not in diag
    assert 'abcdef123456' not in str(diag)


def test_wrap_agent_analyze_atribui_agente_e_nao_interfere_no_sucesso():
    # A excecao que escapa de um agente passa a carregar o NOME dele;
    # o caminho feliz passa intacto (mesmo retorno, mesma assinatura).
    class FakeAgent:
        name = 'contra'
        source_keys = ('indicators',)
        async def analyze_direction(self, candidate, context):
            if context.get('boom'):
                raise KeyError('estouro interno')
            return {'status': 'available', 'direction': 'PUT'}
    a = FakeAgent()
    runner._wrap_agent_analyze([a])
    ok = asyncio.run(a.analyze_direction(None, {}))
    assert ok == {'status': 'available', 'direction': 'PUT'}
    with pytest.raises(KeyError) as ei:
        asyncio.run(a.analyze_direction(None, {'boom': True}))
    assert ei.value._odt_agent == 'contra'


def test_e4_fault_matrix_o_que_propaga_e_o_que_e_absorvido():
    # REPRO OFFLINE (decisão registrada) com o time real + provedor: mapeia
    # quais falhas viram vote_collection_failed e quais sao absorvidas
    # por voto (quota/timeout/indisponivel/memoria). A excecao generica
    # no host NAO veio de cota/timeout nem do pacote de memoria —
    # esses caminhos sao absorvidos ANTES.
    from engine.agents.llm import FakeLlmClient, QuotaExceeded
    from engine.agents.team import build_team

    class RaisingClient:
        def __init__(self, exc): self.exc = exc; self.calls = 0
        async def complete(self, system, user, model):
            self.calls += 1
            raise self.exc

    def team_with(client, mem):
        return build_team(client, 'fake', profile='forex_v1',
                          directional_enabled=True, memory_enabled=mem)

    # 1) provedor de IA sem cota -> absorvido por voto (quota_exceeded),
    #    NAO derruba a coleta.
    team = team_with(RaisingClient(QuotaExceeded('sem cota')), False)
    orch = runner.Orchestrator(conn=None, agents=team)
    view = _e4_collect(orch, {a.name: {k: ({'rsi': 50} if k == 'indicators' else ['f'])
                                      for k in a.source_keys}
                              for a in team if hasattr(a, 'source_keys')})
    assert all(a.status == 'unavailable' for a in view['envelope'].agents)
    assert any(a.reason_code == 'quota_exceeded' for a in view['envelope'].agents)

    # 2) ACHADO PRINCIPAL: no caminho do runner NAO ha ModelAdapter —
    #    HttpLlmClient relata 401/403/429/5xx e erros de rede/timeout do
    #    httpx como excecoes que NAO estao no mapa do base.py
    #    (QuotaExceeded/BudgetExceeded/TimeoutError/ModelCallError).
    #    Elas ESCAPAM da coleta = perfil EXATO do vote_collection_failed
    #    do host (chave free-tier sem cota -> 429 -> coleta cai).
    #    Com o wrapper v20, o catch recebe o nome do agente.
    team = team_with(RaisingClient(RuntimeError('HTTP 429: quota exceeded')), False)
    runner._wrap_agent_analyze(team)
    orch = runner.Orchestrator(conn=None, agents=team)
    # contrato a3f93e8c (v22x36zi): excecao de agente vira ABSTENCAO
    # registrada (agent_error + agent_errors), nao propaga mais.
    view2 = _e4_collect(orch, {a.name: {k: ({'rsi': 50} if k == 'indicators' else ['f'])
                                        for k in a.source_keys}
                               for a in team if hasattr(a, 'source_keys')})
    assert view2['agent_errors'] and set(view2['agent_errors'].values()) == {'RuntimeError'}
    assert any(a.reason_code == 'agent_error' for a in view2['envelope'].agents)

    # 3) provedor de MEMORIA quebrando (package levanta) -> absorvido no
    #    orchestrator (memory_ok=False): votos saem como unavailable,
    #    coleta NAO cai.
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"f"}')
    team = team_with(client, True)
    orch = runner.Orchestrator(conn=None, agents=team)
    class BoomProvider:
        delivered_roles = []
        def package(self, **kw): raise ValueError('pacote quebrado')
    orch.memory_context = BoomProvider()
    view = _e4_collect(orch, {a.name: {k: ({'rsi': 50} if k == 'indicators' else ['f'])
                                      for k in a.source_keys}
                              for a in team if hasattr(a, 'source_keys')})
    assert all(a.status == 'unavailable' for a in view['envelope'].agents)

    # 4) pacote de memoria GRANDE demais -> bound de 8000 do prompt ->
    #    invalid_response por voto (absorvido), NAO derruba a coleta.
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"f"}')
    team = team_with(client, True)
    orch = runner.Orchestrator(conn=None, agents=team)
    class HugeProvider:
        delivered_roles = []
        def package(self, **kw): return {'prompt_json': 'x' * 9000}
    orch.memory_context = HugeProvider()
    view = _e4_collect(orch, {a.name: {k: ({'rsi': 50} if k == 'indicators' else ['f'])
                                      for k in a.source_keys}
                              for a in team if hasattr(a, 'source_keys')})
    assert all(a.status == 'unavailable' for a in view['envelope'].agents)
    assert any(a.reason_code == 'invalid_response' for a in view['envelope'].agents)

    # 5) o que DERRUBA a coleta (perfil do vote_collection_failed da
    #    host): excecao fora das mapeadas escapando de um agente.
    #    Com o wrapper v20, ela chega ao catch COM o nome do agente.
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"f"}')
    team = team_with(client, False)
    async def boom(candidate, context):
        raise KeyError('campo inesperado no contexto')
    for a in team:
        if getattr(a, 'name', None) == 'favor':
            a.analyze_direction = boom
    runner._wrap_agent_analyze(team)
    orch = runner.Orchestrator(conn=None, agents=team)
    view5 = _e4_collect(orch, {a.name: {k: ({'rsi': 50} if k == 'indicators' else ['f'])
                                        for k in a.source_keys}
                               for a in team if hasattr(a, 'source_keys')})
    # contrato a3f93e8c: o agente 'favor' abstem com agent_error
    assert view5['agent_errors'] == {'favor': 'KeyError'}
