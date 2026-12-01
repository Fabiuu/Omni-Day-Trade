"""Pacote 5 (decisão registrada): resposta invalida entra no registro antes de
repropagar; deadline e marcado como sem HTTP e nao conta chamada."""
import asyncio

import scripts.aceite_1_live_demo as runner


class _Inner:
    def __init__(self, exc, status=200):
        self.exc = exc
        self.last_http_status = status
        self.last_uso = {'finish': 'length', 'completion_tokens': 512}

    async def complete(self, system, user, model):
        raise self.exc


def _mk(inner):
    return runner._FailoverLlmClient([inner], ['m1'], provider='groq',
                                     sleep=lambda s: asyncio.sleep(0))


def test_valueerror_vai_ao_registro_com_status_e_uso_e_repropaga():
    c = _mk(_Inner(ValueError('sem content')))
    try:
        asyncio.run(c.complete('s', 'u', 'm1'))
        raise AssertionError('devia repropagar')
    except ValueError:
        pass
    assert len(c.calls_log) == 1 and len(c.calls_meta) == 1
    ki, m, lat, outc, et, st = c.calls_log[0]
    assert (outc, et, st) == ('invalid', 'ValueError', 200)
    assert c.invalidas_log[0][2] == 200
    assert c.invalidas_log[0][3]['finish'] == 'length'
    t = c.telemetria_por_papel()
    d = list(list(t.values())[0].values())[0]
    assert d['chamadas'] == 1 and d['ok'] == 0 and d['invalidas'] == 1


def test_valueerror_sem_http_grava_status_none():
    inner = _Inner(ValueError('x'), status=None)
    c = _mk(inner)
    try:
        asyncio.run(c.complete('s', 'u', 'm1'))
    except ValueError:
        pass
    assert c.calls_log[0][5] is None


def test_deadline_nao_conta_chamada_e_vira_sem_http():
    c = _mk(_Inner(ValueError('x')))
    c.calls_log.append((0, 'm1', 0.0, 'error', 'DeadlineCiclo', None))
    c.calls_meta.append(('favor', 10, 0, 'm1', 'error'))
    c.calls_log.append((0, 'm1', 1.0, 'ok', None, None))
    c.calls_meta.append(('favor', 10, 0, 'm1', 'ok'))
    t = c.telemetria_por_papel()
    d = list(t['favor'].values())[0]
    assert d['chamadas'] == 1 and d['ok'] == 1 and d['sem_http'] == 1
