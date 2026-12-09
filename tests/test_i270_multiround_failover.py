"""Issue #270 (decisão registrada 09/12, ordens 06:52 + 08:10): failover do
multiround_debate.

CAUSA RAIZ (provada no código):
(a) os agentes internos do debate (debaters.py FavorAgent/ContraAgent e
    synthesis.py SynthesisAgent) chamam client.complete SEM agent= — o
    papel nunca ganha a ORDEM da cadeia (ODT_POLICY_CADEIA ja lista
    multiround_debate nos pacotes 5/7) e, com rotas anteriores em
    cooldown, cai direto no openrouter;
(b) o parse do voto acontece FORA do failover (parse_vote_json no
    debater/synthesis): 200 com conteudo invalido mata a chamada sem
    tentar a rota seguinte — o log do DRY mostra exatamente isso
    (openrouter lightning, status 200, conteudo invalido, 21-23s).

Fix (opt-in ODT_MULTIRROUND_CADEIA=1, legado byte-identico sem a env):
rotulo agent='multiround_debate' nas chamadas internas (cadeia do papel
+ timeout por elo ODT_MULTIRROUND_TIMEOUT_ROTA_S ~8s) e parse invalido
dispara complete_after_invalid ate voto util ou ModelUnavailable.
Sem criar modulo novo: helper vive em engine/agents/llm.py."""
import asyncio

import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents.debaters import ContraAgent, FavorAgent
from engine.agents.synthesis import SynthesisAgent
from engine.agents.llm import BudgetedLlmClient


class _Spy:
    """Cliente espião: registra kwargs de complete e devolve por modelo."""

    def __init__(self, respostas):
        self.respostas = respostas
        self.calls = []

    async def complete(self, system, user, model, **kwargs):
        self.calls.append((model, kwargs))
        r = self.respostas[model]
        if isinstance(r, Exception):
            raise r
        return r


def _fc_texto(mapa):
    log = []
    cl = [type('_C', (), {
        'last_uso': None, 'last_http_status': None,
        'complete': lambda self, s, u, m, **kw: _resp(log, mapa, m)})()]
    mpc = [list(mapa.keys())]
    f = runner._FailoverLlmClient(
        cl, list(mapa.keys()), provider='groq', models_per_client=mpc)
    f.route_providers = ['groq']
    return f, log


async def _resp(log, mapa, m):
    log.append(m)
    return mapa[m]


VOTO_OK_2 = '{"approve":true,"confidence":0.6,"rationale":"rota2 ok"}'
CTX = {'fechamentos': {'eligible': ['x']}}


# --- causa raiz (a): rotulo de agente na chamada ---

def test_debater_passa_agent_multiround_com_env(monkeypatch):
    monkeypatch.setenv('ODT_MULTIRROUND_CADEIA', '1')
    spy = _Spy({'m1': '{"approve":true,"confidence":0.5,"rationale":"ok"}'})
    vote = asyncio.run(FavorAgent(spy, 'm1').analyze(None, dict(CTX)))
    assert vote.approve is True
    assert spy.calls[0][1].get('agent') == 'multiround_debate'


def test_synthesis_passa_agent_multiround_com_env(monkeypatch):
    monkeypatch.setenv('ODT_MULTIRROUND_CADEIA', '1')
    spy = _Spy({'m1': '{"approve":false,"confidence":0.5,"rationale":"ok"}'})
    vote = asyncio.run(SynthesisAgent(spy, 'm1').analyze(None, dict(CTX)))
    assert vote.approve is False
    assert spy.calls[0][1].get('agent') == 'multiround_debate'


def test_debater_sem_env_NAO_passa_agent_legado(monkeypatch):
    monkeypatch.delenv('ODT_MULTIRROUND_CADEIA', raising=False)
    spy = _Spy({'m1': '{"approve":true,"confidence":0.5,"rationale":"ok"}'})
    asyncio.run(FavorAgent(spy, 'm1').analyze(None, dict(CTX)))
    assert 'agent' not in spy.calls[0][1]  # legado byte-identico


# --- causa raiz (b): parse invalido FORA do failover ---

def test_parse_invalido_no_debate_dispara_failover(monkeypatch):
    monkeypatch.setenv('ODT_MULTIRROUND_CADEIA', '1')
    f, log = _fc_texto({'m1': 'nao-e-json', 'm2': VOTO_OK_2})
    vote = asyncio.run(
        FavorAgent(BudgetedLlmClient(f, 5), 'm1').analyze(None, dict(CTX)))
    # ANTES do fix: Vote(False, 0.0, 'resposta inválida da IA') sem
    # tentar a rota 2 — o bug exato do DRY.
    assert vote.approve is True
    assert vote.confidence == 0.6
    assert log == ['m1', 'm2']


def test_parse_invalido_synthesis_dispara_failover(monkeypatch):
    monkeypatch.setenv('ODT_MULTIRROUND_CADEIA', '1')
    f, log = _fc_texto({'m1': '{"approve":"talvez"}', 'm2': VOTO_OK_2})
    vote = asyncio.run(
        SynthesisAgent(BudgetedLlmClient(f, 5), 'm1').analyze(None, dict(CTX)))
    assert vote.approve is True
    assert log == ['m1', 'm2']


def test_parse_invalido_sem_env_legado_sem_failover(monkeypatch):
    monkeypatch.delenv('ODT_MULTIRROUND_CADEIA', raising=False)
    f, log = _fc_texto({'m1': 'nao-e-json', 'm2': VOTO_OK_2})
    vote = asyncio.run(
        FavorAgent(BudgetedLlmClient(f, 5), 'm1').analyze(None, dict(CTX)))
    assert vote.approve is False and vote.confidence == 0.0
    assert log == ['m1']  # legado: morre na 1a rota


def test_cadeia_toda_invalida_voto_ausencia_honesta(monkeypatch):
    monkeypatch.setenv('ODT_MULTIRROUND_CADEIA', '1')
    f, log = _fc_texto({'m1': 'lixo', 'm2': 'lixo2'})
    vote = asyncio.run(
        FavorAgent(BudgetedLlmClient(f, 5), 'm1').analyze(None, dict(CTX)))
    # esgotadas as rotas: ausencia honesta, NUNCA voto inventado
    assert vote.approve is False and vote.confidence == 0.0
    assert log == ['m1', 'm2']  # mas percorreu a cadeia


# --- timeout curto por elo (~8s) ---

def test_timeout_rota_multiround_opt_in(monkeypatch):
    monkeypatch.setenv('ODT_MULTIRROUND_TIMEOUT_ROTA_S', '8')
    assert runner._FailoverLlmClient._timeout_rota_s(
        'multiround_debate') == 8.0
    monkeypatch.setenv('ODT_MULTIRROUND_TIMEOUT_ROTA_S', 'lixo')
    assert runner._FailoverLlmClient._timeout_rota_s(
        'multiround_debate') is None
    monkeypatch.delenv('ODT_MULTIRROUND_TIMEOUT_ROTA_S')
    assert runner._FailoverLlmClient._timeout_rota_s(
        'multiround_debate') is None


# --- ordem: sem cadeia do papel, o anel NAO joga o multiround no fim ---

def test_anel_nao_joga_multiround_no_openrouter_com_env(monkeypatch):
    monkeypatch.setenv('ODT_MULTIRROUND_CADEIA', '1')
    cl = [object(), object(), object(), object()]
    f = runner._FailoverLlmClient(
        cl, ['g', 'n', 'gm', 'o'], provider='g+n+gm+o',
        models_per_client=[['g'], ['n'], ['gm'], ['o']], anel_papeis=True)
    f.route_providers = ['groq', 'nvidia', 'gemini', 'openrouter']
    f.cadeia_papeis = None  # sem ODT_POLICY_CADEIA: ordem de montagem
    ordem = f._ordem_ki('multiround_debate')
    assert ordem == [0, 1, 2, 3]  # NUNCA [3, ...] do anel


def test_anel_legado_sem_env_intocado(monkeypatch):
    monkeypatch.delenv('ODT_MULTIRROUND_CADEIA', raising=False)
    cl = [object(), object(), object(), object()]
    f = runner._FailoverLlmClient(
        cl, ['g', 'n', 'gm', 'o'], provider='g+n+gm+o',
        models_per_client=[['g'], ['n'], ['gm'], ['o']], anel_papeis=True)
    f.route_providers = ['groq', 'nvidia', 'gemini', 'openrouter']
    # legado: sem rotulo de agente o debate chamava complete sem agent=
    # (anel nao rodava); com o papel no anel a ordem rodada e a prova da
    # causa (a) — aqui pinamos que SEM a env nada muda.
    assert f._ordem_ki('multiround_debate') == [3, 0, 1, 2]


# --- ITEM 2: ABSTAIN data-side (panel_json.py + INSERT SQLite) ---

from engine.storage import panel_json


def _sel(result=None):
    return type('S', (), {'result': result})()


def _collected_abstain():
    return {'records': {
        'analyst_news': {'status': 'unavailable', 'action': None,
                         'confidence': None,
                         'reason_code': 'no_fresh_news'},
        'favor': {'status': 'available', 'action': 'CALL',
                  'confidence': 0.7},
        'contra': {'status': 'unavailable', 'action': None,
                   'reason_code': 'invalid_parse'},
    }}


def test_abstain_campo_opcional_no_panel_json(tmp_path):
    p = str(tmp_path / 'p.json')
    panel_json.append_panel_cycle_json(
        p, symbol='frxEURUSD', epoch=123, collected=_collected_abstain(),
        selection=_sel(), version='t')
    votos = {v['agent']: v
             for v in panel_json.read_panel_cycles_json(
                 p)['cycles'][0]['votes']}
    # abstencao marcada com rotulo proprio (hoje seria so approve=0/conf=0)
    assert votos['analyst_news']['abstain'] == 1
    assert votos['analyst_news']['abstain_reason'] == 'no_fresh_news'
    # compat: os campos ANTIGOS seguem identicos
    assert votos['analyst_news']['approve'] == 0
    assert votos['analyst_news']['confidence'] == 0.0
    # voto normal sem o campo; falha de LLM NAO e abstain
    assert 'abstain' not in votos['favor']
    assert 'abstain' not in votos['contra']


def test_panel_json_linhas_antigas_sem_campo_validas(tmp_path):
    import json
    p = str(tmp_path / 'p.json')
    antigo = {'schema': panel_json.SCHEMA, 'cycles': [
        {'seq': 1, 'symbol': 'frxEURUSD', 'epoch': 100,
         'votes': [{'agent': 'favor', 'approve': 1, 'confidence': 0.5,
                    'rationale': 'x'}],
         'decision': {'direction': 'CALL', 'approved': 1, 'stake': 0,
                      'reasons': ['v']}}]}
    with open(p, 'w', encoding='utf-8') as fh:
        json.dump(antigo, fh)
    dados = panel_json.read_panel_cycles_json(p)
    # linha antiga (sem o campo) le intacta
    assert dados['cycles'][0]['votes'][0] == antigo['cycles'][0]['votes'][0]
    # a borda antiga NUNCA duplica no append
    assert panel_json.append_panel_cycle_json(
        p, symbol='frxEURUSD', epoch=100, collected={'records': {}},
        selection=_sel(), version='t') is None


def _db_migrado(tmp_path):
    import sqlite3
    from pathlib import Path
    from engine.storage.migracoes import aplica_migracoes
    schema = (Path(__file__).resolve().parent / 'fixtures'
              / 'omni_live_schema.sql')
    db = tmp_path / 't.db'
    conn = sqlite3.connect(str(db), isolation_level=None)
    conn.executescript(schema.read_text(encoding='utf-8'))
    conn.commit()
    aplica_migracoes(conn, str(db), backup=False)
    return conn


# --- ordem 07:56: reason_code de quota e timeout SEPARADOS e testados ---

class _CliErro:
    def __init__(self, exc):
        self.exc = exc
        self.last_uso = None

    async def complete(self, system, user, model, **kw):
        raise self.exc


def _agente_favor(client):
    from engine.agents.base import DirectionalAgent
    inner = type('_I', (), {'name': 'favor',
                            'analyze': lambda self, c, x: None})()
    return DirectionalAgent(inner, client, 'm1',
                            system_prompt='voce vota em JSON',
                            source_keys=('fechamentos',),
                            tolerant_parse=False,
                            retry_invalid_response=False)


def test_reason_code_quota_separado():
    from engine.agents.llm import QuotaExceeded
    view = asyncio.run(_agente_favor(_CliErro(QuotaExceeded('cota')))
                       .analyze_direction(
                           None, {'fechamentos': {'eligible': ['x']}}))
    assert view['status'] == 'unavailable'
    assert view['reason_code'] == 'quota_exceeded'
    assert view['direction'] is None


def test_reason_code_timeout_separado():
    view = asyncio.run(_agente_favor(_CliErro(TimeoutError()))
                       .analyze_direction(
                           None, {'fechamentos': {'eligible': ['x']}}))
    assert view['status'] == 'unavailable'
    assert view['reason_code'] == 'timeout'
    assert view['direction'] is None
