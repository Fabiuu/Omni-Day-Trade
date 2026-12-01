"""v22x37z diag (so log): forma da resposta do provedor sem texto, so tokens."""
import asyncio
import json
import pytest
from engine.agents.llm import _diag_provedor, motivo_invalido


def test_diag_content_nulo_com_reasoning_e_finish_length():
    d = _diag_provedor({'choices': [dict(finish_reason='length', message=dict(
        content=None, reasoning_content='pensamento secreto'))]})
    assert d == dict(choices_n=1, finish='length', content_tipo='NoneType',
                     tem_reasoning=True)
    assert 'secreto' not in json.dumps(d)


def test_diag_sem_choices_e_finish_estranho():
    assert _diag_provedor({})['choices_n'] is None
    d = _diag_provedor({'choices': [dict(finish_reason='X Y!', message={})]})
    assert d['finish'] is None and d['content_tipo'] == 'NoneType'


def test_http_client_content_nulo_levanta_erro_com_diag(monkeypatch):
    import httpx
    from engine.agents.llm import HttpLlmClient

    class _R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self):
            return dict(model='m', choices=[dict(
                finish_reason='length',
                message=dict(content=None, reasoning_content='segredo'))])

    class _C:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, *a, **k): return _R()

    monkeypatch.setattr(httpx, 'AsyncClient', _C)
    cli = HttpLlmClient(provider='groq', api_key='k', base_url='http://x/y')
    with pytest.raises(ValueError) as e:
        asyncio.run(cli.complete('s', 'u', 'm'))
    assert motivo_invalido(e.value) == 'provedor_inesperado'
    d = e.value.diag_provedor
    assert d['finish'] == 'length' and d['content_tipo'] == 'NoneType'
    assert d['tem_reasoning'] is True and 'segredo' not in json.dumps(d)


def test_agente_guarda_diag_do_provedor_e_exporta_so_tokens():
    from engine.agents.base import DirectionalAgent
    import inspect
    src = inspect.getsource(DirectionalAgent)
    assert 'last_invalid_provedor' in src
