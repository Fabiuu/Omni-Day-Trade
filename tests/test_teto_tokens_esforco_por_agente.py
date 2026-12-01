"""ODT_TETO_TOKENS_AGENTE / ODT_ESFORCO_AGENTE (opt-in, default OFF):
so reduz max_tokens e ajusta reasoning_effort por agente via clone."""
import asyncio

import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents.llm import HttpLlmClient


class _Rec(HttpLlmClient):
    vistos = []

    async def complete(self, system, user, model):
        p = self._payload(model, system, user)
        _Rec.vistos.append((p.get('max_tokens'), p.get('reasoning_effort')))
        return '{}'


def _f(max_tokens=1024, esforco='medium'):
    c = _Rec(provider='groq', api_key='k', base_url='http://x',
             request_timeout_s=5.0, cache_enabled=False,
             max_tokens=max_tokens, reasoning_effort=esforco)
    return c, runner._FailoverLlmClient([c], ['m'], provider='groq')


def test_parse_e_invalidos():
    assert runner.tetos_tokens_por_agente({}) == {}
    assert runner.tetos_tokens_por_agente(
        {'ODT_TETO_TOKENS_AGENTE': 'favor=300, synthesis=512'}) == {
        'favor': 300, 'synthesis': 512}
    assert runner.esforco_por_agente(
        {'ODT_ESFORCO_AGENTE': 'favor=low'}) == {'favor': 'low'}
    for raw in ('x=300', 'favor=10', 'favor=99999', 'favor=a', 'favor'):
        with pytest.raises(ValueError):
            runner.tetos_tokens_por_agente({'ODT_TETO_TOKENS_AGENTE': raw})
    with pytest.raises(ValueError):
        runner.esforco_por_agente({'ODT_ESFORCO_AGENTE': 'favor=max'})


def test_ausente_cliente_intacto(monkeypatch):
    monkeypatch.delenv('ODT_TETO_TOKENS_AGENTE', raising=False)
    monkeypatch.delenv('ODT_ESFORCO_AGENTE', raising=False)
    c, f = _f()
    assert f._cliente_do_papel(0, 'favor') is c


def test_so_reduz_nunca_sobe_e_so_o_agente_alvo(monkeypatch):
    monkeypatch.setenv('ODT_TETO_TOKENS_AGENTE', 'favor=300,contra=4096')
    monkeypatch.setenv('ODT_ESFORCO_AGENTE', 'favor=low')
    _Rec.vistos = []
    c, f = _f(1024, 'medium')
    for ag in ('favor', 'contra', 'synthesis'):
        asyncio.run(f.complete('s', 'u', 'm', agent=ag))
    assert _Rec.vistos == [(300, 'low'), (1024, 'medium'),
                           (1024, 'medium')]
    assert c._max_tokens == 1024 and c._reasoning_effort == 'medium'


def test_teto_efetivo_e_min_env_cliente_multiround(monkeypatch):
    # efetivo = min(env, cliente, teto do papel); nunca maior que o do
    # cliente quando a env esta ligada.
    casos = [  # (cliente, env, efetivo esperado)
        (400, 512, 400),     # env acima do cliente: fica o cliente
        (400, 256, 256),     # env abaixo: reduz
        (1024, 512, 512),
        (3000, 2500, 2048),  # min com o teto do papel (2048)
        (400, 4096, 400),    # env alta nunca sobe nada
    ]
    for cli, env, esperado in casos:
        monkeypatch.setenv('ODT_TETO_TOKENS_AGENTE',
                           'multiround_debate=%d' % env)
        _Rec.vistos = []
        c, f = _f(cli, 'low')
        asyncio.run(f.complete('s', 'u', 'm', agent='multiround_debate'))
        assert _Rec.vistos[0][0] == esperado, (cli, env)
        assert _Rec.vistos[0][0] <= cli
        assert c._max_tokens == cli
    # sem env: legado (o teto do papel sobe o cliente), intacto
    monkeypatch.delenv('ODT_TETO_TOKENS_AGENTE')
    _Rec.vistos = []
    c, f = _f(400, 'low')
    asyncio.run(f.complete('s', 'u', 'm', agent='multiround_debate'))
    assert _Rec.vistos[0][0] == runner.TETO_TOKENS_PAPEL['multiround_debate']


def test_fake_e_valor_invalido_ficam_intactos(monkeypatch):
    class Fake:
        async def complete(self, system, user, model):
            return '{}'
    monkeypatch.setenv('ODT_TETO_TOKENS_AGENTE', 'favor=300')
    fk = Fake()
    f = runner._FailoverLlmClient([fk], ['m'], provider='groq')
    assert f._cliente_do_papel(0, 'favor') is fk
    monkeypatch.setenv('ODT_TETO_TOKENS_AGENTE', 'lixo')
    c, f2 = _f()
    assert f2._cliente_do_papel(0, 'favor') is c
