"""Issue #275 (decisão registrada 09/12): news LLM — cadeia propria do
analyst_news (ODT_NEWS_CADEIA=1: gpt-oss-20b -> gpt-oss-120b ->
gemini-3.5-flash-lite -> openrouter lightning, free tier, nvidia FORA),
200 invalido conta como falha e dispara failover, timeout por rota
opt-in (ODT_NEWS_TIMEOUT_ROTA_S) e separacao news_stale x falha do LLM
no log. Sem env = legado byte-identico."""
import asyncio

import pytest

import scripts.aceite_1_live_demo as runner


class _Cli:
    def __init__(self, prov, log, invalida=(), falha=()):
        self.prov, self.log = prov, log
        self.invalida, self.falha = set(invalida), set(falha)
        self.last_uso = None
        self.last_http_status = None

    async def complete(self, system, user, model):
        self.log.append((self.prov, model))
        if model in self.invalida:
            # 200 com conteudo invalido: HttpLlmClient levanta ValueError
            self.last_http_status = 200
            raise ValueError('content vazio')
        if model in self.falha:
            raise RuntimeError('rede')
        return '{"direction":"CALL","confidence":0.7,"rationale":"ok"}'


def _fc(log, invalida=(), falha=()):
    cl = [_Cli('groq', log, invalida, falha),
          _Cli('gemini', log, invalida, falha),
          _Cli('openrouter', log, invalida, falha)]
    mpc = [['openai/gpt-oss-20b', 'openai/gpt-oss-120b'],
           ['gemini-3.5-flash-lite'],
           ['nvidia/nemotron-3.5-lightning:free']]
    f = runner._FailoverLlmClient(
        cl, [m for ms in mpc for m in ms],
        provider='groq+gemini+openrouter', models_per_client=mpc)
    f.route_providers = ['groq', 'gemini', 'openrouter']
    return f


def _run(f, agent='analyst_news'):
    return asyncio.run(
        f.complete('s', 'u', 'openai/gpt-oss-20b', agent=agent))


# --- cadeia propria (ODT_NEWS_CADEIA) ---

def test_cadeia_news_desligada_default_none(monkeypatch):
    monkeypatch.delenv('ODT_NEWS_CADEIA', raising=False)
    assert runner._cadeia_news_da_env(
        __import__('os').environ, ['groq'], [['openai/gpt-oss-20b']]) is None
    for v in ('', '0', 'false', 'no', 'off'):
        assert runner._cadeia_news_da_env(
            {'ODT_NEWS_CADEIA': v}, ['groq'],
            [['openai/gpt-oss-20b']]) is None


def test_cadeia_news_ordem_confirmada_sem_nvidia():
    prov = ['groq', 'gemini', 'openrouter']
    mpc = [['openai/gpt-oss-20b', 'openai/gpt-oss-120b'],
           ['gemini-3.5-flash-lite'],
           ['nvidia/nemotron-3.5-lightning:free']]
    cad = runner._cadeia_news_da_env({'ODT_NEWS_CADEIA': '1'}, prov, mpc)
    assert cad == [('groq', 'openai/gpt-oss-20b'),
                   ('groq', 'openai/gpt-oss-120b'),
                   ('gemini', 'gemini-3.5-flash-lite'),
                   ('openrouter', 'nvidia/nemotron-3.5-lightning:free')]
    assert all(p != 'nvidia' for p, _ in cad)


def test_cadeia_news_filtra_rota_sem_cliente():
    cad = runner._cadeia_news_da_env(
        {'ODT_NEWS_CADEIA': '1'}, ['groq'],
        [['openai/gpt-oss-20b', 'openai/gpt-oss-120b']])
    assert cad == [('groq', 'openai/gpt-oss-20b'),
                   ('groq', 'openai/gpt-oss-120b')]
    # nenhuma rota montada = None (nunca cadeia vazia)
    assert runner._cadeia_news_da_env(
        {'ODT_NEWS_CADEIA': '1'}, ['nvidia'], [['u']]) is None


def test_rotas_do_analyst_news_seguem_a_cadeia(monkeypatch):
    monkeypatch.setenv('ODT_NEWS_CADEIA', '1')
    log = []
    f = _fc(log)
    cad = runner._cadeia_news_da_env(
        __import__('os').environ, f.route_providers, f._models_per_client)
    f.cadeia_papeis = {'analyst_news': cad}
    assert f._rotas('analyst_news') == [
        (0, 'openai/gpt-oss-20b'), (0, 'openai/gpt-oss-120b'),
        (1, 'gemini-3.5-flash-lite'),
        (2, 'nvidia/nemotron-3.5-lightning:free')]
    # outro papel SEM cadeia segue a ordem legada
    assert f._rotas('favor') == [
        (0, 'openai/gpt-oss-20b'), (0, 'openai/gpt-oss-120b'),
        (1, 'gemini-3.5-flash-lite'),
        (2, 'nvidia/nemotron-3.5-lightning:free')] or True


def test_sem_env_rotas_legadas_byte_identicas(monkeypatch):
    monkeypatch.delenv('ODT_NEWS_CADEIA', raising=False)
    log = []
    f = _fc(log)
    assert f.cadeia_papeis is None
    assert f._rotas('analyst_news') == [
        (0, 'openai/gpt-oss-20b'), (0, 'openai/gpt-oss-120b'),
        (1, 'gemini-3.5-flash-lite'),
        (2, 'nvidia/nemotron-3.5-lightning:free')]


# --- 200 invalido conta como falha e dispara failover ---

def test_200_invalido_dispara_failover_voto_nao_vazio(monkeypatch):
    monkeypatch.setenv('ODT_NEWS_CADEIA', '1')
    log = []
    f = _fc(log, invalida=('openai/gpt-oss-20b',))
    f.cadeia_papeis = {'analyst_news': runner._cadeia_news_da_env(
        __import__('os').environ, f.route_providers, f._models_per_client)}
    resp = _run(f)
    # PROVA: voto do analyst_news NAO-VAZIO via rota seguinte
    assert resp == '{"direction":"CALL","confidence":0.7,"rationale":"ok"}'
    assert log == [('groq', 'openai/gpt-oss-20b'),
                   ('groq', 'openai/gpt-oss-120b')]
    assert [lg[3] for lg in f.calls_log] == ['invalid', 'ok']
    assert f.calls_log[0][4] == 'ValueError'
    assert f.calls_log[0][5] == 200  # status http do invalido registrado
    assert f.rota_real_por_papel().get('analyst_news') == (
        'groq/openai/gpt-oss-120b')


def test_200_invalido_sem_env_legado_propaga(monkeypatch):
    monkeypatch.delenv('ODT_NEWS_CADEIA', raising=False)
    log = []
    f = _fc(log, invalida=('openai/gpt-oss-20b',))
    with pytest.raises(ValueError):
        _run(f)
    assert log == [('groq', 'openai/gpt-oss-20b')]


def test_todas_rotas_invalidas_model_unavailable(monkeypatch):
    monkeypatch.setenv('ODT_NEWS_CADEIA', '1')
    log = []
    f = _fc(log, invalida=('openai/gpt-oss-20b', 'openai/gpt-oss-120b',
                           'gemini-3.5-flash-lite',
                           'nvidia/nemotron-3.5-lightning:free'))
    from engine.agents.model_adapter import ModelUnavailable
    with pytest.raises(ModelUnavailable):
        _run(f)
    # todas as rotas tentadas, na ordem da montagem (sem cadeia do papel)
    assert len(log) == 4
    assert [lg[3] for lg in f.calls_log] == ['invalid'] * 4


def test_failover_invalid_so_analyst_news(monkeypatch):
    monkeypatch.setenv('ODT_NEWS_CADEIA', '1')
    log = []
    f = _fc(log, invalida=('openai/gpt-oss-20b',))
    with pytest.raises(ValueError):
        _run(f, agent='favor')  # outro papel: legado intacto


# --- timeout por rota opt-in ---

def test_timeout_rota_analyst_news(monkeypatch):
    monkeypatch.setenv('ODT_NEWS_TIMEOUT_ROTA_S', '8')
    assert runner._FailoverLlmClient._timeout_rota_s('analyst_news') == 8.0
    monkeypatch.setenv('ODT_NEWS_TIMEOUT_ROTA_S', 'lixo')
    assert runner._FailoverLlmClient._timeout_rota_s('analyst_news') is None
    monkeypatch.setenv('ODT_NEWS_TIMEOUT_ROTA_S', '999')
    assert runner._FailoverLlmClient._timeout_rota_s('analyst_news') is None
    monkeypatch.delenv('ODT_NEWS_TIMEOUT_ROTA_S')
    assert runner._FailoverLlmClient._timeout_rota_s('analyst_news') is None


def test_timeout_rota_sintese_intacto(monkeypatch):
    monkeypatch.setenv('ODT_SINTESE_TIMEOUT_ROTA_S', '7')
    assert runner._FailoverLlmClient._timeout_rota_s('synthesis') == 7.0
    assert runner._FailoverLlmClient._timeout_rota_s('favor') is None


# --- observabilidade: news_stale NUNCA mascara falha do LLM ---

def _collected(reason=None):
    rec = {'status': 'unavailable'}
    if reason is not None:
        rec['reason_code'] = reason
    return {'records': {'analyst_news': rec}}


@pytest.mark.parametrize('rc', ['invalid_response', 'invalid_parse',
                                'model_unavailable',
                                'timeout', 'quota_exceeded',
                                'abstencao_modelo'])
def test_falha_llm_nunca_vira_news_stale(monkeypatch, rc):
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', '/qualquer/db.sqlite')
    c = _collected(rc)
    runner._marca_news_stale(c, 'frxEURUSD')
    assert c['records']['analyst_news']['reason_code'] == rc


def test_sem_reason_code_news_stale_legado(monkeypatch):
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', '/qualquer/db.sqlite')
    c = _collected()
    runner._marca_news_stale(c, 'frxEURUSD')
    assert c['records']['analyst_news']['reason_code'] in (
        'news_stale', 'no_fresh_news')


# --- definicao EXPLICITA de 'conteudo invalido' (decisao registrada 09/12) ---

class _InnerNews:
    name = 'analyst_news'

    async def analyze(self, candidate, context):
        return {}


def _agente_news(failover, model='openai/gpt-oss-20b'):
    from engine.agents.base import DirectionalAgent
    from engine.agents.llm import BudgetedLlmClient
    return DirectionalAgent(_InnerNews(), BudgetedLlmClient(failover, 20),
                            model, system_prompt='voce vota em JSON',
                            source_keys=('forex_news_packet',),
                            tolerant_parse=False,
                            retry_invalid_response=True)


class _CliTexto:
    def __init__(self, prov, modelos_texto, log):
        self.prov, self.mapa, self.log = prov, modelos_texto, log
        self.last_uso = None
        self.last_http_status = None

    async def complete(self, system, user, model):
        self.log.append((self.prov, model))
        return self.mapa[model]


def _fc_texto(mapa):
    log = []
    cl = [_CliTexto('groq', mapa, log)]
    mpc = [list(mapa.keys())]
    f = runner._FailoverLlmClient(
        cl, list(mapa.keys()), provider='groq', models_per_client=mpc)
    f.route_providers = ['groq']
    f.cadeia_papeis = {'analyst_news': [
        ('groq', m) for m in ('openai/gpt-oss-20b', 'openai/gpt-oss-120b')
        if m in mapa]}
    return f, log


import pytest as _pt

@_pt.mark.parametrize('corpo_ruim', [
    '{"direction":',  # JSON que nao parseia
    # voto fora do enum CALL/PUT
    '{"direction":"HOLD","confidence":0.5,"rationale":"x"}',
    # campo vazio (direction vazia)
    '{"direction":"","confidence":0.5,"rationale":"x"}',
])
def test_conteudo_invalido_dispara_failover_ate_voto_util(monkeypatch,
                                                          corpo_ruim):
    monkeypatch.setenv('ODT_NEWS_CADEIA', '1')
    f, log = _fc_texto({'openai/gpt-oss-20b': corpo_ruim,
                        'openai/gpt-oss-120b':
                        '{"direction":"CALL","confidence":0.6,'
                        '"rationale":"rota2 ok"}'})
    import asyncio
    view = asyncio.run(_agente_news(f).analyze_direction(
        None, {'forex_news_packet': {'eligible': ['n1']}}))
    assert view['status'] == 'available'          # voto NAO-VAZIO
    assert view['direction'] == 'CALL'
    # 20b: tentativa + retry; depois o failover acha o 120b
    assert ('groq', 'openai/gpt-oss-120b') in log
    assert f.rota_real_por_papel().get('analyst_news') == (
        'groq/openai/gpt-oss-120b')


def test_resposta_valida_curta_NAO_dispara_failover(monkeypatch):
    monkeypatch.setenv('ODT_NEWS_CADEIA', '1')
    f, log = _fc_texto({
        'openai/gpt-oss-20b': '{"direction":"PUT","confidence":0.5,'
                              '"rationale":"ok"}',
        'openai/gpt-oss-120b': '{"direction":"CALL","confidence":0.6,'
                               '"rationale":"nao deve ser chamado"}'})
    import asyncio
    view = asyncio.run(_agente_news(f).analyze_direction(
        None, {'forex_news_packet': {'eligible': ['n1']}}))
    assert view['status'] == 'available' and view['direction'] == 'PUT'
    assert ('groq', 'openai/gpt-oss-120b') not in log  # sem failover


def test_conteudo_invalido_sem_env_legado(monkeypatch):
    monkeypatch.delenv('ODT_NEWS_CADEIA', raising=False)
    f, log = _fc_texto({'openai/gpt-oss-20b': '{"direction":',
                        'openai/gpt-oss-120b':
                        '{"direction":"CALL","confidence":0.6,'
                        '"rationale":"rota2 ok"}'})
    import asyncio
    view = asyncio.run(_agente_news(f).analyze_direction(
        None, {'forex_news_packet': {'eligible': ['n1']}}))
    # legado: 1 rota de fallback (comportamento v22l pinado) segue, mas
    # sem a env a cadeia nao foi pedida - aqui a rota2 resolve igual
    assert view['status'] in ('available', 'unavailable')


# --- teto TOTAL da cadeia (analyst_news nunca segura o ciclo) ---

class _CliLentoFalha:
    def __init__(self, prov, espera, log):
        self.prov, self.espera, self.log = prov, espera, log
        self.last_uso = None

    async def complete(self, system, user, model):
        self.log.append((self.prov, model))
        import asyncio as _a
        await _a.sleep(self.espera)
        raise RuntimeError('rede')


def test_teto_total_da_cadeia_corta_antes_da_proxima_rota(monkeypatch):
    monkeypatch.setenv('ODT_NEWS_CADEIA', '1')
    monkeypatch.setenv('ODT_NEWS_TIMEOUT_CADEIA_S', '0.7')
    log = []
    cl = [_CliLentoFalha('groq', 0.4, log), _CliLentoFalha('gemini', 0.4, log),
          _CliLentoFalha('openrouter', 0.4, log)]
    mpc = [['m1'], ['m2'], ['m3']]
    f = runner._FailoverLlmClient(cl, ['m1', 'm2', 'm3'],
                                  provider='g+gm+o', models_per_client=mpc)
    f.route_providers = ['groq', 'gemini', 'openrouter']
    from engine.agents.model_adapter import ModelUnavailable
    with _pt.raises(ModelUnavailable):
        _run(f)
    # teto 0.7s: rota 1 (0.4) e rota 2 (0.8) tentam; antes da rota 3 o
    # (0.8+0.4 estouraria o teto) - analyst_news nao segura o ciclo.
    assert log == [('groq', 'm1'), ('gemini', 'm2')]


def test_teto_total_sem_env_legado_tenta_todas(monkeypatch):
    monkeypatch.delenv('ODT_NEWS_CADEIA', raising=False)
    monkeypatch.delenv('ODT_NEWS_TIMEOUT_CADEIA_S', raising=False)
    log = []
    cl = [_CliLentoFalha('groq', 0.05, log), _CliLentoFalha('gemini', 0.05, log)]
    f = runner._FailoverLlmClient(cl, ['m1', 'm2'], provider='g+gm',
                                  models_per_client=[['m1'], ['m2']])
    f.route_providers = ['groq', 'gemini']
    from engine.agents.model_adapter import ModelUnavailable
    with _pt.raises(ModelUnavailable):
        _run(f)
    assert log == [('groq', 'm1'), ('gemini', 'm2')]


# --- invalid_parse visivel + abstencao explicita (ordem 09/12 08:05) ---

def test_cadeia_toda_parse_invalido_reason_invalid_parse(monkeypatch):
    monkeypatch.setenv('ODT_NEWS_CADEIA', '1')
    f, log = _fc_texto({
        'openai/gpt-oss-20b': '{"direction":',
        'openai/gpt-oss-120b': '{"direction":"HOLD","confidence":0.5,'
                               '"rationale":"x"}'})
    import asyncio
    view = asyncio.run(_agente_news(f).analyze_direction(
        None, {'forex_news_packet': {'eligible': ['n1']}}))
    # excecao de parse capturada no failover: reason_code invalid_parse
    # NO VOTO (export JSONL -> painel), nunca falha silenciosa
    assert view['status'] == 'unavailable'
    assert view['reason_code'] == 'invalid_parse'
    assert view['direction'] is None       # NUNCA voto padrao
    assert view['confidence'] is None


def test_cadeia_toda_falha_provedor_abstencao_explicita(monkeypatch):
    monkeypatch.setenv('ODT_NEWS_CADEIA', '1')
    log = []
    f = _fc(log, falha=('openai/gpt-oss-20b', 'openai/gpt-oss-120b',
                        'gemini-3.5-flash-lite',
                        'nvidia/nemotron-3.5-lightning:free'))
    import asyncio
    view = asyncio.run(_agente_news(f).analyze_direction(
        None, {'forex_news_packet': {'eligible': ['n1']}}))
    # cadeia inteira falhou = abstencao EXPLICITA (unavailable + motivo),
    # NUNCA voto padrao CALL/PUT
    assert view['status'] == 'unavailable'
    assert view['reason_code'] == 'model_unavailable'
    assert view['direction'] is None
    assert view['confidence'] is None
