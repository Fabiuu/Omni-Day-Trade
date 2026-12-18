# Paridade painel/Next, versao com caminho portavel. O teste antigo
# (tests/test_painel_paridade_next.py, intocado) monta RAIZ com __file__.rsplit('/tests/'),
# que so funciona com separador POSIX: no Windows o fixture harness falha com
# FileNotFoundError (16 errors). Aqui RAIZ vem de Path; MESMAS assercoes e cenarios.
# O antigo fica no deselect so do Windows (tests/windows_gate_deselect.txt); no Linux roda normal.
# f9t (Driver revisao offline f9s item 2; decisão registrada): paridade
# Next vs FastAPI DE VERDADE - executa os route.ts REAIS em node
# (--experimental-strip-types + shim minimo de next/server) com
# fetch/env simulados e compara resposta, codigo, headers (no-store)
# e URL de destino com a implementacao FastAPI (painel_estatico).
# Cobertura honesta: o 405 de GET em /api/forex/stop e do FRAMEWORK
# Next (rota sem GET exportado), nao do route.ts - validado so no
# lado FastAPI. Timeout de 3s: o route.ts tem um UNICO catch para
# abort/erro/nao-ok; os cenarios throw/not-ok cobrem o branch e o
# timeout real da FastAPI tem teste proprio (test_painel_estatico).
import json
import shutil
from pathlib import Path
import subprocess
import urllib.parse

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.painel_estatico import add_painel_estatico

RAIZ = Path(__file__).resolve().parents[1].as_posix()
FIXTURES = RAIZ + '/tests/fixtures/next_harness'
ROTAS = {
    'painel': RAIZ + '/web/app/api/painel/[...path]/route.ts',
    'mode': RAIZ + '/web/app/api/painel/mode/route.ts',
    'fxstatus': RAIZ + '/web/app/api/forex/status/route.ts',
    # v22x12 (decisão registrada): rota nova do runner CONTINUO segue a
    # MESMA regra de paridade ja aprovada p/ as demais (excecao
    # pre-aprovada: teste que so acompanha regra aprovada).
    'contstatus': RAIZ + '/web/app/api/continuo/status/route.ts',
    'fxhist': RAIZ + '/web/app/api/forex/history/route.ts',
    'fxstop': RAIZ + '/web/app/api/forex/stop/route.ts',
}

DESTS = {nome: origem.split('/web/', 1)[1] for nome, origem in ROTAS.items()}

node = shutil.which('node')
# fail-loud (ordem do dono): a paridade Next vs FastAPI executa os
# route.ts REAIS em node; skip silencioso escondia ambiente quebrado
# (16 skips no diagnostico v1 da #376). Sem node, a coleta falha
# explicita em vez de pular.
assert node, 'node ausente (fail-loud: a paridade Next vs FastAPI exige node; instale Node 24 conforme .nvmrc)'


@pytest.fixture(scope='module')
def harness(tmp_path_factory):
    d = tmp_path_factory.mktemp('nextshim')
    pkg = d / 'node_modules' / 'next'
    pkg.mkdir(parents=True)
    (pkg / 'package.json').write_text(
        '{"name":"next","version":"0.0.0-shim","type":"module",'
        '"exports":{"./server":"./server.mjs"}}', 'utf-8')
    shutil.copy(FIXTURES + '/next_server_shim.mjs', pkg / 'server.mjs')
    shutil.copy(FIXTURES + '/run_route.mjs', d / 'run_route.mjs')
    # v22x4 commit 10 (decisão registrada): rotas forex ganharam guarda de login
    # (import relativo ../../../../lib/panel-auth). O harness preserva a
    # estrutura app/... para o import resolver e stubba a guarda (null =
    # autorizado) para isolar o contrato legado de proxy - a guarda em si
    # tem cobertura propria em web/tests/auth-guard.test.mjs.
    (d / 'lib').mkdir(exist_ok=True)
    # Stub sem extensao: o import relativo dos route.ts nao tem extensao e o
    # node ESM exige o caminho exato; sem extensao o arquivo carrega como CJS.
    (d / 'lib' / 'panel-auth').write_text(
        'exports.requireOwner = async function () { return null; };\n'
        'exports.csrfFailure = function () { return null; };\n', 'utf-8')
    for nome, origem in ROTAS.items():
        destino = d / DESTS[nome]
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(origem, destino)
    return d


def _next(harness, rota, metodo, url, env, cenario):
    r = subprocess.run(
        [node, '--experimental-strip-types',
         str(harness / 'run_route.mjs'), str(harness / DESTS[rota]),
         metodo, url, json.dumps(env), json.dumps(cenario)],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-500:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def _fastapi(cenario, *, stop_bridge=False, stop_url='http://127.0.0.1:8100',
             readonly=True):
    chamadas = []

    def transporte(request):
        chamadas.append({'path': request.url.path,
                         'query': request.url.query.decode(),
                         'method': request.method})
        if cenario['kind'] == 'throw':
            raise httpx.ConnectError('rede', request=request)
        if cenario['kind'] == 'texto':
            return httpx.Response(200, text='puro')
        if cenario['kind'] == 'status':
            return httpx.Response(cenario['status'],
                                  json={'detail': 'upstream'})
        return httpx.Response(200, json=cenario.get('body'))

    app = FastAPI()
    add_painel_estatico(app, transport=httpx.MockTransport(transporte),
                        stop_bridge=stop_bridge, stop_url=stop_url,
                        readonly=readonly)
    return TestClient(app), chamadas


def _compara(res_next, res_fast, chamadas_fast):
    rn = res_next['resultado']
    assert res_fast.status_code == rn['status']
    corpo_fast, corpo_next = res_fast.json(), rn['body']
    # latencia_ms e medicao real: paridade e tipo/codigo, nao o numero
    for corpo in (corpo_fast, corpo_next):
        if isinstance(corpo, dict) and isinstance(corpo.get('origem'), dict):
            corpo['origem'].pop('latencia_ms', None)
    assert corpo_fast == corpo_next
    assert (res_fast.headers.get('Cache-Control')
            == rn['headers'].get('Cache-Control'))
    return res_next


def _confere_alvo(rn, chamadas_fast):
    """O fetch do Next e o request da FastAPI miram o MESMO path+query."""
    alvo = urllib.parse.urlparse(rn['fetch_calls'][0]['url'])
    assert len(chamadas_fast) == 1
    assert chamadas_fast[0]['path'] == alvo.path
    assert chamadas_fast[0]['query'] == alvo.query


OK = {'kind': 'ok', 'body': {'a': 1}}
QUEBRADO = {'kind': 'status', 'status': 500}
REDE = {'kind': 'throw'}
BASE = {'OMNIDAYT_API_URL': 'http://127.0.0.1:8000'}


def test_painel_get_ok(harness):
    c, ch = _fastapi(OK)
    rn = _compara(_next(harness, 'painel', 'GET',
                        'http://x/api/painel/status', BASE, OK),
                  c.get('/api/painel/status'), ch)
    _confere_alvo(rn, ch)


def test_painel_shadow_mapeia_api_shadow(harness):
    c, ch = _fastapi(OK)
    rn = _compara(_next(harness, 'painel', 'GET',
                        'http://x/api/painel/shadow/structure', BASE, OK),
                  c.get('/api/painel/shadow/structure'), ch)
    _confere_alvo(rn, ch)


def test_painel_fora_da_whitelist_404(harness):
    c, ch = _fastapi(OK)
    _compara(_next(harness, 'painel', 'GET', 'http://x/api/painel/admin',
                   BASE, OK), c.get('/api/painel/admin'), ch)
    assert ch == []


def test_painel_upstream_500(harness):
    c, ch = _fastapi(QUEBRADO)
    _compara(_next(harness, 'painel', 'GET', 'http://x/api/painel/status',
                   BASE, QUEBRADO), c.get('/api/painel/status'), ch)


def test_painel_erro_de_rede(harness):
    c, ch = _fastapi(REDE)
    _compara(_next(harness, 'painel', 'GET', 'http://x/api/painel/status',
                   BASE, REDE), c.get('/api/painel/status'), ch)


def test_painel_post_405(harness):
    c, ch = _fastapi(OK)
    _compara(_next(harness, 'painel', 'POST', 'http://x/api/painel/status',
                   BASE, OK), c.post('/api/painel/status'), ch)
    assert ch == []


def test_mode_readonly_ligado_e_desligado(harness):
    for valor, esperado in (('1', True), ('0', False)):
        env = dict(BASE)
        env['OMNIDAYT_PAINEL_READONLY'] = valor
        c, ch = _fastapi(OK, readonly=esperado)
        _compara(_next(harness, 'mode', 'GET', 'http://x/api/painel/mode',
                       env, OK), c.get('/api/painel/mode'), ch)


def test_fxstatus_default_e_simbolo(harness):
    c, ch = _fastapi(OK)
    rn = _compara(_next(harness, 'fxstatus', 'GET',
                        'http://x/api/forex/status', BASE, OK),
                  c.get('/api/forex/status'), ch)
    _confere_alvo(rn, ch)
    c2, ch2 = _fastapi(OK)
    rn2 = _compara(_next(harness, 'fxstatus', 'GET',
                         'http://x/api/forex/status?symbol=frxGBPUSD',
                         BASE, OK),
                   c2.get('/api/forex/status?symbol=frxGBPUSD'), ch2)
    _confere_alvo(rn2, ch2)


def test_contstatus_default_simbolo_e_falha(harness):
    c, ch = _fastapi(OK)
    rn = _compara(_next(harness, 'contstatus', 'GET',
                        'http://x/api/continuo/status', BASE, OK),
                  c.get('/api/continuo/status'), ch)
    _confere_alvo(rn, ch)
    c2, ch2 = _fastapi(OK)
    rn2 = _compara(_next(harness, 'contstatus', 'GET',
                         'http://x/api/continuo/status?symbol=frxGBPUSD',
                         BASE, OK),
                   c2.get('/api/continuo/status?symbol=frxGBPUSD'), ch2)
    _confere_alvo(rn2, ch2)
    c3, ch3 = _fastapi(QUEBRADO)
    _compara(_next(harness, 'contstatus', 'GET',
                   'http://x/api/continuo/status', BASE, QUEBRADO),
             c3.get('/api/continuo/status'), ch3)
    c4, ch4 = _fastapi(OK)
    _compara(_next(harness, 'contstatus', 'GET',
                   'http://x/api/continuo/status?symbol=bitcoin', BASE, OK),
             c4.get('/api/continuo/status?symbol=bitcoin'), ch4)
    assert ch4 == []


def test_fxstatus_simbolo_invalido_422(harness):
    c, ch = _fastapi(OK)
    _compara(_next(harness, 'fxstatus', 'GET',
                   'http://x/api/forex/status?symbol=bitcoin', BASE, OK),
             c.get('/api/forex/status?symbol=bitcoin'), ch)
    assert ch == []


def test_fxstatus_upstream_500(harness):
    c, ch = _fastapi(QUEBRADO)
    _compara(_next(harness, 'fxstatus', 'GET', 'http://x/api/forex/status',
                   BASE, QUEBRADO), c.get('/api/forex/status'), ch)


def test_fxhist_ok_e_503(harness):
    c, ch = _fastapi(OK)
    rn = _compara(_next(harness, 'fxhist', 'GET',
                        'http://x/api/forex/history', BASE, OK),
                  c.get('/api/forex/history'), ch)
    _confere_alvo(rn, ch)
    c2, ch2 = _fastapi(QUEBRADO)
    _compara(_next(harness, 'fxhist', 'GET', 'http://x/api/forex/history',
                   BASE, QUEBRADO), c2.get('/api/forex/history'), ch2)


def test_fxstop_flag_off_503(harness):
    c, ch = _fastapi(OK, stop_bridge=False)
    _compara(_next(harness, 'fxstop', 'POST', 'http://x/api/forex/stop',
                   BASE, OK), c.post('/api/forex/stop'), ch)
    assert ch == []


def test_fxstop_url_nao_loopback_500(harness):
    env = dict(BASE)
    env['OMNIDAYT_DEMO_STOP_BRIDGE'] = '1'
    env['OMNIDAYT_DEMO_STOP_URL'] = 'http://10.0.0.9:8100'
    c, ch = _fastapi(OK, stop_bridge=True,
                     stop_url='http://10.0.0.9:8100')
    _compara(_next(harness, 'fxstop', 'POST', 'http://x/api/forex/stop',
                   env, OK), c.post('/api/forex/stop'), ch)
    assert ch == []


def test_fxstop_ok_e_indisponivel(harness):
    env = dict(BASE)
    env['OMNIDAYT_DEMO_STOP_BRIDGE'] = '1'
    c, ch = _fastapi(OK, stop_bridge=True)
    rn = _compara(_next(harness, 'fxstop', 'POST',
                        'http://x/api/forex/stop', env, OK),
                  c.post('/api/forex/stop'), ch)
    assert rn['fetch_calls'][0]['method'] == 'POST'
    assert chamadas_path(ch) == '/forex/demo/stop'
    c2, ch2 = _fastapi(REDE, stop_bridge=True)
    _compara(_next(harness, 'fxstop', 'POST', 'http://x/api/forex/stop',
                   env, REDE), c2.post('/api/forex/stop'), ch2)


def chamadas_path(ch):
    return ch[0]['path']


def test_fxstatus_symbol_repetido_primeiro_vence(harness):
    # f9t (Driver paridade real, 2 desvios): URLSearchParams.get =
    # PRIMEIRO valor. EURUSD,bitcoin -> 200; bitcoin,EURUSD -> 422.
    for url_next, url_fast, esperado in (
            ('http://x/api/forex/status?symbol=frxEURUSD&symbol=bitcoin',
             '/api/forex/status?symbol=frxEURUSD&symbol=bitcoin', 200),
            ('http://x/api/forex/status?symbol=bitcoin&symbol=frxEURUSD',
             '/api/forex/status?symbol=bitcoin&symbol=frxEURUSD', 422)):
        c, ch = _fastapi(OK)
        rn = _next(harness, 'fxstatus', 'GET', url_next, BASE, OK)
        assert rn['resultado']['status'] == esperado
        _compara(rn, c.get(url_fast), ch)
