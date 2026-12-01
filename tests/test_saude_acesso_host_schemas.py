"""Equivalente do teste antigo de ausente/invalido/grande, com a decisao
atual: schemas 1, 2 e 3 do watchdog sao validos; schema desconhecido e os
demais casos ruins viram FALHA sem levantar."""
import json

from engine.data.saude_fontes import avalia_acesso_host as av
from tests.test_saude_acesso_host import T, _ok, _w


def test_schemas_1_2_3_sao_validos(tmp_path):
    for s in (1, 2, 3):
        assert av(_w(tmp_path, _ok(schema=s)), agora=T)['estado'] == 'OK'


def test_ausente_invalido_e_grande_sao_falha_sem_levantar(tmp_path):
    assert av(tmp_path / 'nao_existe.json', agora=T)['erro'] == 'sem_registro'
    for ruim in ('{lixo', '[]', json.dumps(_ok(schema=4)),
                 json.dumps(_ok(via='x')), json.dumps(_ok(quedas=-1)),
                 json.dumps(_ok(ok='sim')), json.dumps(_ok(ts=True)),
                 json.dumps(_ok(ultima_queda_ts='ontem'))):
        r = av(_w(tmp_path, ruim), agora=T)
        assert r['estado'] == 'FALHA' and r['quedas'] is None
    r = av(_w(tmp_path, ' ' * 5000), agora=T)
    assert r['estado'] == 'FALHA' and r['erro'] == 'arquivo_grande'
