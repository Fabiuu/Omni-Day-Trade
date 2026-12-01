"""model_unavailable precisa de prova por chamada: cada tentativa que falha
grava provedor, modelo, classe do erro e status HTTP no calls_log (que vira
llm_routes). Sem chave nem prompt."""
import asyncio

import scripts.aceite_1_live_demo as runner


class _Resp:
    def __init__(self, code):
        self.status_code = code


class _ErroHttp(Exception):
    def __init__(self, code):
        super().__init__('http')
        self.response = _Resp(code)


class _Inner:
    def __init__(self, exc):
        self.exc = exc
        self.last_http_status = None

    async def complete(self, system, user, model):
        raise self.exc


def _roda(exc):
    c = runner._FailoverLlmClient([_Inner(exc)], ['modelo-x'],
                                  provider='nvidia',
                                  sleep=lambda s: asyncio.sleep(0))
    try:
        asyncio.run(c.complete('SEGREDO-PROMPT', 'u', 'modelo-x'))
    except Exception:
        pass
    return c


def test_503_grava_status_modelo_e_classe():
    c = _roda(_ErroHttp(503))
    erros = [e for e in c.calls_log if e[3] == 'error']
    assert erros and erros[0][1] == 'modelo-x'
    assert erros[0][4] == '_ErroHttp' and erros[0][5] == 503


def test_timeout_sem_http_grava_classe_e_status_none():
    c = _roda(asyncio.TimeoutError())
    erros = [e for e in c.calls_log if e[3] == 'error']
    assert erros and erros[0][4] == 'TimeoutError' and erros[0][5] is None


def test_log_nao_carrega_prompt():
    c = _roda(_ErroHttp(500))
    assert 'SEGREDO-PROMPT' not in repr(c.calls_log)
