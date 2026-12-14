import io
import json
import sys
import time
import urllib.request
import sqlite3
from datetime import datetime

import pytest

from scripts.evidencia_harness import segmento_demo_windows as segmento
from scripts.evidencia_harness.segmento_demo_windows import (
    checkpoint, janela, le_totais, valida_checkpoint,
)


def test_segmento_usa_grade_utc_e_rejeita_janela_expirada():
    s = '2026-12-14T13:00:00Z'
    ini = int(datetime.fromisoformat(s).timestamp())
    assert janela(s, 15, ini - 10) == (ini, ini + 900)
    assert janela(s, 210, ini) == (ini, ini + 12600)
    for valor, agora in ((s[:-1], ini), (s.replace(':00:00', ':01:00'), ini),
                         (s, ini + 301), (s, ini - 1801)):
        with pytest.raises(ValueError):
            janela(valor, 210, agora)


def test_checkpoint_sanitizado_rejeita_troca_de_build_hash_e_sobreposicao(tmp_path):
    p = tmp_path / 'checkpoint.json'
    ini = 900
    fim = ini + 12600
    h = checkpoint(p, build='a'*40, exe='b'*64, inicio=ini, fim=fim, parte='A',
                   totais={'settled': 2, 'resolved_no_buy': 1})
    assert set(json.loads(p.read_bytes())) == {
        'schema', 'build', 'exe_sha256', 'inicio_utc', 'fim_utc', 'parte', 'totais',
    }
    assert valida_checkpoint(p, h, 'a'*40, 'b'*64, fim) is None
    for args in ((h, 'c'*40, 'b'*64, fim), (h, 'a'*40, 'b'*64, fim - 900),
                 ('0'*64, 'a'*40, 'b'*64, fim)):
        with pytest.raises(ValueError):
            valida_checkpoint(p, *args)


def test_totais_nao_publica_ids_e_falha_com_intent_pendente(tmp_path):
    p = tmp_path / 'estado.db'
    with sqlite3.connect(p) as conn:
        conn.execute('CREATE TABLE order_intents (state TEXT, contract_id INTEGER)')
        conn.execute("INSERT INTO order_intents VALUES ('settled', 998), ('resolved_no_buy', NULL)")
    assert le_totais(p) == {'settled': 1, 'resolved_no_buy': 1}
    with sqlite3.connect(p) as conn:
        conn.execute("INSERT INTO order_intents VALUES ('unknown', 999)")
    with pytest.raises(ValueError, match='intent_nao_terminal'):
        le_totais(p)


@pytest.mark.asyncio
async def test_preflight_virtual_fecha_sessao_sem_buy_e_recusa_real():
    from scripts.evidencia_harness.segmento_demo_windows import verifica_demo_virtual

    class Sessao:
        def __init__(self, **auth):
            self.auth = auth
            self.eventos = []

        async def connect_and_verify(self):
            self.eventos.append('connect')
            return self.auth

        async def close(self):
            self.eventos.append('close')

    demo = Sessao(environment='demo', account_type='demo', verified=True, can_buy=False)
    await verifica_demo_virtual(demo)
    assert demo.eventos == ['connect', 'close']
    for auth in (dict(environment='demo', account_type='real', verified=True, can_buy=False),
                 dict(environment='real', account_type='demo', verified=True, can_buy=False),
                 dict(environment='demo', account_type='demo', verified=False, can_buy=False),
                 dict(environment='demo', account_type='demo', verified=True, can_buy=True)):
        sessao = Sessao(**auth)
        with pytest.raises(ValueError, match='sessao_virtual_nao_verificada'):
            await verifica_demo_virtual(sessao)
        assert sessao.eventos == ['connect', 'close']


@pytest.fixture
def job_windows_sem_rede(tmp_path, monkeypatch, capsys):
    from engine.data import deriv_demo_readonly
    from tests.test_deriv_new_demo_readonly import Harness, PIN

    build = 'c' * 40
    (tmp_path / 'COMMIT').write_text(build)
    inicio = '2026-12-14T13:00:00Z'
    monkeypatch.setattr(time, 'time', lambda: datetime.fromisoformat(inicio).timestamp())
    token_fixture = 'pat_' + 'a' * 64
    monkeypatch.setenv('OMNI_VALIDACAO_AMBIENTE', 'demo')
    monkeypatch.setenv('ODT_CI_DEMO_TOKEN', token_fixture)
    monkeypatch.setattr(sys, 'argv', ['segmento_demo_windows.py', '--install',
                        str(tmp_path), '--build', build, '--janela', inicio,
                        '--parte', 'A', '--ensaio'])
    monkeypatch.setattr(sys, 'path', list(sys.path))
    harness = Harness()
    session_cls = deriv_demo_readonly.DemoReadOnlySession
    criadas = []

    def sessao(**kwargs):
        criadas.append(kwargs['expected_environment'])
        return session_cls(http_factory=harness.http, socket_factory=harness.socket,
                           **kwargs)

    monkeypatch.setattr(deriv_demo_readonly, 'DemoReadOnlySession', sessao)

    def verifica_abortou():
        assert segmento.main() == 1
        saida = capsys.readouterr()
        assert saida.err == 'tipo_conta=nao_confirmado decisao_guarda=abortar\n'
        assert not saida.out
        assert token_fixture not in saida.err and PIN not in saida.err
        assert harness.opened == 0 and not harness.sockets
        assert all(method == 'GET' for method, _ in harness.rest)
        assert not (tmp_path / 'data' / 'omni.db').exists()

    return harness, PIN, criadas, verifica_abortou


def test_job_windows_aborta_authorize_nao_virtual_sem_ordem(monkeypatch, job_windows_sem_rede):
    harness, pin, sessoes, verifica_abortou = job_windows_sem_rede
    # A leitura inicial tem uma conta virtual com pin valido. A segunda
    # checagem de autorizacao, na propria sessao, devolve o mesmo pin REAL.
    monkeypatch.setattr(urllib.request, 'urlopen', lambda *a, **kw: io.BytesIO(
        json.dumps({'data': [{'account_id': pin, 'account_type': 'demo',
                             'currency': 'USD', 'status': 'active'}]}).encode()))
    harness.accounts['data'][0]['account_type'] = 'real'
    verifica_abortou()
    assert sessoes == ['demo']
    assert len(harness.rest) == 1


def test_job_windows_aborta_authorize_timeout_sem_ordem(monkeypatch, job_windows_sem_rede):
    harness, _pin, sessoes, verifica_abortou = job_windows_sem_rede
    chamadas = []

    def timeout(req, *, timeout):
        chamadas.append((req.get_method(), timeout))
        raise TimeoutError('synthetic timeout')

    monkeypatch.setattr(urllib.request, 'urlopen', timeout)
    verifica_abortou()
    assert len(chamadas) == 1 and chamadas[0][0] == 'GET'
    assert sessoes == [] and harness.rest == []
