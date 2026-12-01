"""pacote5: politica de retry seletivo do DirectionalAgent."""
import asyncio
import json

import pytest

from engine.agents.base import DirectionalAgent

OK = json.dumps(dict(direction='PUT', confidence=0.6, rationale='r'))
CTX = {'indicators': {'a': 1}, 'symbol': 'E'}


class _Inner:
    name = 'favor'

    async def analyze(self, c, ctx):
        return None


class _Cli:
    def __init__(self, respostas, ajustado=None):
        self.respostas = list(respostas)
        self.chamadas = 0
        if ajustado is not None:
            self._aj = list(ajustado)
            self.ajustadas = 0

            async def complete_ajustado(system, user, model, agent=None):
                self.ajustadas += 1
                return self._aj.pop(0)
            self.complete_ajustado = complete_ajustado

    async def complete(self, system, user, model):
        self.chamadas += 1
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _len_err():
    e = ValueError('resposta inesperado do provedor de IA')
    e.diag_provedor = {'finish': 'length', 'content_tipo': 'NoneType'}
    return e


def _ag(cli, politica):
    return DirectionalAgent(_Inner(), cli, 'm', system_prompt='s',
                            source_keys=('indicators',),
                            tolerant_parse=True, retry_invalid_response=True,
                            retry_policy=politica)


def _roda(ag):
    return asyncio.run(ag.analyze_direction('c', CTX))


def test_politica_invalida_recusada():
    with pytest.raises(ValueError):
        _ag(_Cli([OK]), 'outra')


def test_cego_legado_retenta_schema_invalido():
    cli = _Cli(['lixo', OK])
    r = _roda(_ag(cli, 'cego'))
    assert r['status'] == 'available' and cli.chamadas == 2


def test_seletivo_schema_invalido_nao_retenta():
    cli = _Cli(['lixo', OK])
    r = _roda(_ag(cli, 'seletivo'))
    assert r['reason_code'] == 'invalid_response' and cli.chamadas == 1


def test_seletivo_finish_length_sem_cliente_ajustavel_nao_retenta():
    cli = _Cli([_len_err(), OK])
    r = _roda(_ag(cli, 'seletivo'))
    assert r['reason_code'] == 'invalid_response' and cli.chamadas == 1


def test_seletivo_finish_length_retenta_com_parametro_diferente():
    cli = _Cli([_len_err()], ajustado=[OK])
    r = _roda(_ag(cli, 'seletivo'))
    assert r['status'] == 'available'
    assert cli.chamadas == 1 and cli.ajustadas == 1


def test_seletivo_finish_length_ajustado_falha_para_em_2_chamadas():
    cli = _Cli([_len_err()], ajustado=['lixo'])
    r = _roda(_ag(cli, 'seletivo'))
    assert r['reason_code'] == 'invalid_response'
    assert cli.chamadas == 1 and cli.ajustadas == 1


def test_seletivo_voto_valido_1_chamada():
    cli = _Cli([OK])
    assert _roda(_ag(cli, 'seletivo'))['status'] == 'available'
    assert cli.chamadas == 1


def test_runner_usa_seletivo():
    import pathlib
    f = pathlib.Path('scripts/aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert "retry_policy='seletivo'" in f
