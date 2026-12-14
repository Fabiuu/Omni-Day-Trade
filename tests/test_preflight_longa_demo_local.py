"""Teste da cerca local, sem broker, PC ou abertura de credencial."""
from types import SimpleNamespace

import pytest

from scripts.evidencia_harness import segmento_demo_windows


@pytest.mark.parametrize('outcome', ['demo', 'real', 'timeout', 'inconclusivo'])
def test_longa_local_so_aceita_virtual_confirmada_e_nao_abre_ordem(outcome):
    async def connect():
        if outcome == 'timeout':
            raise TimeoutError('fixture private response')
        if outcome == 'real':
            return {'environment': 'real', 'account_type': 'real', 'verified': True, 'can_buy': False}
        return {'environment': 'demo', 'account_type': 'demo',
                'verified': True if outcome == 'demo' else None, 'can_buy': False}

    calls = []

    async def close():
        calls.append('close')

    async def forbidden():
        pytest.fail('preflight chamou operacao de ordem')

    session = SimpleNamespace(connect_and_verify=connect, close=close, buy=forbidden)
    result = segmento_demo_windows.verifica_longa_local(session)
    assert result == {'demo': ('virtual', True), 'real': ('nao_virtual', False),
                      'timeout': ('nao_confirmado', False),
                      'inconclusivo': ('nao_confirmado', False)}[outcome]
    assert calls == ['close']
