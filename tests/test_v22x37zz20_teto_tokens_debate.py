"""v22x37zz20 (decisão registrada, item a): teto de tokens proprio SO para o
papel multiround_debate; demais papeis e clientes sem _max_tokens
ficam intactos. O cliente compartilhado nunca e mutado."""
import asyncio

import scripts.aceite_1_live_demo as runner
from engine.agents.llm import HttpLlmClient


class _Rec(HttpLlmClient):
    vistos = []

    async def complete(self, system, user, model):
        _Rec.vistos.append(self._payload(model, system, user).get('max_tokens'))
        return '{}'


def _cli(max_tokens=512):
    return _Rec(provider='nvidia', api_key='k', base_url='http://x',
                request_timeout_s=5.0, cache_enabled=False,
                max_tokens=max_tokens)


def _failover(cliente):
    return runner._FailoverLlmClient([cliente], ['m'], provider='nvidia')


def test_debate_usa_teto_proprio_e_outros_papeis_nao():
    _Rec.vistos = []
    c = _cli(512)
    f = _failover(c)
    asyncio.run(f.complete('s', 'u', 'm', agent='multiround_debate'))
    asyncio.run(f.complete('s', 'u', 'm', agent='favor'))
    asyncio.run(f.complete('s', 'u', 'm', agent='synthesis'))
    assert _Rec.vistos == [runner.TETO_TOKENS_PAPEL['multiround_debate'],
                           512, 512], _Rec.vistos
    assert runner.TETO_TOKENS_PAPEL['multiround_debate'] > 512


def test_cliente_compartilhado_nao_e_mutado():
    c = _cli(512)
    f = _failover(c)
    asyncio.run(f.complete('s', 'u', 'm', agent='multiround_debate'))
    assert c._max_tokens == 512


def test_cliente_com_teto_maior_ou_sem_atributo_fica_intacto():
    grande = _cli(2048)
    f = _failover(grande)
    assert f._cliente_do_papel(0, 'multiround_debate') is grande

    class Fake:
        async def complete(self, system, user, model):
            return '{}'
    fk = Fake()
    f2 = runner._FailoverLlmClient([fk], ['m'], provider='nvidia')
    assert f2._cliente_do_papel(0, 'multiround_debate') is fk
    assert f2._cliente_do_papel(0, 'favor') is fk


def test_clone_reusado_entre_chamadas():
    f = _failover(_cli(512))
    a = f._cliente_do_papel(0, 'multiround_debate')
    b = f._cliente_do_papel(0, 'multiround_debate')
    assert a is b
