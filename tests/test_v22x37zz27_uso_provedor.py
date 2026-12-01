"""v22x37zz27: observabilidade aditiva do uso do provedor (so log)."""
import asyncio
import inspect
import json
import pytest
from engine.agents.llm import _diag_uso, HttpLlmClient


def _resp(content, reasoning=None, finish='stop'):
    msg = dict(content=content)
    if reasoning is not None:
        msg['reasoning_content'] = reasoning
    return dict(model='m', usage=dict(prompt_tokens=2443, completion_tokens=129),
                choices=[dict(finish_reason=finish, message=msg)])


def test_diag_uso_numeros_e_sem_texto():
    d = _diag_uso(_resp(None, 'pensamento secreto', 'length'), 'sys', 'usr')
    assert d['prompt_chars'] == 6 and d['prompt_tokens'] == 2443
    assert d['completion_tokens'] == 129 and d['finish_uso'] == 'length'
    assert d['reasoning_chars'] == len('pensamento secreto')
    assert len(d['prompt_sha16']) == 16
    assert 'secreto' not in json.dumps(d)


def test_diag_uso_dado_ruim_nao_levanta():
    d = _diag_uso({}, 's', 'u')
    assert d['prompt_chars'] == 2 and d['reasoning_chars'] == 0


class _C:
    resp = None
    def __init__(self, *a, **k): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def post(self, *a, **k):
        r = self
        class _R:
            status_code = 200
            def raise_for_status(s): pass
            def json(s): return _C.resp
        return _R()


def test_cliente_guarda_uso_no_ok_e_no_erro(monkeypatch):
    import httpx
    monkeypatch.setattr(httpx, 'AsyncClient', _C)
    cli = HttpLlmClient(provider='groq', api_key='k', base_url='http://x/y')
    _C.resp = _resp('{"a":1}')
    assert asyncio.run(cli.complete('s', 'u', 'm')) == '{"a":1}'
    assert cli.last_uso['completion_tokens'] == 129
    _C.resp = _resp(None, 'x' * 50, 'length')
    with pytest.raises(ValueError) as e:
        asyncio.run(cli.complete('s', 'u2', 'm'))
    dp = e.value.diag_provedor
    assert dp['finish'] == 'length' and dp['reasoning_chars'] == 50
    assert dp['prompt_tokens'] == 2443 and dp['tem_reasoning'] is True


def test_agente_e_export_ligados_na_fonte():
    from engine.agents.base import DirectionalAgent
    assert 'last_uso_provedor' in inspect.getsource(DirectionalAgent)
    src = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    assert "votos[str(papel)]['uso_provedor']" in src
    assert "self.last_uso = getattr(client, 'last_uso', None)" in src
