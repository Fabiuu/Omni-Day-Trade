# v22x4 (decisão registrada): JSON mode (response_format json_object) no
# cliente HTTP - Groq suporta; default OFF = payload byte-identico.
# Arquivo NOVO (testes antigos byte-identicos); convencao do test_v22m.
import pytest

from engine.agents.llm import HttpLlmClient


def test_payload_com_json_mode():
    c = HttpLlmClient(provider='groq', api_key='x', json_response_format=True)
    body = c._payload('openai/gpt-oss-120b', 'sys', 'user')
    assert body['response_format'] == {'type': 'json_object'}
    assert body['model'] == 'openai/gpt-oss-120b'
    assert body['messages'][0]['role'] == 'system'
    assert body['messages'][1]['content'] == 'user'


def test_payload_default_sem_campo():
    # legado byte-identico: sem o kwarg NENHUM campo novo aparece.
    c = HttpLlmClient(provider='groq', api_key='x')
    body = c._payload('m', 'sys', 'user')
    assert body == {'model': 'm',
                    'messages': [{'role': 'system', 'content': 'sys'},
                                 {'role': 'user', 'content': 'user'}]}


def test_json_mode_false_nao_envia():
    c = HttpLlmClient(provider='groq', api_key='x', json_response_format=False)
    assert 'response_format' not in c._payload('m', 's', 'u')


def test_json_mode_valida_tipo():
    with pytest.raises(ValueError):
        HttpLlmClient(provider='groq', api_key='x', json_response_format='yes')
