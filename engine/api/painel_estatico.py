"""Painel estatico + rotas /api/* servidos pela propria FastAPI (f9s).

decisão registrada: painel vira estatico (next export) servido pela FastAPI,
eliminando o processo Node (~83 MiB + conhost). As rotas de proxy que o
Next tinha (web/app/api/**/route.ts) nascem aqui com PARIDADE exata de
whitelist, codigos, corpos e headers (tests/test_painel_estatico.py).
ADITIVO e por flag: nada registra sem add_painel_estatico(); o modo
Node existente nao muda. Nada de remover tela ou feature.
"""
import sqlite3
import time
import urllib.parse

import httpx
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from fastapi import Request
from fastapi.responses import JSONResponse

TIMEOUT_PADRAO_S = 3.0
NO_STORE = {'Cache-Control': 'no-store'}
BASE_PADRAO = 'http://127.0.0.1:8000'

# whitelist IDENTICA a web/app/api/painel/[...path]/route.ts
_PERMITIDOS = {
    'status', 'live', 'scoreboard', 'curve', 'preview-meta',
    'shadow/structure', 'shadow/confidence', 'shadow/validation',
}
# whitelist IDENTICA a web/app/api/forex/status/route.ts
_SIMBOLOS = set(FOREX_UNIVERSE_20261112)


def _json(corpo, status, headers=None):
    return JSONResponse(corpo, status_code=status,
                        headers=headers or {})


async def _busca_json(cliente, caminho, detalhe_503, *, metodo='GET',
                      corpo_offline=None):
    """Espelha o fetch dos route.ts: QUALQUER resposta nao-ok (4xx/5xx),
    timeout, erro de rede ou corpo nao-JSON cai no MESMO 503 com o
    detail do route; 200 JSON repassa com no-store.
    Excecao (#323/#335, so /api/forex/status): com corpo_offline, so
    falha de conexao devolve 200 pc:offline; timeout 504, HTTP
    nao-2xx e payload invalido 502 com origem/latencia — PC offline nao e erro
    do painel; o painel ja mostra 'SEM CONEXAO COM O PC' e trata
    corpo sem schema_version como sem dado."""
    inicio = time.monotonic()

    def _origem(tipo, codigo):
        return {'tipo': tipo, 'codigo': codigo,
                'latencia_ms': max(0, int((time.monotonic() - inicio) * 1000))}

    try:
        if metodo == 'POST':
            resp = await cliente.post(caminho)
        else:
            resp = await cliente.get(caminho)
    except httpx.TimeoutException:
        if corpo_offline is not None:
            return _json({'detail': detalhe_503,
                          'origem': _origem('timeout', None)}, 504, NO_STORE)
        return _json({'detail': detalhe_503}, 503)
    except httpx.HTTPError:
        if corpo_offline is not None:
            corpo = dict(corpo_offline)
            corpo['origem'] = _origem('conexao', None)
            return _json(corpo, 200, NO_STORE)
        return _json({'detail': detalhe_503}, 503)
    if not resp.is_success:
        if corpo_offline is not None:
            return _json({'detail': detalhe_503,
                          'origem': _origem('http', resp.status_code)},
                         502, NO_STORE)
        return _json({'detail': detalhe_503}, 503)
    try:
        dados = resp.json()
    except ValueError:
        if corpo_offline is not None:
            return _json({'detail': detalhe_503,
                          'origem': _origem('payload_invalido',
                                             resp.status_code)},
                         502, NO_STORE)
        return _json({'detail': detalhe_503}, 503)
    if corpo_offline is not None and not isinstance(dados, dict):
        return _json({'detail': detalhe_503,
                      'origem': _origem('payload_invalido',
                                         resp.status_code)}, 502, NO_STORE)
    return _json(dados, 200, NO_STORE)


def _loopback_ou_none(url):
    try:
        host = urllib.parse.urlparse(url).hostname
    except ValueError:
        return None
    return url if host in ('127.0.0.1', 'localhost') else None


def add_painel_estatico(app, *, static_dir=None, api_base=BASE_PADRAO,
                        readonly=True, stop_bridge=False,
                        stop_url='http://127.0.0.1:8100',
                        transport=None, timeout_s=TIMEOUT_PADRAO_S,
                        cache_estatico=False, forex_root=None):
    """Registra as rotas /api/* (paridade Next) e, com static_dir, serve
    o export estatico do painel. readonly: espelha OMNIDAYT_PAINEL_READONLY.
    stop_bridge/stop_url: espelham OMNIDAYT_DEMO_STOP_BRIDGE/_URL (POST
    /api/forex/stop). transport: httpx transport injetavel p/ testes.
    forex_root (v22x36b, Driver 15:35): work_root LOCAL do motor DEMO;
    quando presente, /api/forex/relay/status e /api/forex/relay/trades
    nascem dos arquivos do PC (state.json/espelho, leitura ro) e
    /api/forex/history + /api/continuo/status leem o local em vez de
    proxar o engine em execucao. Default None = byte-identico."""

    async def _cliente(base):
        return httpx.AsyncClient(transport=transport, base_url=base,
                                 timeout=timeout_s)

    async def painel_proxy(request: Request):
        trecho = request.path_params['caminho'].strip('/')
        if trecho not in _PERMITIDOS:
            return _json({'detail': 'Caminho não disponível no modo somente leitura'}, 404)
        alvo = ('/api/' + trecho) if trecho.startswith('shadow/') \
            else ('/' + trecho)
        if request.url.query:
            alvo += '?' + request.url.query
        async with await _cliente(api_base) as c:
            return await _busca_json(c, alvo,
                                     'API do ensaio indisponível')

    async def painel_proxy_post(request: Request):
        return _json({'detail': 'Modo somente leitura'}, 405)

    async def painel_mode():
        return _json({'readonly': readonly}, 200, NO_STORE)

    async def forex_status(request: Request):
        # f9t (Driver paridade real): URLSearchParams.get pega o
        # PRIMEIRO symbol repetido; QueryParams.get pegava o ultimo
        valores = request.query_params.getlist('symbol')
        symbol = valores[0] if valores else ''
        symbol = symbol or 'frxEURUSD'
        if symbol not in _SIMBOLOS:
            return _json({'detail': 'Ativo inválido'}, 422)
        async with await _cliente(api_base) as c:
            # #323: PC/relay inalcancavel -> 200 {pc:'offline'} em
            # vez de 503, igual ao route.ts; o painel nao registra
            # erro falso.
            return await _busca_json(
                c, '/forex/status?symbol=' + urllib.parse.quote(symbol),
                'Status Forex indisponível',
                corpo_offline={'pc': 'offline'})

    async def continuo_status(request: Request):
        # v22x12 (decisão registrada): paridade com
        # web/app/api/continuo/status/route.ts - proxy read-only do
        # runner CONTINUO (cycle-log real, v22x11 /continuo/status).
        valores = request.query_params.getlist('symbol')
        symbol = valores[0] if valores else ''
        symbol = symbol or 'frxEURUSD'
        if symbol not in _SIMBOLOS:
            return _json({'detail': 'Ativo inválido'}, 422)
        if forex_root is not None:
            # v22x36b (Driver 15:35): leitura LOCAL do work_root
            # (cycle-log/decisions), sem o proxy p/ o engine 18131.
            try:
                from engine.storage import continuo_status as _cont
                dados = _cont.read_continuo_status(
                    forex_root, symbol=symbol, now_epoch=time.time())
            except ValueError as exc:
                if str(exc) == 'invalid_symbol':
                    return _json({'detail': 'Ativo inválido'}, 422)
                return _json({'detail': 'Status do contínuo indisponível'},
                             503)
            except (OSError, sqlite3.Error, TypeError, KeyError):
                return _json({'detail': 'Status do contínuo indisponível'},
                             503)
            if dados.get('linha_simbolo') is not True:
                # update1 (decisão registrada via parent): sem linha do par
                # pedido, a base 'unavailable' (200) era aceita pelo
                # frontend estrito (v0.symbol===symbol) e ESCONDIA o
                # relay, que tem os votos do par operado/mais recente.
                # 404 honesto: o painel cai para o relay (mesma fonte
                # da Vercel). Com linha do par, segue o 200 de sempre.
                return _json({'detail': 'Sem ciclo deste par no work '
                                        'local; o painel usa o relay'},
                             404)
            return _json(dados, 200, NO_STORE)
        async with await _cliente(api_base) as c:
            return await _busca_json(
                c, '/continuo/status?symbol=' + urllib.parse.quote(symbol),
                'Status do contínuo indisponível')

    async def forex_history():
        if forex_root is not None:
            # v22x36b (Driver 15:35): historico REAL do host local
            # (forex_demo.sqlite ro) em vez do proxy p/ o engine.
            try:
                from engine.storage.forex_demo_state import (
                    read_forex_demo_state)
                dados = read_forex_demo_state(forex_root, limit=50)
            except ValueError as exc:
                if str(exc) == 'invalid_limit':
                    return _json({'detail': 'Limite inválido'}, 422)
                if str(exc) in ('host_database_required',
                                'foreign_database'):
                    # v22x351 (Driver 23/11, prova em 3102): sem o
                    # sqlite legado o historico vem do ESPELHO real
                    # ops/DEMO/ (source='local_mirror_history') -
                    # nunca 503 falso quando ha operacoes reais.
                    from engine.application.forex_demo_relay import (
                        ler_historico_espelho)
                    dados = ler_historico_espelho(forex_root, limit=50)
                    return _json(dados, 200, NO_STORE)
                return _json({'detail': 'Histórico local indisponível'},
                             503)
            except (OSError, sqlite3.Error):
                return _json({'detail': 'Histórico local indisponível'},
                             503)
            return _json(dados, 200, NO_STORE)
        async with await _cliente(api_base) as c:
            return await _busca_json(c, '/forex/history',
                                     'Histórico Forex indisponível')

    async def relay_status_local():
        # v22x36b (Driver 15:35): /api/forex/relay/status lido do
        # work_root LOCAL (state.json do launcher + cycle-log +
        # recibos) - o PC nao depende do Supabase nem do engine.
        # Mesmo shape da linha odt_status que a Vercel devolve.
        try:
            from engine.application.forex_demo_relay import montar_status
            dados = montar_status(forex_root)
        except Exception:
            return _json({'detail': 'Status do motor local indisponível'},
                         503)
        return _json(dados, 200, NO_STORE)

    async def backup_status_local():
        # v22x37u: estado simples do backup (ok/falhou/atrasado/sem_backup),
        # sem segredo, para o aviso do painel.
        try:
            from engine.ops.backup_status import ler, drive_estado
            dados = ler(forex_root)
            dados['drive'] = drive_estado(forex_root)
        except Exception:
            return _json({'detail': 'Estado do backup indisponível'}, 503)
        return _json(dados, 200, NO_STORE)

    from engine.ops.health_alert import HealthAlerter
    alertador_saude = HealthAlerter()

    async def recusas_local():
        # recusas DEMO (por que o robo nao entrou): so leitura do
        # work_root local, mesmo painel 24/7.
        try:
            from engine.storage.forex_demo_memory_json import ler_recusas
            dados = ler_recusas(forex_root)
        except Exception:
            return _json({'detail': 'Recusas indisponiveis'}, 503)
        return _json(dados, 200, NO_STORE)

    async def saude_local():
        # w75: painel de saude etapa 2 (acesso_host + retry de escrita),
        # so leitura de JSON locais; caminho do watchdog via env.
        try:
            import os
            from engine.data.saude_fontes import (
                mercado_aberto_agora, painel_saude)
            dados = painel_saude(
                forex_root, os.getenv('ODT_NETWORK_WATCHDOG_JSON'),
                mercado_aberto=mercado_aberto_agora(work_root=forex_root))
            # alertas NOVOS com cooldown (so prepara; nada e enviado)
            from engine.ops.health_alert import alertas_novos_de_fontes
            dados['alertas_novos'] = alertas_novos_de_fontes(
                alertador_saude, dados.get('fontes') or {}, time.time())
        except Exception:
            return _json({'detail': 'Saude indisponivel'}, 503)
        return _json(dados, 200, NO_STORE)

    async def relay_trades_local(request: Request):
        # v22x36b (Driver 15:35): /api/forex/relay/trades do espelho
        # real ops/DEMO/ local. Lista vazia = sem trades (nunca inventa).
        try:
            limite = int(request.query_params.get('limit', '50'))
        except ValueError:
            limite = 50
        limite = max(1, min(limite, 200))
        try:
            from engine.application.forex_demo_relay import (
                ler_trades_espelho)
            dados = ler_trades_espelho(forex_root, limit=limite)
        except Exception:
            return _json({'detail': 'Trades do espelho local indisponíveis'},
                         503)
        return _json(dados, 200, NO_STORE)

    async def forex_stop():
        # v22x351 (decisão registrada): PARAR TUDO do app LOCAL grava o
        # STOP_DONO DIRETO no work_root (mesmo modo ARQUIVO do stop
        # server dedicado, forex_demo_stop_server) - sem depender do
        # engine 18131 nem da ponte 8137. Falha de escrita = 503,
        # nunca ack falso. O runner e o watchdog ja honram a sentinela.
        if forex_root is not None:
            from pathlib import Path as _P
            from engine.application.forex_demo_stop_server import (
                _gravar_stop_file)
            try:
                _gravar_stop_file(_P(forex_root) / 'STOP_DONO')
            except OSError:
                return _json({'stopped': False, 'ack': False,
                              'environment': 'demo',
                              'stop_file_written': False,
                              'error': 'stop_file_write_failed'}, 503)
            return _json({'stopped': True, 'ack': True,
                          'persistent_kill': True,
                          'environment': 'demo',
                          'stop_file_written': True,
                          'orders_retracted': False,
                          'execution_allowed': False,
                          'purchase_allowed': False}, 200, NO_STORE)
        if not stop_bridge:
            return _json({'detail': 'Parada dedicada desabilitada (flag OFF)'}, 503)
        base = _loopback_ou_none(stop_url)
        if base is None:
            return _json({'detail': 'Ponte STOP dedicada deve ser loopback'}, 500)
        async with await _cliente(base) as c:
            return await _busca_json(c, '/forex/demo/stop',
                                     'Ponte STOP dedicada indisponivel',
                                     metodo='POST')

    async def forex_resume():
        # v22x4 (decisão registrada): RETOMAR (so o dono aperta) — remove o
        # STOP_DONO persistente via mesma ponte loopback dedicada.
        # v22x351 (decisão registrada): no app LOCAL remove DIRETO o
        # STOP_DONO do work_root. Idempotente (ausente = resumed true);
        # falha de remocao = 503 (nunca confirma sem remover).
        if forex_root is not None:
            from pathlib import Path as _P
            try:
                (_P(forex_root) / 'STOP_DONO').unlink(missing_ok=True)
            except OSError:
                return _json({'resumed': False, 'environment': 'demo',
                              'error': 'stop_file_remove_failed'}, 503)
            return _json({'resumed': True, 'environment': 'demo',
                          'stop_file_present': False}, 200, NO_STORE)
        if not stop_bridge:
            return _json({'detail': 'Parada dedicada desabilitada (flag OFF)'}, 503)
        base = _loopback_ou_none(stop_url)
        if base is None:
            return _json({'detail': 'Ponte STOP dedicada deve ser loopback'}, 500)
        async with await _cliente(base) as c:
            return await _busca_json(c, '/forex/demo/resume',
                                     'Ponte STOP dedicada indisponivel',
                                     metodo='POST')

    app.add_api_route('/api/painel/mode', painel_mode, methods=['GET'])
    app.add_api_route('/api/painel/{caminho:path}', painel_proxy,
                      methods=['GET'])
    app.add_api_route('/api/painel/{caminho:path}', painel_proxy_post,
                      methods=['POST'])
    app.add_api_route('/api/forex/status', forex_status, methods=['GET'])
    app.add_api_route('/api/continuo/status', continuo_status,
                      methods=['GET'])
    app.add_api_route('/api/forex/history', forex_history, methods=['GET'])
    app.add_api_route('/api/forex/stop', forex_stop, methods=['POST'])
    app.add_api_route('/api/forex/resume', forex_resume, methods=['POST'])
    if forex_root is not None:
        # v22x36b (Driver 15:35): rotas relay LOCAIS (arquivos do PC).
        app.add_api_route('/api/forex/relay/status', relay_status_local,
                          methods=['GET'])
        app.add_api_route('/api/forex/relay/trades', relay_trades_local,
                          methods=['GET'])
        app.add_api_route('/api/backup/status', backup_status_local,
                          methods=['GET'])
        app.add_api_route('/api/saude', saude_local, methods=['GET'])
        app.add_api_route('/api/recusas', recusas_local, methods=['GET'])
    if static_dir:
        from fastapi.staticfiles import StaticFiles

        class _EstaticoExport(StaticFiles):
            # Next export sem trailingSlash gera config.html, mas os
            # links do painel usam /config: StaticFiles(html=True) so
            # resolve diretorio/index.html e devolve 404 em /config.
            # Reescrita fechada: rota sem extensao so vira <rota>.html
            # ou <rota>/index.html se o arquivo existir no export; o
            # resto segue 404 honesto (nada de SPA fallback generico).
            async def __call__(self, scope, receive, send):
                if scope.get('type') == 'http':
                    from pathlib import Path as _P
                    limpo = str(scope.get('path') or '').strip('/')
                    if limpo and '.' not in limpo.rsplit('/', 1)[-1]:
                        raiz = _P(static_dir)
                        for candidato in (limpo + '.html',
                                          limpo + '/index.html'):
                            if (raiz / candidato).is_file():
                                scope = dict(scope)
                                scope['path'] = '/' + candidato
                                break
                await super().__call__(scope, receive, send)

        app.mount('/', _EstaticoExport(directory=static_dir, html=True),
                  name='painel-estatico')
    if static_dir and cache_estatico:
        # f9w (decisão registrada): assets do export com hash no nome sao
        # imutaveis - cache longo evita refetch a cada recarga (menos
        # RAM/CPU de renderer). ADITIVO, OFF por padrao; so 200 e so
        # /_next/static/ (o HTML e as /api/* seguem no-store).
        @app.middleware('http')
        async def _cache_assets_imutaveis(request, call_next):
            resposta = await call_next(request)
            if (resposta.status_code == 200
                    and request.url.path.startswith('/_next/static/')):
                resposta.headers['Cache-Control'] = (
                    'public, max-age=31536000, immutable')
            return resposta
    return app
