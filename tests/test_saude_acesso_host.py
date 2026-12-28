import json

from engine.data.saude_fontes import avalia_acesso_host as av

T = 1795089600.0


def _w(tmp_path, d):
    p = tmp_path / 'network-watchdog.json'
    p.write_text(d if isinstance(d, str) else json.dumps(d), encoding='utf-8')
    return p


def _ok(**k):
    return dict(dict(schema=1, ts=T - 30, via='direct', ok=True, quedas=2,
                     ultima_queda_ts=T - 3600), **k)


def test_ok_expoe_via_contador_e_ultima_queda(tmp_path):
    r = av(_w(tmp_path, _ok()), agora=T)
    assert r['estado'] == 'OK' and r['via'] == 'direct' and r['quedas'] == 2
    assert r['ultima_queda_ts'] == T - 3600 and r['idade_s'] == 30.0


def test_derp_continua_ok_mas_aparece(tmp_path):
    r = av(_w(tmp_path, _ok(via='derp')), agora=T)
    assert r['estado'] == 'OK' and r['via'] == 'derp'


def test_sem_acesso_e_atencao_e_velho_e_falha(tmp_path):
    assert av(_w(tmp_path, _ok(ok=False)), agora=T)['estado'] == 'ATENCAO'
    r = av(_w(tmp_path, _ok(ts=T - 901)), agora=T)
    assert r['estado'] == 'FALHA' and r['erro'] == 'watchdog_parado'


def test_ausente_invalido_e_grande_sao_falha_sem_levantar(tmp_path):
    assert av(tmp_path / 'nao_existe.json', agora=T)['erro'] == 'sem_registro'
    for ruim in ('{lixo', '[]', json.dumps(_ok(schema=9)), json.dumps(_ok(via='x')),
                 json.dumps(_ok(quedas=-1)), json.dumps(_ok(ok='sim')),
                 json.dumps(_ok(ts=True)), json.dumps(_ok(ultima_queda_ts='ontem'))):
        r = av(_w(tmp_path, ruim), agora=T)
        assert r['estado'] == 'FALHA' and r['quedas'] is None
    r = av(_w(tmp_path, ' ' * 5000), agora=T)
    assert r['estado'] == 'FALHA' and r['erro'] == 'arquivo_grande'


def test_painel_saude_junta_fontes_acesso_e_escrita(tmp_path):
    from engine.data import saude_fontes as sf
    sf.registra(tmp_path, 'news', True, agora=T - 60)
    sf.registra(tmp_path, 'calendario_bea', False, 'timeout', agora=T - 10)
    r = sf.painel_saude(tmp_path, _w(tmp_path, _ok(ok=False)), agora=T)
    assert r['fontes']['news']['estado'] == 'OK'
    assert r['fontes']['calendario_bea']['estado'] == 'FALHA'
    assert r['acesso_host']['estado'] == 'ATENCAO'
    assert set(r['escrita_retry']) >= {'retries', 'esgotados'}
    assert any('acesso_host ATENCAO' in a for a in r['alertas'])
    assert any('calendario_bea' in a for a in r['alertas'])


def test_painel_saude_sem_config_nao_levanta(tmp_path):
    from engine.data import saude_fontes as sf
    r = sf.painel_saude(tmp_path, None, agora=T)
    assert r['acesso_host']['erro'] == 'nao_configurado'


def test_rota_saude_readonly(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from engine.api import painel_readonly as pr
    arq = _w(tmp_path, _ok(ts=__import__('time').time()))
    monkeypatch.setenv('ODT_NETWORK_WATCHDOG_JSON', str(arq))
    c = TestClient(pr.create_app(database_path=None, host_root=str(tmp_path)))
    r = c.get('/saude')
    assert r.status_code == 200 and r.json()['acesso_host']['estado'] == 'OK'
    assert c.post('/saude').status_code == 405
    c2 = TestClient(pr.create_app(database_path=None, host_root=None))
    assert c2.get('/saude').status_code in (404, 503)


def test_rota_api_saude_painel_estatico(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from engine.api.painel_estatico import add_painel_estatico
    app = FastAPI()
    add_painel_estatico(app, forex_root=str(tmp_path))
    c = TestClient(app)
    r = c.get('/api/saude')
    assert r.status_code == 200
    assert r.json()['acesso_host']['estado'] in ('SEM_REGISTRO', 'FALHA')
    assert c.post('/api/saude').status_code == 405
    app2 = FastAPI()
    add_painel_estatico(app2)
    assert TestClient(app2).get('/api/saude').status_code == 404


def test_aviso_front_le_api_saude():
    src = open('web/app/SaudeAviso.tsx', encoding='utf-8').read()
    assert "/api/saude" in src and 'data-testid="acesso-host"' in src
    assert '<SaudeAviso />' in open('web/app/config/config-extras.tsx', encoding='utf-8').read()  # reapontado p/ engrenagem, lote aprovado 04/12


def test_chave_extra_ultima_excecao_e_tolerada(tmp_path):
    r = av(_w(tmp_path, _ok(ultima_excecao='ConnectionResetError')), agora=T)
    assert r['estado'] == 'OK' and r['quedas'] == 2
