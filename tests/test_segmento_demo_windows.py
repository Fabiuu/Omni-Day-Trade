import json
import sqlite3
from datetime import datetime

import pytest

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
