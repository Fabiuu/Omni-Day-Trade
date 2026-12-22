# f9s (decisão registrada): PARIDADE das rotas /api/* entre Next route.ts e
# FastAPI - mesma whitelist, resposta, codigo e headers. Cada caso abaixo
# espelha o comportamento literal de web/app/api/**/route.ts.
import asyncio

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.painel_estatico import add_painel_estatico


def _upstream():
    up = FastAPI()

    @up.get('/status')
    async def status():
        return {'ok': 1}

    @up.get('/api/shadow/structure')
    async def shadow():
        return {'n': 2}

    @up.get('/forex/status')
    async def fxstatus(symbol: str = ''):
        return {'symbol': symbol}

    @up.get('/forex/history')
    async def fxhist():
        return {'sessions': []}

    @up.get('/lento')
    async def lento():
        await asyncio.sleep(0.3)
        return {'ok': 1}

    @up.get('/naojson')
    async def naoj():
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse('texto puro')

    @up.get('/quebrado')
    async def quebrado():
        from fastapi.responses import JSONResponse
        return JSONResponse({'detail': 'erro'}, status_code=500)

    @up.post('/forex/demo/stop')
    async def stop():
        return {'stopped': True}

    return up


def _painel(*, timeout_s=3.0, stop_bridge=False, stop_url='http://127.0.0.1:8100',
            transport=None):
    app = FastAPI()
    add_painel_estatico(
        app, transport=transport
        or httpx.ASGITransport(app=_upstream()),
        timeout_s=timeout_s, stop_bridge=stop_bridge, stop_url=stop_url)
    return TestClient(app)


def test_proxy_get_repassa_json_e_no_store():
    r = _painel().get('/api/painel/status')
    assert r.status_code == 200
    assert r.json() == {'ok': 1}
    assert r.headers['Cache-Control'] == 'no-store'


def test_proxy_shadow_mapeia_para_api_shadow():
    assert _painel().get('/api/painel/shadow/structure').json() == {'n': 2}


def test_proxy_caminho_fora_da_whitelist_404():
    r = _painel().get('/api/painel/admin')
    assert r.status_code == 404
    assert r.json() == {'detail': 'Caminho não disponível no modo '
                        'somente leitura'}


def test_proxy_post_405_somente_leitura():
    r = _painel().post('/api/painel/status')
    assert r.status_code == 405
    assert r.json() == {'detail': 'Modo somente leitura'}


def test_upstream_500_vira_503():
    up = FastAPI()

    @up.get('/status')
    async def status_quebrado():
        from fastapi.responses import JSONResponse
        return JSONResponse({'detail': 'x'}, status_code=500)
    app = FastAPI()
    add_painel_estatico(app, transport=httpx.ASGITransport(app=up))
    r = TestClient(app).get('/api/painel/status')
    assert r.status_code == 503
    assert r.json() == {'detail': 'API do ensaio indisponível'}


def test_upstream_timeout_vira_503():
    # ASGITransport nao aplica timeout (sem socket); o ReadTimeout real
    # do route.ts (AbortController 3s) e simulado via MockTransport
    def demora(request):
        raise httpx.ReadTimeout('lento', request=request)
    app = FastAPI()
    add_painel_estatico(app, transport=httpx.MockTransport(demora),
                        timeout_s=0.05)
    r = TestClient(app).get('/api/painel/status')
    assert r.status_code == 503
    assert r.json() == {'detail': 'API do ensaio indisponível'}


def test_upstream_nao_json_vira_503():
    up = FastAPI()

    @up.get('/status')
    async def status_texto():
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse('puro')
    app = FastAPI()
    add_painel_estatico(app, transport=httpx.ASGITransport(app=up))
    r = TestClient(app).get('/api/painel/status')
    assert r.status_code == 503
    assert r.json() == {'detail': 'API do ensaio indisponível'}


def test_erro_de_rede_vira_503():
    def recusa(request):
        raise httpx.ConnectError('recusado', request=request)
    app = FastAPI()
    add_painel_estatico(app, transport=httpx.MockTransport(recusa))
    r = TestClient(app).get('/api/painel/status')
    assert r.status_code == 503


def test_mode_reflete_readonly():
    app = FastAPI()
    add_painel_estatico(app, readonly=True,
                        transport=httpx.ASGITransport(app=_upstream()))
    r = TestClient(app).get('/api/painel/mode')
    assert r.status_code == 200
    assert r.json() == {'readonly': True}
    assert r.headers['Cache-Control'] == 'no-store'
    app2 = FastAPI()
    add_painel_estatico(app2, readonly=False,
                        transport=httpx.ASGITransport(app=_upstream()))
    assert TestClient(app2).get('/api/painel/mode').json() == {
        'readonly': False}


def test_forex_status_valida_simbolo_e_repassa():
    c = _painel()
    assert c.get('/api/forex/status').json() == {'symbol': 'frxEURUSD'}
    assert c.get('/api/forex/status?symbol=frxGBPUSD').json() == {
        'symbol': 'frxGBPUSD'}
    r = c.get('/api/forex/status?symbol=bitcoin')
    assert r.status_code == 422
    assert r.json() == {'detail': 'Ativo inválido'}


def test_forex_history_repassa_e_503():
    assert _painel().get('/api/forex/history').json() == {'sessions': []}
    up = FastAPI()
    app = FastAPI()
    add_painel_estatico(app, transport=httpx.ASGITransport(app=up))
    r = TestClient(app).get('/api/forex/history')
    assert r.status_code == 503
    assert r.json() == {'detail': 'Histórico Forex indisponível'}


def test_forex_stop_flag_off_503():
    r = _painel(stop_bridge=False).post('/api/forex/stop')
    assert r.status_code == 503
    assert r.json() == {'detail': 'Parada dedicada desabilitada '
                        '(flag OFF)'}


def test_forex_stop_url_nao_loopback_500():
    r = _painel(stop_bridge=True,
                stop_url='http://10.0.0.9:8100').post('/api/forex/stop')
    assert r.status_code == 500
    assert r.json() == {'detail': 'Ponte STOP dedicada deve ser loopback'}


def test_forex_stop_ok_e_indisponivel():
    c = _painel(stop_bridge=True)
    r = c.post('/api/forex/stop')
    assert r.status_code == 200
    assert r.json() == {'stopped': True}
    assert r.headers['Cache-Control'] == 'no-store'
    def recusa(request):
        raise httpx.ConnectError('x', request=request)
    app = FastAPI()
    add_painel_estatico(app, stop_bridge=True,
                        transport=httpx.MockTransport(recusa))
    r2 = TestClient(app).post('/api/forex/stop')
    assert r2.status_code == 503
    assert r2.json() == {'detail': 'Ponte STOP dedicada indisponivel'}


def test_forex_stop_get_405():
    assert _painel().get('/api/forex/stop').status_code == 405


def test_estatico_serve_index(tmp_path):
    (tmp_path / 'index.html').write_text('<h1>painel</h1>', 'utf-8')
    (tmp_path / '_next').mkdir()
    (tmp_path / '_next' / 'a.js').write_text('x=1', 'utf-8')
    app = FastAPI()
    add_painel_estatico(app, static_dir=str(tmp_path),
                        transport=httpx.ASGITransport(app=_upstream()))
    c = TestClient(app)
    r = c.get('/')
    assert r.status_code == 200
    assert '<h1>painel</h1>' in r.text
    assert c.get('/_next/a.js').status_code == 200
    # rota da API continua funcionando com o estatico montado
    assert c.get('/api/painel/status').json() == {'ok': 1}


def test_estatico_rota_sem_extensao_serve_html_do_export(tmp_path):
    # Engrenagem do painel aponta /config; o export gera config.html.
    (tmp_path / 'index.html').write_text('<h1>painel</h1>', 'utf-8')
    (tmp_path / 'config.html').write_text('<h1>config</h1>', 'utf-8')
    app = FastAPI()
    add_painel_estatico(app, static_dir=str(tmp_path),
                        transport=httpx.ASGITransport(app=_upstream()))
    c = TestClient(app)
    for rota in ('/config', '/config/', '/config.html'):
        r = c.get(rota)
        assert r.status_code == 200, rota
        assert '<h1>config</h1>' in r.text
    # sem SPA fallback: rota inexistente segue 404 honesto
    assert c.get('/nao-existe').status_code == 404
    assert c.get('/api/painel/status').json() == {'ok': 1}


def test_wiring_readonly_fail_closed(tmp_path, monkeypatch):
    # f9t (Driver item 1): sem OMNIDAYT_PAINEL_READONLY explicita, o
    # modo estatico sobe READONLY (fail-closed); so '0' libera.
    (tmp_path / 'index.html').write_text('x', 'utf-8')
    monkeypatch.setenv('OMNIDAYT_PAINEL_ESTATICO_DIR', str(tmp_path))
    monkeypatch.delenv('OMNIDAYT_DB', raising=False)
    monkeypatch.delenv('OMNIDAYT_FOREX_ROOT', raising=False)
    monkeypatch.delenv('OMNIDAYT_PAINEL_READONLY', raising=False)
    from engine.api.painel_readonly import create_app
    r = TestClient(create_app()).get('/api/painel/mode')
    assert r.json() == {'readonly': True}
    monkeypatch.setenv('OMNIDAYT_PAINEL_READONLY', '0')
    r2 = TestClient(create_app()).get('/api/painel/mode')
    assert r2.json() == {'readonly': False}


def test_wiring_ambiente_limpo_e_porta_nao_padrao(tmp_path, monkeypatch):
    # f9t (Driver reproducao): captura os kwargs do wiring - ambiente
    # limpo herda base 8000 E readonly=True; envs definidas ANTES do
    # filho (porta 18115, READONLY=1) chegam corretas.
    capturado = {}
    import engine.api.painel_readonly as pr
    import engine.api.painel_estatico as pe

    def falso_add(app, **kwargs):
        capturado.update(kwargs)
        return app
    monkeypatch.setattr(pe, 'add_painel_estatico', falso_add)
    (tmp_path / 'index.html').write_text('x', 'utf-8')
    monkeypatch.setenv('OMNIDAYT_PAINEL_ESTATICO_DIR', str(tmp_path))
    monkeypatch.delenv('OMNIDAYT_DB', raising=False)
    monkeypatch.delenv('OMNIDAYT_FOREX_ROOT', raising=False)
    monkeypatch.delenv('OMNIDAYT_API_URL', raising=False)
    monkeypatch.delenv('OMNIDAYT_PAINEL_READONLY', raising=False)
    pr.create_app()
    assert capturado['api_base'] == 'http://127.0.0.1:8000'
    assert capturado['readonly'] is True
    monkeypatch.setenv('OMNIDAYT_API_URL', 'http://127.0.0.1:18115')
    monkeypatch.setenv('OMNIDAYT_PAINEL_READONLY', '1')
    pr.create_app()
    assert capturado['api_base'] == 'http://127.0.0.1:18115'
    assert capturado['readonly'] is True


def _painel_resume_upstream():
    up = FastAPI()

    @up.post('/forex/demo/resume')
    async def resume():
        return {'resumed': True, 'environment': 'demo',
                'stop_file_present': False}

    return up


def test_forex_resume_flag_off_503():
    # v22x4 (decisão registrada): RETOMAR segue a mesma flag da ponte.
    r = _painel(stop_bridge=False).post('/api/forex/resume')
    assert r.status_code == 503
    assert r.json() == {'detail': 'Parada dedicada desabilitada '
                        '(flag OFF)'}


def test_forex_resume_url_nao_loopback_500():
    r = _painel(stop_bridge=True,
                stop_url='http://10.0.0.9:8100').post('/api/forex/resume')
    assert r.status_code == 500
    assert r.json() == {'detail': 'Ponte STOP dedicada deve ser loopback'}


def test_forex_resume_ok_e_indisponivel():
    app = FastAPI()
    add_painel_estatico(
        app, stop_bridge=True,
        transport=httpx.ASGITransport(app=_painel_resume_upstream()))
    r = TestClient(app).post('/api/forex/resume')
    assert r.status_code == 200
    assert r.json() == {'resumed': True, 'environment': 'demo',
                        'stop_file_present': False}
    assert r.headers['Cache-Control'] == 'no-store'

    def recusa(request):
        raise httpx.ConnectError('x', request=request)
    app2 = FastAPI()
    add_painel_estatico(app2, stop_bridge=True,
                        transport=httpx.MockTransport(recusa))
    r2 = TestClient(app2).post('/api/forex/resume')
    assert r2.status_code == 503
    assert r2.json() == {'detail': 'Ponte STOP dedicada indisponivel'}
