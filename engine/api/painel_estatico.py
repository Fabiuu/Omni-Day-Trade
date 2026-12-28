"""Painel estatico + rotas /api/* servidos pela propria FastAPI (f9s).

decisão registrada: painel vira estatico (next export) servido pela FastAPI,
eliminando o processo Node (~83 MiB + conhost). As rotas de proxy que o
Next tinha (web/app/api/**/route.ts) nascem aqui com PARIDADE exata de
whitelist, codigos, corpos e headers (tests/test_painel_estatico.py).
ADITIVO e por flag: nada registra sem add_painel_estatico(); o modo
Node existente nao muda. Nada de remover tela ou feature.
"""
import json
import re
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
        if forex_root is not None:
            # Parcial bug 9 (campo build 603): no app instalado nao
            # existe engine em api_base; proxar gerava 502/503 (ou
            # pc:offline) a cada polling e o front registrava
            # 'forex/status unavailable', oscilando os votos. A fonte
            # local real e o cycle-log (mesma leitura do continuo);
            # sem linha/votos do par, base 'unavailable' marcada
            # (linha_simbolo=False) com 200 - o front descarta a base
            # e preserva o ultimo dado, sem spam de erro.
            return await continuo_status(request)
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
        symbol = symbol or None
        if symbol is not None and symbol not in _SIMBOLOS:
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
            # Payout atual no caminho local: o front le
            # contrato_aberto/ultimo_buy do status; o continuo nao
            # publica nenhum dos dois (so o relay), entao o painel
            # local mostrava 'sem dado' com trades no dia. Anexa o
            # ultimo buy real sanitizado (sem identificador).
            if type(dados) is dict:
                try:
                    from engine.application.forex_demo_relay import (
                        _ultimo_buy)
                    ub = _ultimo_buy(forex_root) or {}
                    payout = ub.get('payout')
                    if type(payout) in (int, float) \
                            and not isinstance(payout, bool):
                        dados['ultimo_buy'] = {
                            'payout': float(payout),
                            'purchase_time': ub.get('purchase_time')
                            if type(ub.get('purchase_time')) is int
                            else None,
                            'stake': ub.get('stake')
                            if type(ub.get('stake')) in (int, float)
                            else None}
                except Exception as exc:
                    from engine.data.saude_fontes import fallback
                    fallback('painel_estatico.ultimo_buy', exc)
            # Parcial bug 8 (campo build 603): sem linha do par, o 404
            # por desenho virava spam continuo no polling (a cada
            # ciclo do painel). A base 'unavailable' marcada
            # (linha_simbolo=False, status='unavailable') volta com
            # 200 e o front a descarta explicitamente
            # (aceitaStatusLocal), caindo para o relay sem esconder
            # os votos e sem erro de rede repetido.
            return _json(dados, 200, NO_STORE)
        async with await _cliente(api_base) as c:
            return await _busca_json(
                c, '/continuo/status' + (('?symbol=' + urllib.parse.quote(symbol)) if symbol else ''),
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

    # --- bug 8 (auditoria): rotas que o front chama e so existiam no
    # Next/Vercel. No app instalado davam 404 em polling continuo
    # (erros a cada ciclo, command a cada 15 s), o rodape ficava
    # 'fonte de erros indisponivel' para sempre e PARAR/PAUSAR (que no
    # local tambem tem source='relay') postavam em /relay/command 404.
    # Aqui elas nascem LOCAIS, dos arquivos do PC, mesmo shape.
    _KINDS_COMANDO = {'stop', 'resume', 'pause', 'unpause', 'set_stake',
                      'set_limite_diario', 'set_limite_sessao', 'backtest'}
    _FORMATO_VALOR = re.compile(r'[0-9]{1,6}(\.[0-9]{1,2})?')

    def _erros_locais(limit):
        from pathlib import Path as _P
        from datetime import datetime as _dt
        from engine.application.forex_demo_relay import sanitizar_erro
        rows = []
        try:
            linhas = (_P(forex_root) / 'invalid-responses.jsonl') \
                .read_text(encoding='utf-8', errors='replace') \
                .splitlines()
        except OSError:
            return rows
        for ln in reversed(linhas):
            if len(rows) >= limit:
                break
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if type(d) is not dict:
                continue
            try:
                epoch = int(_dt.fromisoformat(str(d.get('ts')))
                            .timestamp())
            except (ValueError, OverflowError):
                epoch = None
            rows.append({'ts_epoch': epoch,
                         'papel': str(d.get('role') or ''),
                         'modelo': str(d.get('model') or ''),
                         'corpo': sanitizar_erro(
                             str(d.get('body') or ''))})
        return rows

    async def relay_erros_local(request: Request):
        try:
            limite = int(request.query_params.get('limit', '50'))
        except ValueError:
            limite = 50
        limite = max(1, min(limite, 200))
        return _json(_erros_locais(limite), 200,
                     dict(NO_STORE, **{'X-Erros-Modo': 'local'}))

    async def relay_command_get_local():
        # Sem fila local: o estado real da pausa e a sentinela. Lista
        # vazia = nenhum comando pendente (nunca inventa ack).
        from pathlib import Path as _P
        pausa = _P(forex_root) / 'PAUSA_NORMAL'
        commands = []
        try:
            if pausa.is_file():
                commands.append(
                    {'kind': 'pause',
                     'ts': int(pausa.stat().st_mtime),
                     'ack': True, 'ack_result': 'paused'})
        except OSError:
            pass
        return _json({'commands': commands}, 200, NO_STORE)

    async def _executa_comando_local(kind, payload):
        from engine.application.forex_demo_relay import executar_comando
        try:
            resultado = executar_comando(forex_root, kind, payload)
        except (OSError, ValueError):
            return _json({'detail': 'Comando local indisponivel'}, 503)
        if 'recusado' in str(resultado):
            return _json({'detail': str(resultado),
                          'executed': False, 'result': resultado}, 400)
        return _json({'queued': False, 'executed': True,
                      'result': resultado,
                      'ts': int(time.time())}, 200, NO_STORE)

    async def relay_command_post_local(request: Request):
        try:
            body = await request.json()
        except Exception:
            return _json({'detail': 'JSON invalido'}, 400)
        if type(body) is not dict:
            return _json({'detail': 'JSON invalido'}, 400)
        kind = str(body.get('kind') or '')
        if kind not in _KINDS_COMANDO:
            return _json({'detail': 'Comando desconhecido'}, 400)
        payload = body.get('payload') or {}
        if type(payload) is not dict:
            return _json({'detail': 'Payload invalido'}, 400)
        # Mesmas validacoes de shape da rota Next (fail-closed); o
        # executar_comando revalida formato/REAL/exclusividade.
        if kind == 'set_stake':
            v = payload.get('stake_usd')
            if (type(v) is not str or not _FORMATO_VALOR.fullmatch(v)
                    or float(v) <= 0):
                return _json({'detail': 'Formato de valor invalido'}, 400)
        if kind in ('set_limite_diario', 'set_limite_sessao'):
            chave = ('limite_perda_diaria_usd'
                     if kind == 'set_limite_diario'
                     else 'limite_perda_sessao_usd')
            v = payload.get(chave)
            if (type(v) is not str or (v != '' and (
                    not _FORMATO_VALOR.fullmatch(v) or float(v) <= 0))):
                return _json({'detail': 'Formato de limite invalido'}, 400)
            if payload.get('origem') != 'humano' \
                    or payload.get(chave + '_origem') != 'humano':
                return _json(
                    {'detail': 'Limite so por clique humano no painel'},
                    400)
        if kind == 'backtest' and payload.get('grafico') not in (
                None, '0', '1'):
            return _json({'detail': 'Formato invalido'}, 400)
        return await _executa_comando_local(kind, payload)

    async def relay_log_test_local():
        # Autoteste local honesto: grava a linha de teste no canal de
        # erros do PC e confirma relendo. Nenhum comando ao motor.
        from pathlib import Path as _P
        from engine.ops.jsonl_seguro import append_linha
        ts = int(time.time())
        try:
            append_linha(
                _P(forex_root) / 'invalid-responses.jsonl',
                {'ts': time.strftime('%Y-%m-%dT%H:%M:%S+00:00',
                                     time.gmtime(ts)),
                 'role': 'WEB_LOG_SELFTEST', 'model': 'painel_autoteste',
                 'body': 'Teste controlado de persistencia do log; '
                         'nenhuma falha real e nenhum comando ao PC. '
                         '|| SOLUCAO: Nenhuma acao necessaria.'})
        except OSError:
            return _json({'persisted': False}, 503)
        rows = [r for r in _erros_locais(20)
                if r['papel'] == 'WEB_LOG_SELFTEST'
                and r['ts_epoch'] is not None
                and r['ts_epoch'] >= ts - 300]
        return _json({'persisted': bool(rows), 'rows': rows[:1]},
                     200, NO_STORE)

    async def forex_candles_local(request: Request):
        valores = request.query_params.getlist('symbol')
        symbol = (valores[0] if valores else '') or 'frxEURUSD'
        if symbol not in _SIMBOLOS:
            return _json({'detail': 'Ativo inválido'}, 422)
        from pathlib import Path as _P
        try:
            raw = json.loads((_P(forex_root) / 'state.json')
                             .read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return _json({'detail': 'State local indisponível'}, 503)
        if type(raw) is not dict:
            return _json({'detail': 'State local indisponível'}, 503)
        ts = raw.get('ts_epoch')
        ts = ts if type(ts) in (int, float) else 0
        age = max(0, int(time.time() - ts))
        lista = (raw.get('candles') or {}).get(symbol) \
            if type(raw.get('candles')) is dict else None
        candles = [c for c in (lista or [])
                   if type(c) is list and len(c) == 5
                   and all(type(v) in (int, float) for v in c)][-60:]
        sd = raw.get('stats_dia')
        stats = None
        if type(sd) is dict:
            stats = {
                'resultado_dia': sd.get('resultado_dia')
                if type(sd.get('resultado_dia')) in (int, float) else None,
                'trades_dia': sd.get('trades_dia')
                if type(sd.get('trades_dia')) in (int, float) else None,
                'limite_diario': None, 'parada_automatica': None}
            # Placar dia/total: o state.json ja publica wins/losses;
            # cortar aqui deixava o painel local em 'sem dado' com
            # trades no dia (o caminho relay ja repassava).
            for k in ('wins_dia', 'losses_dia',
                      'wins_total', 'losses_total'):
                v = sd.get(k)
                if type(v) is int and v >= 0:
                    stats[k] = v
        return _json({
            'schema_version': 1, 'symbol': symbol, 'granularity_s': 900,
            'candles': candles, 'stats_dia': stats,
            'saldo_demo': raw.get('saldo_demo')
            if type(raw.get('saldo_demo')) in (int, float) else None,
            'saldo_demo_ts': raw.get('saldo_demo_ts')
            if type(raw.get('saldo_demo_ts')) in (int, float) else None,
            'age_s': age,
            'status': 'observed' if 0 <= time.time() - ts <= 90
            else 'stale'}, 200, NO_STORE)

    async def forex_pause_local(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        acao = 'unpause' if type(body) is dict \
            and body.get('acao') == 'unpause' else 'pause'
        return await _executa_comando_local(acao, {'origin': 'painel-v7'})

    async def forex_stake_local(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        valor = str(body.get('stake_usd') or '') \
            if type(body) is dict else ''
        if not _FORMATO_VALOR.fullmatch(valor) or float(valor) <= 0:
            return _json({'detail': 'Formato de valor invalido'}, 400)
        return await _executa_comando_local(
            'set_stake', {'stake_usd': valor})

    def _config_motor():
        from pathlib import Path as _P
        try:
            cfg = json.loads((_P(forex_root) / 'odt-config.json')
                             .read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        return cfg if type(cfg) is dict else {}

    async def forex_limite_get_local():
        cfg = _config_motor()
        real_ativo = False
        try:
            from engine.ops import real_config
            real_ativo = bool(real_config.ativo_e_valido(
                real_config.carregar(forex_root)))
        except Exception:
            real_ativo = False
        out = {'ok': True, 'real_ativo': real_ativo}
        for chave in ('limite_perda_diaria_usd',
                      'limite_perda_diaria_usd_pendente',
                      'limite_perda_sessao_usd',
                      'limite_perda_sessao_usd_pendente'):
            v = cfg.get(chave)
            out[chave] = v if type(v) is str and v else None
        return _json(out, 200, NO_STORE)

    async def forex_limite_post_local(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        if type(body) is not dict:
            return _json({'detail': 'JSON invalido'}, 400)
        kind = str(body.get('kind') or '')
        if kind not in ('set_limite_diario', 'set_limite_sessao'):
            return _json({'detail': 'Comando desconhecido'}, 400)
        chave = ('limite_perda_diaria_usd'
                 if kind == 'set_limite_diario'
                 else 'limite_perda_sessao_usd')
        valor = body.get('valor')
        if type(valor) is not str or (valor != '' and (
                not _FORMATO_VALOR.fullmatch(valor)
                or float(valor) <= 0)):
            return _json({'detail': 'Formato de limite invalido'}, 400)
        origem = body.get('origem')
        return await _executa_comando_local(kind, {
            chave: valor, 'origem': origem,
            chave + '_origem': origem})

    async def forex_market_local():
        # Indices/VIX sao fontes WEB (Vercel); no app local nao ha
        # coleta delas. Itens honestos 'unavailable' no mesmo shape,
        # nunca numero inventado nem 404 em polling.
        agora = int(time.time())
        itens = [
            ('SP500', 'S&P / US 500'), ('NASDAQ100', 'Nasdaq / US Tech 100'),
            ('DAX', 'DAX / Germany 40'), ('NIKKEI225', 'Nikkei / Japan 225'),
            ('DXY', 'DXY aproximado'), ('VIX', 'VIX · medo/estresse')]
        return _json({'items': [
            {'id': i, 'label': rotulo,
             'source': 'fonte web (painel online)', 'url': '',
             'value': None, 'asOf': None, 'checkedAt': agora,
             'state': 'unavailable',
             'note': 'Sem coleta desta fonte no app local.'}
            for i, rotulo in itens]}, 200, NO_STORE)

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
        # bug 8: paridade local das rotas que o front chama.
        app.add_api_route('/api/forex/relay/erros', relay_erros_local,
                          methods=['GET'])
        app.add_api_route('/api/forex/relay/command',
                          relay_command_get_local, methods=['GET'])
        app.add_api_route('/api/forex/relay/command',
                          relay_command_post_local, methods=['POST'])
        app.add_api_route('/api/forex/relay/log-test',
                          relay_log_test_local, methods=['POST'])
        app.add_api_route('/api/forex/candles', forex_candles_local,
                          methods=['GET'])
        app.add_api_route('/api/forex/pause', forex_pause_local,
                          methods=['POST'])
        app.add_api_route('/api/forex/stake', forex_stake_local,
                          methods=['POST'])
        app.add_api_route('/api/forex/limite', forex_limite_get_local,
                          methods=['GET'])
        app.add_api_route('/api/forex/limite', forex_limite_post_local,
                          methods=['POST'])
        app.add_api_route('/api/forex/market', forex_market_local,
                          methods=['GET'])
    if static_dir:
        # item 31 (carga da tela principal): o export vai sem
        # compressao (fonte+CSS+JS somam ~1,8 MB por carga fria).
        # GZip so com static_dir; respostas pequenas (<1 KB) e
        # clientes sem Accept-Encoding seguem byte-identicos.
        from starlette.middleware.gzip import GZipMiddleware
        app.add_middleware(GZipMiddleware, minimum_size=1024)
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
