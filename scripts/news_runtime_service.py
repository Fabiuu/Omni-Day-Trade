"""NewsRuntime como servico continuo de cadencia 45 min (v22q, dono
21:27:37 + 21:30:49). NAO faz trade nem chama modelo: so mantém o SQLite
de noticias fresco para o Fumi (janela fetched_at <= 1h com folga).

Requisitos implementados:
- instancia unica por RuntimeRoot: lock/PID exclusivo; se ja houver um
  vivo, sai com codigo 3 sem subir a segunda;
- prioridade de CPU baixa (nice +5 no POSIX, BELOW_NORMAL no Windows;
  falha de ajuste vira log, nunca derruba);
- 1o fetch roda logo no start (nao espera 45 min);
- dorme ate a proxima marca de 45 min em fatias de 5 s, checando o
  arquivo-stop; dorme entre ciclos, nunca em rajada;
- log com rotacao em <root>/logs/ (1 MiB x 3);
- guards do NewsRuntime (checkpoint 2h/RSS/db/disco) encerram limpo;
  parada graciosa registra o motivo no log e no status.
"""
import argparse
import asyncio
import atexit
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.jobs.news_runtime import NewsRuntime  # noqa: E402
from engine.jobs import rss_recovery  # noqa: E402

CADENCE_S = 45 * 60


def _pid_alive(pid):
    if type(pid) is not int or pid <= 0:
        return False
    if os.name == 'nt':
        # OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION); handle invalido =
        # processo morto. Sem psutil (zero dep nova).
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        kernel.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _acquire_pid_lock(path, log):
    """Lock exclusivo com PID. Retorna o fd ou None se ja houver vivo."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode('ascii'))
            return fd
        except FileExistsError:
            try:
                old = int(path.read_text(encoding='ascii').strip())
            except (ValueError, OSError):
                old = 0
            if _pid_alive(old):
                log.warning('instancia ja ativa com pid %s; nao sobe duas', old)
                return None
            # Lock obsoleto (processo morreu sem limpar): assume e segue.
            try:
                path.unlink()
            except OSError:
                return None
    return None


def _lower_priority(log):
    try:
        if os.name == 'nt':
            import ctypes
            kernel = ctypes.windll.kernel32
            # BELOW_NORMAL_PRIORITY_CLASS = 0x00004000 no processo atual.
            handle = kernel.GetCurrentProcess()
            kernel.SetPriorityClass(handle, 0x00004000)
        else:
            os.nice(5)
        log.info('prioridade de CPU baixa aplicada')
    except Exception as exc:
        log.warning('nao foi possivel baixar a prioridade (%s); seguindo',
                    type(exc).__name__)


def _setup_log(root):
    logs = root / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(logs / 'news_runtime_service.log',
                                  maxBytes=1024 * 1024, backupCount=3,
                                  encoding='utf-8')
    handler.setFormatter(logging.Formatter(
        '%(asctime)s %(levelname)s %(message)s'))
    log = logging.getLogger('news_runtime_service')
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    return log


async def _fxnewsbias_passo(pasta, log, now, work_root=None):
    """Opt-in ODT_FXNEWSBIAS_FETCH=1 (default OFF = legado byte-identico):
    1 passo do fetcher FXNewsBias por rodada (o proprio fetcher limita a
    1 busca a cada 3 h e para em 401/403/429). Nunca levanta, nunca
    atrasa o servico alem do timeout de 8 s, nunca loga a chave."""
    import os
    if (os.environ.get('ODT_FXNEWSBIAS_FETCH') or '') != '1':
        return
    try:
        from engine.data import fxnewsbias_fetch
        r = await asyncio.to_thread(
            fxnewsbias_fetch.ciclo, pasta,
            pasta if work_root is None else work_root, agora=now())
        log.info('fxnewsbias: %s', r)
    except Exception:
        log.info('fxnewsbias: erro')


async def _macro_oficial_passo(pasta, log, now, work_root=None):
    """Opt-in ODT_MACRO_OFICIAL_FETCH=1 (default OFF = legado byte-identico):
    1 passo da coleta BLS + Eurostat por rodada (o proprio coletor limita a 1
    busca por dia e fonte). Fora da decisao. Nunca levanta."""
    import os
    if (os.environ.get('ODT_MACRO_OFICIAL_FETCH') or '') != '1':
        return
    try:
        from engine.data import macro_oficial_fetch
        r = await asyncio.to_thread(
            macro_oficial_fetch.ciclo, pasta,
            pasta if work_root is None else work_root, agora=now())
        log.info('macro_oficial: %s', r)
    except Exception:
        log.info('macro_oficial: erro')


def _news_saude_passo(estado, work_root, now):
    """Saude da fonte 'news' (fora da coleta): OK se ao menos uma fonte do
    registro respondeu 'ok' na rodada, senao erro com o primeiro status.
    Le so o estado ja coletado; nunca levanta."""
    if work_root is None:
        return
    try:
        from engine.data.saude_fontes import registra
        st = [v.get('status') for v in (estado or {}).values()
              if isinstance(v, dict)]
        if not st:
            return
        if 'ok' in st:
            registra(work_root, 'news', True, agora=now())
        else:
            registra(work_root, 'news', False, str(st[0])[:60], agora=now())
    except Exception:
        pass


def _flags_passo(work_root, log, now):
    """Boot e cada rodada: grava na fonte de saude 'news_servico' o campo 'flags'
    (ODT_* efetivas deste processo; so nomes e valores logaveis, nunca caminho ou
    segredo) e loga. Confirma em segundos no /saude a flag da task de noticias."""
    try:
        from engine.data import saude_fontes as sf
        fl = sf.odt_efetivas()
        log.info('ODT efetivas: %s', fl)
        if work_root is not None:
            sf.registra(work_root, 'news_servico', True, agora=now())
            sf._atualiza(work_root, {'news_servico': {'flags': fl}})
        return fl
    except Exception as exc:
        log.info('flags: erro %s', type(exc).__name__)
        return None


async def _trading_times_passo(work_root, log, now, estado):
    """Opt-in ODT_TRADING_TIMES_CHECK=1 (default OFF = legado byte-identico): confere a
    tabela de janela do motor com o trading_times publico da Deriv, no maximo 1x/h (gate
    exato por tempo, checado no loop de 5 s; o arquivo de saude sobrevive a reinicio).
    So le e alerta/marca; nunca muda a janela de operacao. Nunca levanta."""
    import os
    if (os.environ.get('ODT_TRADING_TIMES_CHECK') or '') != '1' or work_root is None:
        return 'desligado'
    try:
        t = now()
        if t - estado.get('ult_gate', 0.0) < 60.0:
            return 'aguarda'
        estado['ult_gate'] = t
        from engine.data import trading_times_check as tt
        if not tt.deve_rodar(work_root, t):
            return 'aguarda'
        v = await tt.passo(work_root, t)
        log.info('trading_times: %s', v)
        return v
    except Exception as exc:
        log.info('trading_times: erro %s', type(exc).__name__)
        return 'erro'


async def _gdelt_doc_passo(pasta, log, now, sleep=asyncio.sleep, work_root=None):
    """Opt-in ODT_GDELT_DOC_FETCH=1 (default OFF = legado byte-identico):
    1 ciclo do GdeltDocClient por rodada, DEPOIS da coleta da rodada (que ja
    inclui o GDELT geopolitico) e com espera de 6.5 s: um limitador so
    (1 pedido/5 s por IP). Grava em ODT_GDELT_DOC_DB (o runner le a mesma
    tabela). Nunca levanta, timeout de 40 s. Saude: fonte 'gdelt_doc'
    em work_root/saude-fontes quando work_root e conhecido."""
    import os
    if (os.environ.get('ODT_GDELT_DOC_FETCH') or '') != '1':
        return 'desligado'
    db = (os.environ.get('ODT_GDELT_DOC_DB') or '').strip()
    if not db:
        db = str(Path(pasta) / 'gdelt_doc.sqlite')

    def _saude(ok, erro=None):
        if work_root is None:
            return
        try:
            from engine.data.saude_fontes import registra
            registra(work_root, 'gdelt_doc', ok, erro, agora=now())
        except Exception:
            pass
    try:
        from engine.data import backoff_429 as _bo
        from engine.data.gdelt_doc import run_doc_cycle
        _esp = _bo.espera_restante_s(pasta, 'gdelt_doc', now())
        if _esp > 0:
            # Backoff ativo (429 anterior): nenhum pedido; o dado em cache
            # segue valendo e a linha de saude diz 'limitado', nao 'erro'.
            log.info('gdelt_doc: limitado, proximo pedido em %d s', int(_esp))
            _saude(False, 'limitado')
            return 'limitado'
        await sleep(6.5)
        r = await asyncio.wait_for(run_doc_cycle(db, clock=now), timeout=40)
        itens = r.get('results') if type(r) is dict else None
        status = itens[0].get('status') if itens else None
        if itens and itens[0].get('http_status') == 429:
            _m = _bo.marca_429(pasta, 'gdelt_doc', now())
            log.info('gdelt_doc: 429, backoff %d s (n=%d)', int(_m['espera_s']), _m['n'])
            if work_root is not None:
                from engine.ops.erros_log import registra_erro
                registra_erro(work_root, 'gdelt_doc', 'FEED_429', 'HTTP429',
                              'limite de pedidos, backoff %d s' % int(
                                  _m['espera_s']), agora=now)
            _saude(False, 'limitado')
            return 'limitado'
        # Parcial bug 14: 'empty' e consulta bem-sucedida sem artigo
        # novo, nao falha - registrar como erro grudava FALHA/ATENCAO
        # antiga na saude mesmo com o servico coletando.
        ok = status in ('ok', 'empty')
        if ok:
            _bo.marca_ok(pasta, 'gdelt_doc')
        log.info('gdelt_doc: %s', status)
        _saude(ok, None if ok else 'status_%s' % (status,))
        return 'ok' if ok else 'falha'
    except Exception as exc:
        log.info('gdelt_doc: erro %s', type(exc).__name__)
        _saude(False, type(exc).__name__)
        return 'erro'


def estados_gdelt_events(resumo):
    """{'gdelt_events': (ok, erro), 'gdelt_gkg': (ok, erro)} a partir do
    resumo de process_new_files (detalhes por file_type). Falha de
    qualquer arquivo do tipo = falha; so ok/duplicado = ok. Parcial
    bug 14: ciclo COMPLETO (cycle_completed_at/entries_checked no
    resumo) sem detalhe do tipo = conferiu o lastupdate e nao havia
    arquivo novo desse tipo - e OK, nao ausencia de registro; sem
    registrar, o ultimo_ok envelhecia ate virar FALHA antiga com o
    servico coletando. Resumo sem marca de ciclo completo segue sem
    registrar nada. So nomes de status."""
    out = {}
    det = resumo.get('details') if type(resumo) is dict else None
    ciclo_completo = type(resumo) is dict and (
        type(resumo.get('cycle_completed_at')) in (int, float)
        or type(resumo.get('entries_checked')) is int)
    for tipo, fonte in (('events', 'gdelt_events'), ('gkg', 'gdelt_gkg')):
        sts = [d.get('status') for d in (det or ())
               if type(d) is dict and d.get('file_type') == tipo]
        if not sts:
            if ciclo_completo:
                out[fonte] = (True, None)
            continue
        if 'error' in sts:
            out[fonte] = (False, 'status_error')
        elif any(x in ('ok', 'skipped_duplicate') for x in sts):
            out[fonte] = (True, None)
        elif ciclo_completo and all(
                x == 'pending_geo' for x in sts):
            out[fonte] = (True, None)
    return out


_GDELT_EVENTS_ULTIMO = {}
GDELT_EVENTS_INTERVALO_S = 900
GDELT_EVENTS_FOLGA_S = 5


async def _gdelt_events_passo(pasta, log, now, work_root=None,
                              sleep=asyncio.sleep):
    """Opt-in ODT_GDELT_EVENTS_FETCH=1 (default OFF = legado byte-identico):
    1 ciclo do GdeltEventsClient (Events/GKG, lastupdate) por rodada, com
    timeout de 120 s, gravando em ODT_GDELT_EVENTS_DB (padrao
    <pasta>/gdelt_events.sqlite). Saude: fontes 'gdelt_events' e
    'gdelt_gkg' em work_root/saude-fontes. Nada do voto le essas tabelas
    hoje (o modulo nao tem consumidor). Throttle GDELT: no maximo 1 ciclo
    por 900 s (o feed lastupdate muda a cada 15 min) e folga de 5 s antes
    do pedido (1 pedido/5 s por IP, junto do passo Doc). Nunca levanta."""
    import os
    if (os.environ.get('ODT_GDELT_EVENTS_FETCH') or '') != '1':
        return 'desligado'
    db = (os.environ.get('ODT_GDELT_EVENTS_DB') or '').strip()
    if not db:
        db = str(Path(pasta) / 'gdelt_events.sqlite')
    try:
        _t = float(now())
        _ult = _GDELT_EVENTS_ULTIMO.get(db)
        if _ult is not None and 0 <= _t - _ult < GDELT_EVENTS_INTERVALO_S:
            return 'throttle'
        _GDELT_EVENTS_ULTIMO[db] = _t
        await sleep(GDELT_EVENTS_FOLGA_S)
    except Exception:
        return 'erro'

    def _saude(fonte, ok, erro=None):
        if work_root is None:
            return
        try:
            from engine.data.saude_fontes import registra
            registra(work_root, fonte, ok, erro, agora=now())
        except Exception:
            pass
    try:
        from engine.data import gdelt_events as _ge
        r = await asyncio.wait_for(_ge.run_events_cycle(db, clock=now),
                                   timeout=120)
        est = estados_gdelt_events(r)
        for fonte, (ok, erro) in est.items():
            _saude(fonte, ok, erro)
        log.info('gdelt_events: %s', {k: v[0] for k, v in est.items()})
        return 'ok' if est and all(v[0] for v in est.values()) else 'falha'
    except Exception as exc:
        log.info('gdelt_events: erro %s', type(exc).__name__)
        _saude('gdelt_events', False, type(exc).__name__)
        _saude('gdelt_gkg', False, type(exc).__name__)
        return 'erro'


HEARTBEAT_ARQ = 'news_service_heartbeat.json'
HEARTBEAT_INTERVALO_S = 30.0


def _heartbeat(pasta, estado, now, ultima_rodada, proxima_rodada,
               ativo=True, motivo=None):
    """Estado continuo do servico (escrita atomica tmp+replace via
    write_text_durable). O status.json do NewsRuntime so diz active=true
    durante a rodada; este arquivo diz que o PROCESSO esta vivo, mesmo
    dormindo entre rodadas. So numeros e rotulos. Nunca levanta."""
    try:
        from engine.ops.durable_json import write_text_durable
        corpo = dict(schema=1, service_active=bool(ativo), state=estado,
                     heartbeat_at=float(now()),
                     last_round_at=ultima_rodada, next_round_at=proxima_rodada,
                     pid=os.getpid())
        if motivo is not None:
            corpo['stop_reason'] = str(motivo)[:100]
        write_text_durable(Path(pasta) / HEARTBEAT_ARQ,
                           json.dumps(corpo, sort_keys=True) + '\n')
    except Exception:
        pass


async def _serve(args, log, now=time.time, monotonic=time.monotonic,
                 sleep=asyncio.sleep, client_factory=None):
    stop_path = Path(args.stop_file) if args.stop_file else None

    def should_stop():
        return stop_path is not None and stop_path.exists()

    status_path = Path(args.status)
    status_path.parent.mkdir(parents=True, exist_ok=True)
    if client_factory is None:
        import httpx

        def client_factory():
            return httpx.AsyncClient(timeout=httpx.Timeout(20),
                                     follow_redirects=False, trust_env=False)
    reason = 'stop_requested'
    _hb_ult = None
    _r0 = Path(getattr(args, 'root', None) or '.')
    _flags_passo(_r0.parent if _r0.name == 'news-runtime' else None, log, now)
    async with client_factory() as client:
        while True:
            if should_stop():
                break
            round_start = monotonic()
            _hb_ult = float(now())
            _heartbeat(status_path.parent, 'coletando', now, _hb_ult, None)
            log.info('rodada iniciada %s', datetime.fromtimestamp(
                now(), timezone.utc).isoformat())
            # v22q2 (gate Driver 21:58): instancia NOVA por rodada. O guard de
            # checkpoint (2h) e por instancia/processo e NAO pode matar o
            # servico continuo; RSS e relogio recomecam a cada rodada. Guards
            # de recurso (rss/db/disco/linhas) seguem fail-closed: encerram
            # o servico com o motivo.
            runtime = NewsRuntime(
                args.db, status_path, clock=now, monotonic=monotonic,
                include_batch_two=args.include_reviewed_batch_two,
                include_geopolitics=args.include_geopolitics,
                should_stop=should_stop,
                rss_kb=getattr(args, 'rss_kb', None))
            try:
                await runtime.collect_round(
                    client, sleep=sleep, context_output=args.context_output)
            finally:
                try:
                    runtime.report()
                finally:
                    runtime.close()
            # Issue #269 (decisão registrada 09/12): entre rodadas, destrava
            # latches http_404/403/429/ParseError com cooldown (6h) e teto
            # persistido por fonte. Antes desta issue NENHUMA recuperacao
            # rodava neste servico (produz latch eterno no 1o erro). Escopo
            # so nas classes http/ParseError: as classes de rede seguem sem
            # destrave aqui (sem mudanca de comportamento). Falha na
            # recuperacao NUNCA derruba o servico: loga a classe e segue.
            try:
                rss_recovery.unlatch_http_cooldown(
                    args.db, status_path, now=int(now()))
            except Exception as _exc_unlatch:
                log.warning('unlatch_http_cooldown falhou: %s',
                            type(_exc_unlatch).__name__)
            # Saude no work_root do motor (o painel /saude le work_root/saude-fontes);
            # sem o layout news-runtime cai no legado (pasta do status).
            _raiz = Path(getattr(args, 'root', None) or '.')
            _wr = _raiz.parent if _raiz.name == 'news-runtime' else None
            _news_saude_passo(getattr(runtime, 'state', None), _wr, now)
            _flags_passo(_wr, log, now)
            await _fxnewsbias_passo(status_path.parent, log, now, work_root=_wr)
            await _macro_oficial_passo(status_path.parent, log, now, work_root=_wr)
            await _gdelt_doc_passo(
                status_path.parent, log, now, sleep=sleep, work_root=_wr)
            await _gdelt_events_passo(
                status_path.parent, log, now, work_root=_wr, sleep=sleep)
            if runtime.stop_reason:
                log.info('encerrando: %s', runtime.stop_reason)
                reason = runtime.stop_reason
                break
            if should_stop():
                break
            # Dorme ate a marca de 45 min da rodada, em fatias de 5 s
            # checando o arquivo-stop (nunca rajada, nunca catch-up).
            target = round_start + CADENCE_S
            _tt_estado = {}
            _hb_prox = float(now()) + max(0.0, target - monotonic())
            _hb_t = None
            while not should_stop():
                remaining = target - monotonic()
                if remaining <= 0:
                    break
                _agora_m = monotonic()
                if _hb_t is None or _agora_m - _hb_t >= HEARTBEAT_INTERVALO_S:
                    _heartbeat(status_path.parent, 'dormindo', now, _hb_ult,
                               _hb_prox)
                    _hb_t = _agora_m
                await sleep(min(5.0, remaining))
                await _trading_times_passo(_wr, log, now, _tt_estado)
    # Shutdown limpo: grava status PARADO com timestamp antes de sair, para o
    # leitor nao ver service_active=true com heartbeat velho.
    _heartbeat(status_path.parent, 'parado', now, _hb_ult, None,
               ativo=False, motivo=reason)
    log.info('servico encerrado (%s)', reason)
    return reason


def _aplica_ff_cache_path(args):
    """--ff-cache-path vira ODT_NEWS_FF_CACHE_PATH so neste processo. Sem o
    argumento nada muda (env ja definida pelo operador e preservada)."""
    caminho = (getattr(args, 'ff_cache_path', None) or '').strip()
    if caminho:
        os.environ['ODT_NEWS_FF_CACHE_PATH'] = caminho


def main(argv=None, *, now=time.time, monotonic=time.monotonic):
    p = argparse.ArgumentParser()
    p.add_argument('--execute-approved-sources', action='store_true')
    p.add_argument('--root', required=True)
    p.add_argument('--db')
    p.add_argument('--status')
    p.add_argument('--include-reviewed-batch-two', action='store_true')
    p.add_argument('--include-geopolitics', action='store_true')
    p.add_argument('--context-output')
    p.add_argument('--stop-file')
    # Painel 24/7 (o dono): como tarefa propria o servico liga as MESMAS
    # fontes extras que o launcher passava por env ao irmao (FXNewsBias e
    # GDELT Doc). Opt-in; env ja definida pelo operador nao e sobrescrita.
    p.add_argument('--fontes-extras', action='store_true')
    # Cobertura AUD (opt-in): caminho do ff-calendar-cache.json do work-root.
    # So liga ODT_NEWS_FF_CACHE_PATH NESTE processo (leitura local, sem rede).
    p.add_argument('--ff-cache-path')
    args = p.parse_args(argv)
    if not args.execute_approved_sources:
        p.error('explicit approved sources flag required')
    root = Path(args.root)
    log = _setup_log(root)
    args.db = args.db or str(root / 'news' / 'news.sqlite')
    args.status = args.status or str(root / 'news' / 'news_runtime_status.json')
    _aplica_ff_cache_path(args)
    if args.fontes_extras:
        os.environ.setdefault('ODT_FXNEWSBIAS_FETCH', '1')
        os.environ.setdefault('ODT_GDELT_DOC_FETCH', '1')
        os.environ.setdefault('ODT_GDELT_DOC_DB', str(
            Path(args.status).parent / 'gdelt_doc.sqlite'))
        os.environ.setdefault('ODT_GDELT_EVENTS_FETCH', '1')
    lock_fd = _acquire_pid_lock(root / 'news' / 'news_runtime_service.pid',
                                log)
    if lock_fd is None:
        return 3
    atexit.register(lambda: os.close(lock_fd))
    atexit.register(lambda: Path(root / 'news' /
                                 'news_runtime_service.pid').unlink(
                                     missing_ok=True))
    _lower_priority(log)
    log.info('servico iniciando (pid %s, db %s)', os.getpid(), args.db)
    try:
        reason = asyncio.run(_serve(args, log, now=now, monotonic=monotonic))
    except KeyboardInterrupt:
        reason = 'stop_requested'
    log.info('fim: %s', reason)
    print(json.dumps({'status': 'stopped', 'stop_reason': reason},
                     sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
