"""zz28c (decisão registrada): enable_thinking=false no template + teto 2048 so no
debate e so em rota nvidia. Outros papeis/rotas ficam intactos."""
import asyncio

import scripts.aceite_1_live_demo as runner
from engine.agents.llm import HttpLlmClient


class _Rec(HttpLlmClient):
    vistos = []

    async def complete(self, system, user, model):
        _Rec.vistos.append(self._payload(model, system, user))
        return '{}'


def _cli(prov='nvidia', max_tokens=512):
    return _Rec(provider=prov, api_key='k', base_url='http://x',
                request_timeout_s=5.0, cache_enabled=False,
                max_tokens=max_tokens, reasoning_effort='none')


def _f(cliente, prov):
    f = runner._FailoverLlmClient([cliente], ['m'], provider=prov)
    f.route_providers = [prov]
    return f


def test_debate_nvidia_manda_enable_thinking_false_e_2048():
    _Rec.vistos = []
    c = _cli()
    f = _f(c, 'nvidia')
    asyncio.run(f.complete('s', 'u', 'm', agent='multiround_debate'))
    asyncio.run(f.complete('s', 'u', 'm', agent='favor'))
    d, o = _Rec.vistos
    assert d['chat_template_kwargs'] == {'enable_thinking': False,
                                          'thinking': False}
    assert d['messages'][0]['content'].startswith('/no_think\n')
    assert not o['messages'][0]['content'].startswith('/no_think')
    assert d['max_tokens'] == 2048 and d['reasoning_effort'] == 'none'
    assert 'chat_template_kwargs' not in o and o['max_tokens'] == 512
    assert c._chat_template_kwargs is None and c._max_tokens == 512


def test_rota_groq_do_debate_nao_recebe_o_parametro():
    _Rec.vistos = []
    f = _f(_cli('groq', 1024), 'groq')
    asyncio.run(f.complete('s', 'u', 'm', agent='multiround_debate'))
    assert 'chat_template_kwargs' not in _Rec.vistos[0]


def test_payload_padrao_byte_identico():
    p = _cli()._payload('m', 's', 'u')
    assert 'chat_template_kwargs' not in p
