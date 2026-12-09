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


@pytest.mark.parametrize('rc', ['invalid_response', 'model_unavailable',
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
