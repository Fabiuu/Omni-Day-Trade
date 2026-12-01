"""ODT_TIMEOUT_AGENTE (opt-in, default OFF): timeout proprio por agente
via clone do cliente; ausente = cliente intacto (identico ao legado)."""
import asyncio

import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents.llm import HttpLlmClient


class _Rec(HttpLlmClient):
    vistos = []

    async def complete(self, system, user, model):
        _Rec.vistos.append(self._request_timeout_s)
        return '{}'


def _f():
    c = _Rec(provider='nvidia', api_key='k', base_url='http://x',
             request_timeout_s=12.0, cache_enabled=False, max_tokens=512)
    return c, runner._FailoverLlmClient([c], ['m'], provider='nvidia')


def test_parse_valido_e_vazio():
    assert runner.timeouts_por_agente({}) == {}
    assert runner.timeouts_por_agente(
        {'ODT_TIMEOUT_AGENTE': 'synthesis=25, favor=8.5'}) == {
        'synthesis': 25.0, 'favor': 8.5}


@pytest.mark.parametrize('raw', ['x=5', 'favor=0', 'favor=999', 'favor',
                                 'favor=abc'])
def test_parse_invalido_levanta(raw):
    with pytest.raises(ValueError):
        runner.timeouts_por_agente({'ODT_TIMEOUT_AGENTE': raw})


def test_ausente_cliente_intacto(monkeypatch):
    monkeypatch.delenv('ODT_TIMEOUT_AGENTE', raising=False)
    c, f = _f()
    assert f._cliente_do_papel(0, 'synthesis') is c


def test_ligado_so_o_agente_alvo_e_compartilhado_nao_muda(monkeypatch):
    monkeypatch.setenv('ODT_TIMEOUT_AGENTE', 'synthesis=40')
    _Rec.vistos = []
    c, f = _f()
    asyncio.run(f.complete('s', 'u', 'm', agent='synthesis'))
    asyncio.run(f.complete('s', 'u', 'm', agent='favor'))
    assert _Rec.vistos == [40.0, 12.0]
    assert c._request_timeout_s == 12.0


def test_valor_invalido_no_env_nao_derruba_chamada(monkeypatch):
    monkeypatch.setenv('ODT_TIMEOUT_AGENTE', 'lixo')
    c, f = _f()
    assert f._cliente_do_papel(0, 'favor') is c


def test_fake_sem_atributo_fica_intacto(monkeypatch):
    monkeypatch.setenv('ODT_TIMEOUT_AGENTE', 'favor=9')

    class Fake:
        async def complete(self, system, user, model):
            return '{}'
    fk = Fake()
    f = runner._FailoverLlmClient([fk], ['m'], provider='nvidia')
    assert f._cliente_do_papel(0, 'favor') is fk
