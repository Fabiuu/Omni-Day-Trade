# -*- coding: utf-8 -*-
# Teste DEV v22m2f4 (decisão registrada / 22:57:37): launcher de producao
# DEMO (app real do ensaio 5) liga o watchdog de tick junto com o
# supervisor de reconnect; o diag leva close code/reason do WebSocket,
# RTT do ultimo pong e o evento resubscribe com a geracao da conexao.
# NADA em modo REAL; ping permanece 3s/5s (a causa da morte das
# 22:42:52 ainda nao esta provada — o diag novo e o que fecha isso).
import asyncio
import importlib.util
import json
import pathlib
import sys
import threading
import time

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import scripts.aceite_1_live_demo as runner  # noqa: E402
from engine.data.current_public_stream import StreamStopped  # noqa: E402
from engine.data.deriv_demo_readonly import DemoReadOnlyError  # noqa: E402
from engine.data.forex_public_feed import ForexPublicFeed, PAIRS  # noqa: E402

NOW = 1700000040
SYM = PAIRS[0]


def _tick(f, epoch=NOW, sub='fixture'):
    return dict(msg_type='tick', req_id=2, echo_req=f.requests()[1],
                subscription=dict(id=sub),
                tick=dict(symbol=f.config.symbol, epoch=epoch, quote=1.2))


def _seed(f, now=NOW, mono=100.0, sub='fixture'):
    f.ingest_tick(json.dumps(_tick(f, now, sub)), received_epoch=now,
                  monotonic_now=mono)


# ---- (a) launcher de producao DEMO (app real do ensaio 5) ----------

def test_launcher_ensaio5_liga_watchdog_e_reconnect():
    src = (REPO / 'ops' / 'host' / 'supvervisao_ensaio5.ps1') \
        .read_text(encoding='utf-8-sig')
    argv = src.split('$argLine = (@(', 1)[1].split(') | ForEach-Object', 1)[0]
    assert "'--feed-tick-watchdog-s', '10'" in argv
    assert "'--feed-reconnect', 'on'" in argv
    # nada de modo REAL no launcher
    assert '--real' not in argv


def test_config_do_ensaio5_com_watchdog_e_valida(tmp_path, capsys):
    def _boom(args):
        raise AssertionError('nao pode tocar em LLM/conta/vault')

    async def _probe_boom(**kw):
        raise AssertionError('probe nao pode rodar no validate-only')

    argv = ['--aceite1-live-demo', '--synthetic-r100',
            '--db-path', str(tmp_path / 'a.sqlite'),
            '--work-root', str(tmp_path / 'work'),
            '--service', 'deriv', '--username', 'u', '--pin', '1234',
            '--llm-service', 'nv', '--llm-username', 'lu',
            '--code-hash', '0' * 40,
            '--feed-reconnect', 'on', '--feed-tick-watchdog-s', '10',
            '--validate-config-only']
    code = asyncio.run(runner.run(
        session_factory=_boom, llm_factory=_boom, calendar_factory=_boom,
        sleep=asyncio.sleep, market_probe=_probe_boom, argv=argv))
    saida = json.loads(capsys.readouterr().out)
    assert code == 0 and saida['status'] == 'config_valid'


# ---- (b/c) diag: close code/reason + ultimo pong --------------------

def test_diag_leva_close_code_e_reason_ascii():
    from websockets.exceptions import ConnectionClosedError
    from websockets.frames import Close
    exc = ConnectionClosedError(
        Close(1011, 'keepalive ping timeout'), None)
    info = runner._sanitize_pump_error(exc, phase='recv', symbol='R_100',
                                       feeds={}, pong_s=0.012)
    assert info['close_code'] == 1011
    assert info['close_reason'] == 'keepalive ping timeout'
    assert info['last_pong_rtt_s'] == 0.012


def test_diag_reason_nao_ascii_vai_so_comprimento():
    class _Exc(Exception):
        code = 1006
        reason = 'motivo com acentua\xe7\xe3o e bytes \xff'

    info = runner._sanitize_pump_error(_Exc('x'), phase='recv',
                                       symbol='R_100', feeds={})
    assert info['close_code'] == 1006
    assert 'close_reason' not in info
    assert info['close_reason_len'] == len(_Exc('x').reason)


def test_diag_sem_reason_nao_inventa_campo():
    info = runner._sanitize_pump_error(ValueError('x'), phase='connect',
                                       symbol='R_100', feeds={})
    assert 'close_reason' not in info
    assert 'close_reason_len' not in info
    assert 'last_pong_rtt_s' not in info


# ---- (d) evento resubscribe com geracao da conexao -------------------

def test_resubscribe_marcado_so_depois_de_reset():
    feed = ForexPublicFeed(SYM)
    _seed(feed)
    # sem reconexao: troca de id continua fail-closed
    with pytest.raises(StreamStopped) as ei:
        _seed(feed, now=NOW + 2, mono=102.0, sub='outra-id')
    assert ei.value.args[0] == 'subscription_changed'
    assert feed.last_resubscribe is None
    # reconexao nossa: reset marca a geracao e o id novo e aceito
    feed.reset_para_reconnect()
    assert feed.conn_seq == 1
    _seed(feed, now=NOW + 4, mono=104.0, sub='nova-id-da-deriv')
    assert feed.subscription_id == 'nova-id-da-deriv'
    assert feed.last_resubscribe == dict(event='resubscribe', conn_seq=1,
                                         frame=1)
    info = runner._sanitize_pump_error(RuntimeError('x'), phase='recv',
                                       symbol='R_100',
                                       feeds={'R_100': feed})
    assert info['feed_resubscribe']['R_100']['conn_seq'] == 1


def test_segunda_geracao_de_conexao_marca_conn_seq_2():
    feed = ForexPublicFeed(SYM)
    _seed(feed)
    feed.reset_para_reconnect()
    _seed(feed, now=NOW + 2, mono=102.0, sub='id-a')
    feed.reset_para_reconnect()
    _seed(feed, now=NOW + 4, mono=104.0, sub='id-b')
    assert feed.last_resubscribe['conn_seq'] == 2


# ---- (e) queda de proposito (ConnectionClosed real) volta limpa ------

def test_queda_proposito_connectionclosed_volta_sem_violacao():
    from websockets.exceptions import ConnectionClosedError
    from websockets.frames import Close
    tentativas = []

    async def pump(feeds, stop_flag, diag=None, **kw):
        tentativas.append(len(tentativas) + 1)
        if diag is not None:
            diag['reconnect_attempt'] = len(tentativas)
        if len(tentativas) == 1:
            exc = ConnectionClosedError(Close(1006, 'abnormal'), None)
            if diag is not None:
                # mesma escrita do pump real no except (diag.clear + sanitize)
                diag.clear()
                diag.update(runner._sanitize_pump_error(
                    exc, 'recv', 'R_100', feeds, pong_s=0.021))
            raise exc
        return  # segunda tentativa: conexao nova, segue limpo

    feeds = {SYM: ForexPublicFeed(SYM)}
    _seed(feeds[SYM])
    diag = {}
    asyncio.run(runner._feed_pump_supervised(
        feeds, {'stop': False}, max_attempts=3, diag=diag,
        pump=pump))
    assert len(tentativas) == 2
    assert feeds[SYM].conn_seq == 1  # reset entre tentativas
    # o diag da tentativa 1 (close code/reason/pong) SOBREVIVE a volta
    assert diag['exception'] == 'ConnectionClosedError'
    assert diag['close_code'] == 1006
    assert diag['last_pong_rtt_s'] == 0.021
    assert diag['reconnect_attempts'][0]['error_class'] == \
        'ConnectionClosedError'


# ---- (f) FEED_RESUBSCRIBE no feed-ticks.jsonl ------------------------

def _roda_watch(feed, tmp_path):
    stop_flag = {'stop': False}

    def _run():
        asyncio.run(runner._feed_tick_watch(
            {SYM: feed}, tmp_path, stop_flag,
            monotonic=time.monotonic,
            utc=lambda: float(NOW), sleep=asyncio.sleep,
            interval_s=0.01, diag={}))

    th = threading.Thread(target=_run)
    th.start()
    time.sleep(0.3)
    stop_flag['stop'] = True
    th.join(timeout=10)
    assert not th.is_alive()
    arq = tmp_path / 'feed-ticks.jsonl'
    if not arq.exists():
        return []  # snapshot indisponivel: nenhum evento emitido
    return [json.loads(l) for l in arq.read_text().splitlines() if l]


def test_watch_emite_evento_feed_resubscribe(tmp_path):
    feed = ForexPublicFeed(SYM)
    _seed(feed)
    feed.reset_para_reconnect()
    _seed(feed, now=NOW + 2, mono=102.0, sub='id-nova')
    linhas = _roda_watch(feed, tmp_path)
    eventos = [l for l in linhas if l['type'] == 'FEED_RESUBSCRIBE']
    assert len(eventos) == 1
    assert eventos[0]['symbol'] == SYM
    assert eventos[0]['conn_seq'] == 1


def test_watch_nao_duplica_resubscribe_da_mesma_geracao(tmp_path):
    feed = ForexPublicFeed(SYM)
    _seed(feed)
    feed.reset_para_reconnect()
    _seed(feed, now=NOW + 2, mono=102.0, sub='id-nova')
    _seed(feed, now=NOW + 4, mono=104.0, sub='id-nova')
    linhas = _roda_watch(feed, tmp_path)
    assert sum(1 for l in linhas if l['type'] == 'FEED_RESUBSCRIBE') == 1
    # sem reconexao: nenhum evento
    feed2 = ForexPublicFeed(SYM)
    _seed(feed2)
    sub2 = tmp_path / 'sub2'
    sub2.mkdir()
    linhas2 = _roda_watch(feed2, sub2)
    assert not [l for l in linhas2 if l['type'] == 'FEED_RESUBSCRIBE']


# ---- (g) corrida ttl do helper vs delete do controlador -------------
# v22m2f4 (decisão registrada + Driver 23:02): a (a) 23:00 morreu porque o
# finally repetiu Remove-Own com a regra ja removida pelo ttl=9 do
# helper e o throw FIREWALL_RPC_FAILED derrubou a arvore antes de
# qualquer FEED_RECONNECT.

CONTROLADOR = (REPO / 'ops' / 'host' / 'controlador-queda-v22m.ps1') \
    .read_text(encoding='utf-8-sig')
HELPER = (REPO / 'ops' / 'host' / 'firewall-helper-ssh.ps1') \
    .read_text(encoding='utf-8-sig')


def _remove_own_body():
    trecho = CONTROLADOR.split('function Remove-Own(){', 1)[1]
    return trecho.split('\n}', 1)[0]


def test_remove_own_checa_ausencia_antes_do_delete():
    corpo = _remove_own_body()
    # checagem Own-Rules vem ANTES do Rpc delete
    assert corpo.index('Own-Rules') < corpo.index(
        "'advfirewall','firewall','delete'")


def test_remove_own_ausencia_conta_como_sucesso():
    corpo = _remove_own_body()
    assert "$antes -eq 0" in corpo
    assert "'already_absent'" in corpo


def test_remove_own_falha_de_rpc_vira_warning_nao_throw():
    corpo = _remove_own_body()
    # delete embrulhado em try/catch que grava warning
    assert 'catch{' in corpo.replace(' ', '') or 'catch{' in corpo
    assert "remove_own_warning='delete_rpc_failed'" in corpo
    # corrida: delete falhou mas a regra saiu -> sucesso marcado
    assert "'race_absent'" in corpo
    # o unico throw de CODIGO restante e a anomalia real (rc=0 + presente)
    throws_codigo = [l for l in corpo.splitlines()
                     if 'throw ' in l and not l.lstrip().startswith('#')]
    assert len(throws_codigo) == 1
    assert "throw 'RULE_REMOVAL_UNVERIFIED'" in throws_codigo[0]


def test_finally_sempre_escreve_o_diag_e_varre():
    bloco = CONTROLADOR.split('}finally{', 1)[1]
    # a varredura de seguranca segue (regra de TESTE sempre removida)
    assert "throw 'OMNI_RULE_STILL_ACTIVE'" in bloco
    assert 'helper_task_absence_verified' in bloco
    assert "Diag.finished" in bloco


def test_helper_rotulo_usa_o_ttl_real():
    assert "'CUT_TIMEOUT_'+$cutTtl+'S cleanup confirmed'" in HELPER
    assert "'CUT_TIMEOUT_'+$CutTimeoutSec+'S cleanup confirmed'" not in HELPER
    # o ttl real e capturado quando o corte e agendado
    assert '$cutTtl=$ttl' in HELPER
    assert '$cutTtl=$CutTimeoutSec' in HELPER


# ---- (h) v22m2f5: (b) aceita conclusao normal do ciclo cortado ------
# Criterio do dev APROVADO peldecisão registrada (descarte documentado
# OU conclusao normal valem): com reconnect
# em processo o ciclo cortado pode concluir NORMAL (v20_smoke_no_order);
# a (b) passa com cycle_done de mesmo entry_s do collect_start + ciclo
# seguinte distinto. Descarte documentado continua aceito (pinado).

def _bloco_recuperacao():
    i = CONTROLADOR.index("$x.type -eq 'FEED_RECONNECT'")
    return CONTROLADOR[i:CONTROLADOR.index('recovered=$true')]


def test_b_aceita_descarte_ou_conclusao_normal():
    bloco = _bloco_recuperacao()
    # descarte documentado: caminho original preservado (literal pinado)
    assert "$_.outcome -ne 'v20_smoke_no_order'" in bloco
    # conclusao normal do ciclo cortado: novo caminho aceito
    assert '$comp=@($done|Where-Object' in bloco
    assert 'cut_cycle_completed=$true' in bloco
    # o gate so passa com um dos dois
    assert 'else{return}' in bloco
    # ciclo seguinte distinto continua exigido
    assert '$_.entry_s -ne $script:Diag.cut_cycle_entry_s' in bloco
    assert 'next_cycle' in bloco


# ---- (i) v22m2f6: integridade do ciclo cortado (decisão registrada) -----
# Condicao de aprovacao do criterio da (b): os dados do ciclo cortado
# sem tick repetido, sem lacuna escondida e com o gap marcado no diag.

def test_reset_preserva_candles_para_checagem_de_continuidade():
    feed = ForexPublicFeed(SYM)
    _seed(feed)
    sentinel = object()
    feed.batch = sentinel
    feed.reset_para_reconnect()
    # batch FICA: o merge do ingest_candles valida candle_regressed/
    # revised/gap contra ele; zerar escondia lacuna na reconexao.
    assert feed.batch is sentinel
    # estado de conexao segue limpo
    assert feed.subscription_id is None
    assert feed.last_candles_rx is None
    assert feed.frames == 0


def test_gap_de_tick_marcado_na_reconexao():
    feed = ForexPublicFeed(SYM)
    _seed(feed)  # tick em NOW
    feed.reset_para_reconnect()
    _seed(feed, now=NOW + 12, mono=112.0, sub='id-nova')
    assert feed.last_gap == dict(conn_seq=1, from_epoch=NOW,
                                 to_epoch=NOW + 12, gap_s=12)
    # so o PRIMEIRO tick da geracao marca
    _seed(feed, now=NOW + 14, mono=114.0, sub='id-nova')
    assert feed.last_gap['gap_s'] == 12
    # sem reconexao: sem gap
    feed2 = ForexPublicFeed(SYM)
    _seed(feed2)
    assert feed2.last_gap is None


def test_tick_duplicado_fail_closed_e_contado():
    feed = ForexPublicFeed(SYM)
    _seed(feed)
    antes = list(feed.ticks)
    with pytest.raises(StreamStopped) as ei:
        _seed(feed, now=NOW, mono=101.0)  # mesmo epoch
    assert ei.value.args[0] == 'duplicate_or_out_of_order'
    assert feed.dups_blocked == 1
    assert list(feed.ticks) == antes  # nada repetido entrou


def test_diag_leva_gap_e_dups():
    feed = ForexPublicFeed(SYM)
    _seed(feed)
    feed.reset_para_reconnect()
    _seed(feed, now=NOW + 9, mono=109.0, sub='id-nova')
    info = runner._sanitize_pump_error(RuntimeError('x'), phase='recv',
                                       symbol='R_100', feeds={SYM: feed})
    assert info['feed_gaps'][SYM]['gap_s'] == 9
    feed2 = ForexPublicFeed(SYM)
    feed2.dups_blocked = 2
    info = runner._sanitize_pump_error(RuntimeError('x'), phase='recv',
                                       symbol='R_100', feeds={SYM: feed2})
    assert info['feed_dups_blocked'][SYM] == 2
    # feed limpo: sem campos inventados
    info = runner._sanitize_pump_error(RuntimeError('x'), phase='recv',
                                       symbol='R_100',
                                       feeds={SYM: ForexPublicFeed(SYM)})
    assert 'feed_gaps' not in info
    assert 'feed_dups_blocked' not in info


# ---- (j) v22m2f7: feed_diag no JSON final de sucesso -----------------
# Driver 23:31 + decisão registrada: o JSON stopped_by_owner nao levava
# feed_diag; na (a) os campos de reconnect so sairam nos eventos.

def test_json_final_de_sucesso_leva_feed_diag(capsys):
    src = (REPO / 'scripts' / 'aceite_1_live_demo.py').read_text()
    i = src.index("return _emit('stopped_by_owner'")
    bloco = src[i:i + 400]
    assert 'feed_diag=pump_state[' in bloco
    # _emit transporta a chave (whitelist ja existente)
    rc = runner._emit('stopped_by_owner', orders_sent=0,
                      feed_diag={'reconnect_attempts': [[2, 'x']],
                                 'feed_gaps': {'R_100': {'gap_s': 12}}})
    saida = json.loads(capsys.readouterr().out)
    assert saida['status'] == 'stopped_by_owner'
    assert saida['feed_diag']['feed_gaps']['R_100']['gap_s'] == 12


# ---- (k) v22m2f7: verificador de memoria do teste 4 (restart) -------
# decisão registrada: fechar e reabrir o app com a memoria salva; o
# verificador e SOMENTE LEITURA e nunca poda nada.

import scripts.check_memoria_restart as chk


def _db_com_linhas(path, n_signals=1, n_orders=0):
    import sqlite3
    schema = (REPO / 'engine' / 'storage' / 'schema.sql').read_text()
    conn = sqlite3.connect(path)
    conn.executescript(schema)
    for i in range(n_signals):
        conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators)"
                     " VALUES('R_100',%d,'live','{}')" % (1700000000 + i))
    conn.commit()
    conn.close()


def test_checker_memoria_ok_e_grava_snapshot(tmp_path):
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=2)
    work = tmp_path / 'work'
    work.mkdir()
    snap = tmp_path / 's1.json'
    rc = chk.main(['--db-path', str(db), '--work-root', str(work),
                   '--save-snapshot', str(snap)])
    assert rc == 0
    estado = json.loads(snap.read_text())
    assert estado['counts']['signals'] == 2
    assert estado['snapshots']['refusals'] == 'absent'  # sem recusas ainda


def test_checker_detecta_regressao_de_linhas(tmp_path):
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=1)
    work = tmp_path / 'work'
    work.mkdir()
    espera = tmp_path / 's0.json'
    espera.write_text(json.dumps(
        {'counts': {'signals': 5}, 'snapshots': {'refusals': 'absent'}}))
    rc = chk.main(['--db-path', str(db), '--work-root', str(work),
                   '--expect-min', str(espera)])
    assert rc == 5  # memory_regressed: 1 < 5


def test_checker_snapshot_invalido_e_corrupcao(tmp_path):
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db)
    work = tmp_path / 'work'
    (work / 'refusals' / 'DEMO').mkdir(parents=True)
    (work / 'refusals' / 'DEMO' / 'refusals.memory.json').write_text(
        '{"lixo": true}')
    rc = chk.main(['--db-path', str(db), '--work-root', str(work)])
    assert rc == 4  # memory_corrupt: snapshot nao valida pelo loader


def test_checker_db_inexistente_e_corrupcao(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    rc = chk.main(['--db-path', str(tmp_path / 'nao.sqlite'),
                   '--work-root', str(work)])
    assert rc == 4


def test_checker_leitura_em_transacao_unica_com_retry():
    # f7c (decisão registrada): baseline com runner vivo = snapshot
    # consistente (UMA transacao BEGIN...END na conexao ro) + busy
    # retry; o run.sqlite e rollback-journal (synchronous=FULL), e
    # isso esta documentado no docstring
    fonte = (REPO / 'scripts' / 'check_memoria_restart.py').read_text()
    assert "conn.execute('BEGIN')" in fonte
    assert "conn.execute('END')" in fonte
    assert 'timeout=10' in fonte
    assert 'range(3)' in fonte
    assert 'synchronous=FULL' in fonte  # doc: NAO e WAL


def test_checker_nunca_escreve_no_db(tmp_path):
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=1)
    work = tmp_path / 'work'
    work.mkdir()
    import sqlite3
    chk.main(['--db-path', str(db), '--work-root', str(work)])
    conn = sqlite3.connect(db)
    assert conn.execute('SELECT COUNT(*) FROM signals').fetchone()[0] == 1
    conn.close()


# ---- (l) v22m2f7: script do teste 4 (restart de memoria) ------------
# decisão registrada: script do Driver que roda ciclo DEMO, mata o processo
# (graceful e kill -9), reabre e confere a memoria preservada e sem
# corrupcao. NUNCA poda memoria; kill -9 so na arvore de teste.

RESTART = (REPO / 'ops' / 'host' /
           'controlador-restart-memoria-v22m.ps1').read_text(
               encoding='utf-8-sig')


def test_teste4_tres_execucoes_mesmo_db_e_work():
    # UM trial fixo: continuidade entre as execucoes
    assert 'trial_restart_' in RESTART
    assert RESTART.count('$DbPath') >= 3  # definicao + runner + checker
    # uma unica definicao de DbPath/WorkRoot (nunca recriado por fase)
    assert RESTART.count("$DbPath=Join-Path") == 1
    assert RESTART.count("$WorkRoot=Join-Path") == 1
    assert RESTART.count('Start-RunnerOnce 1') == 1
    assert RESTART.count('Start-RunnerOnce 2') == 1
    assert RESTART.count('Start-RunnerOnce 3') == 1


def test_teste4_graceful_duas_vezes_e_kill9_uma():
    assert RESTART.count('Stop-Graceful $c') == 2
    assert RESTART.count('Kill-Tree9 $c') == 1
    # kill -9 filtrado pelo path do venv de teste (nunca mata fora)
    assert '$programs -contains $_.ExecutablePath' in RESTART
    assert 'Stop-Process -Id $m -Force' in RESTART


def test_teste4_nunca_apaga_nem_poda_memoria():
    # Remove-Item so no arquivo STOP e nas envs — NUNCA em db/work/trial
    for linha in RESTART.splitlines():
        if 'Remove-Item' in linha:
            assert 'STOP' in linha or 'Env:' in linha, linha
    # verificacao SOMENTE LEITURA pelo checker (mode=ro la dentro)
    assert 'check_memoria_restart.py' in RESTART
    assert '--expect-min' in RESTART
    assert '--save-snapshot' in RESTART


def test_teste4_verifica_tres_vezes_e_reporta():
    assert RESTART.count('Check-Memory 1') == 1
    assert RESTART.count('Check-Memory 2') == 1
    assert RESTART.count('Check-Memory 3') == 1
    assert 'RESTART_MEMORIA_OK' in RESTART
    assert 'MEMORIA_RESTART_FALHOU' in RESTART
    # watchdog ligado (padrao do app real) e DEMO apenas
    assert "'--feed-tick-watchdog-s','10'" in RESTART
    assert '--real' not in RESTART
    # PIN nunca em log: so entra no argv
    for linha in RESTART.splitlines():
        if 'ODT_CFG_PIN' in linha:
            assert '--pin' in linha or 'Remove-Item Env' in linha, linha


def test_teste4_script_e_ascii_com_bom():
    bruto = (REPO / 'ops' / 'host' /
             'controlador-restart-memoria-v22m.ps1').read_bytes()
    assert bruto[:3] == b'\xef\xbb\xbf'
    assert all(b < 128 for b in bruto[3:])  # BOM a parte


# ---- (m) v22m2f8: sonda de VALIDADE do token (teste 5) ---------------
# decisão registrada (verificado na fonte): monitorar o token da Deriv pela
# validade (chamada autenticada a cada X min, so ok/erro), nao so pela
# presenca; o teste 5 quer pegar token expirado/revogado; NUNCA logar o
# valor.

class _SessaoOk:
    def __init__(self):
        self.chamadas = 0

    async def balance(self):
        self.chamadas += 1
        return dict(environment='demo', currency='USD', balance='100.00',
                    can_buy=False, response_schema={})


class _SessaoRevogada:
    async def balance(self):
        from engine.data.deriv_demo_readonly import DemoReadOnlyError
        raise DemoReadOnlyError()


class _SessaoTimeOkBalanceRevogada:
    # Driver f8: 'time' e No auth na doc Deriv — um token REVOGADO
    # segue respondendo time. A sonda TEM que pegar pelo balance.
    async def _time_message(self):
        return ('{"time":1795319000}', 1)

    async def balance(self):
        from engine.data.deriv_demo_readonly import DemoReadOnlyError
        raise DemoReadOnlyError()


def _roda_probe_com_stop(session, tmp_path, interval=0.01, rodadas=3,
                         backoff=(0.01, 0.01)):
    # f9p: variante que devolve o stop_flag ANTES do stop externo -
    # prova de que a sonda NUNCA derruba o app por si so
    # (decisão registrada).
    stop_flag = {'stop': False}
    diag = {}

    def _run():
        asyncio.run(runner._token_probe(
            session, tmp_path, stop_flag, monotonic=time.monotonic,
            utc=lambda: float(NOW), sleep=asyncio.sleep,
            interval_s=interval, diag=diag, backoff_s=backoff))

    th = threading.Thread(target=_run)
    th.start()
    time.sleep(interval * rodadas + 0.3)
    stop_antes = stop_flag['stop']
    stop_flag['stop'] = True
    th.join(timeout=10)
    assert not th.is_alive()
    arq = tmp_path / 'token-probe.jsonl'
    linhas = ([json.loads(l) for l in arq.read_text().splitlines() if l]
              if arq.exists() else [])
    return linhas, diag, stop_antes


def _roda_probe(session, tmp_path, interval=0.01, rodadas=3,
                backoff=(5.0, 15.0)):
    stop_flag = {'stop': False}
    diag = {}

    def _run():
        asyncio.run(runner._token_probe(
            session, tmp_path, stop_flag, monotonic=time.monotonic,
            utc=lambda: float(NOW), sleep=asyncio.sleep,
            interval_s=interval, diag=diag, backoff_s=backoff))

    th = threading.Thread(target=_run)
    th.start()
    time.sleep(interval * rodadas + 0.15)
    stop_flag['stop'] = True
    th.join(timeout=10)
    assert not th.is_alive()
    arq = tmp_path / 'token-probe.jsonl'
    if not arq.exists():
        return [], diag
    return ([json.loads(l) for l in arq.read_text().splitlines() if l],
            diag)


def test_probe_ok_grava_linhas_sem_valor(tmp_path):
    ses = _SessaoOk()
    linhas, diag = _roda_probe(ses, tmp_path)
    assert len(linhas) >= 2
    assert ses.chamadas == len(linhas)
    for l in linhas:
        assert l['type'] == 'TOKEN_PROBE'
        assert l['result'] == 'ok'
        assert set(l) <= {'type', 'run_id', 'pid', 'probe_epoch', 'result'}
    # NUNCA o valor do token em nenhuma linha
    bruto = (tmp_path / 'token-probe.jsonl').read_text()
    assert 'pat_' not in bruto and 'token' not in bruto.lower().replace(
        'token_probe', '').replace('TOKEN_PROBE', '')
    assert 'token_probe' not in diag


def test_probe_erro_para_o_runner_e_registra_classe(tmp_path):
    # EMENDA f9p (decisão registrada): erro transitorio NUNCA derruba o
    # app - a sonda retenta com backoff e registra cada tentativa.
    linhas, diag, stop_antes = _roda_probe_com_stop(
        _SessaoRevogada(), tmp_path, backoff=(0.01, 0.01))
    assert stop_antes is False
    assert len(linhas) >= 3  # sonda + retries com backoff
    for l in linhas:
        assert l['result'] == 'erro'
        assert l['error'] == 'DemoReadOnlyError'
        assert 'token_probe' not in l
    assert diag['token_probe'] == 'transitorio:DemoReadOnlyError'


def test_probe_primeira_imediata_apos_largada(tmp_path):
    # Driver f8: primeira sonda LOGO apos a auth (sem esperar o
    # intervalo); intervalo grande nao adia a primeira verificacao
    ses = _SessaoOk()
    stop_flag = {'stop': False}

    def _run():
        asyncio.run(runner._token_probe(
            ses, tmp_path, stop_flag, monotonic=time.monotonic,
            utc=lambda: float(NOW), sleep=asyncio.sleep,
            interval_s=5.0, diag={}))

    th = threading.Thread(target=_run)
    th.start()
    time.sleep(0.2)
    assert ses.chamadas == 1  # primeira sonda ja foi, sem esperar 5s
    stop_flag['stop'] = True
    th.join(timeout=10)
    assert not th.is_alive()


def test_probe_token_revogado_com_time_ok(tmp_path):
    # Driver f8: 'time' e No auth — revogado responde time. A sonda
    # via balance TEM que registrar erro. EMENDA f9p (decisão registrada):
    # sem codigo EXPLICITO da Deriv e erro transitorio - registra,
    # retenta e NUNCA derruba o app.
    linhas, diag, stop_antes = _roda_probe_com_stop(
        _SessaoTimeOkBalanceRevogada(), tmp_path, backoff=(0.01, 0.01))
    assert stop_antes is False
    assert len(linhas) >= 3
    for l in linhas:
        assert l['result'] == 'erro'
        assert l['error'] == 'DemoReadOnlyError'
    assert diag['token_probe'] == 'transitorio:DemoReadOnlyError'


def test_token_probe_flag_validacao_e_default_off():
    SHA40 = 'a' * 40
    base = dict(aceite1_live_demo=True, aceite1_feed_smoke=False,
                aceite2_tokei_scan=False, aceite2_tokei_live=False,
                synthetic_r100=False, max_minutes=30, code_hash=SHA40,
                service='d', username='u', pin='p',
                llm_service='n', llm_username='lu', smoke_seconds=120,
                feed_reconnect_max_total_s=120.0)
    # ausente = desligada (getattr default None): legado identico
    ns = type('A', (), dict(base))()
    assert runner._valida_config_inicial(ns) == ('ok', [])
    ns = type('A', (), dict(base, token_probe_s=None))()
    assert runner._valida_config_inicial(ns) == ('ok', [])
    for ruim in (0, -1, 'x', True, float('nan'), float('inf')):
        ns = type('A', (), dict(base, token_probe_s=ruim))()
        assert runner._valida_config_inicial(ns) == (
            'config_invalid', ['token_probe_s'])
    ns = type('A', (), dict(base, token_probe_s=600.0))()
    assert runner._valida_config_inicial(ns) == ('ok', [])


def test_token_probe_wiring_e_arquivo():
    fonte = (REPO / 'scripts' / 'aceite_1_live_demo.py').read_text()
    assert "add_argument('--token-probe-s', type=float, default=None)" \
        in fonte
    assert fonte.count('_token_probe(') >= 2  # definicao + wiring
    assert 'token_probe.cancel()' in fonte
    # a chamada e balance (autenticada), NUNCA time (No auth na Deriv)
    # v22x37g (decisão registrada, ajuste autorizado): o recorte da sonda de
    # token termina ANTES do keepalive read-only (que entrou depois e usa
    # time de proposito); o keepalive ganha assercao propria abaixo.
    trecho = fonte[fonte.index('def _grava_token_probe'):
                   fonte.index('async def _readonly_keepalive')]
    assert 'session.balance()' in trecho
    assert '_time_message' not in trecho
    keep = fonte[fonte.index('async def _readonly_keepalive'):
                 fonte.index('def _start_pump')]
    assert 'session._time_message()' in keep   # time: sem auth
    assert 'balance' not in keep and 'authorize' not in keep
    # sonda FINAL no encerramento gracioso: _sonda_uma_vez chamada na
    # task E no finally do fluxo principal
    assert fonte.count('_sonda_uma_vez(') >= 3  # def + task + finally
    # mesma disciplina do feed-ticks: abre/grava/flush/fecha por linha
    assert trecho.count("open(work_root / 'token-probe.jsonl', 'a'") == 1
    assert 'out.flush()' in trecho


# ---- (n) v22m2f7b: reforcos do checker (Driver + decisão registrada) -----
# Baseline NAO vazio (min signals/votes de um ciclo real), hash das
# linhas pre-existentes antes/depois, conta=DEMO, tabela None reprova.

def _snapshots_validos(work):
    d = work / 'refusals' / 'DEMO'
    d.mkdir(parents=True)
    (d / 'refusals.memory.json').write_text(json.dumps(
        {'schema_version': 1, 'kind': 'refusals', 'conta': 'DEMO',
         'reasons': {}, 'stats': None}))
    (d / 'stream_stats.memory.json').write_text(json.dumps(
        {'schema_version': 1, 'kind': 'stream_stats', 'conta': 'DEMO',
         'reasons': None,
         'stats': {'frames': 1, 'rejected': 0, 'reconnects': 0}}))


def test_f7b_baseline_vazio_reprova(tmp_path):
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=0)  # ciclo nenhum: sem signal/vote
    work = tmp_path / 'work'
    work.mkdir()
    _snapshots_validos(work)
    rc = chk.main(['--db-path', str(db), '--work-root', str(work),
                   '--require-memory'])
    assert rc == 5  # memory_regressed: baseline_vazio


def test_f7b_baseline_com_ciclo_passa(tmp_path):
    import sqlite3
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=1)
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO votes(signal_id,agent_name,approve,"
                 "confidence,rationale) VALUES(1,'ag',1,0.9,'x')")
    conn.execute("INSERT INTO journal(ts,kind,payload) "
                 "VALUES(1,'signal','{\"conta\":\"DEMO\"}')")
    conn.commit()
    conn.close()
    work = tmp_path / 'work'
    work.mkdir()
    _snapshots_validos(work)
    snap = tmp_path / 's1.json'
    rc = chk.main(['--db-path', str(db), '--work-root', str(work),
                   '--require-memory', '--save-snapshot', str(snap)])
    assert rc == 0
    estado = json.loads(snap.read_text())
    assert estado['version'] == 2
    assert estado['row_hashes']['signals']
    assert estado['counts']['signals'] == 1
    assert 'keyed' in estado


def test_f7b_tabela_ausente_reprova_com_require(tmp_path):
    import sqlite3
    db = tmp_path / 'a.sqlite'
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE signals(id INTEGER PRIMARY KEY)')
    conn.commit()
    conn.close()
    work = tmp_path / 'work'
    work.mkdir()
    # sem --require-memory: ausencia e tolerada (legado)
    assert chk.main(['--db-path', str(db), '--work-root', str(work)]) == 0
    # com --require-memory: tabela None REPROVA
    assert chk.main(['--db-path', str(db), '--work-root', str(work),
                     '--require-memory']) == 4


def test_f7b_linha_alterada_reprova_mesmo_com_contagem_igual(tmp_path):
    import sqlite3
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=1)
    work = tmp_path / 'work'
    work.mkdir()
    snap = tmp_path / 's1.json'
    assert chk.main(['--db-path', str(db), '--work-root', str(work),
                     '--save-snapshot', str(snap)]) == 0
    # ALTERA a linha pre-existente (contagem identica)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE signals SET regime='hacked' WHERE id=1")
    conn.commit()
    conn.close()
    rc = chk.main(['--db-path', str(db), '--work-root', str(work),
                   '--expect-min', str(snap)])
    assert rc == 5  # memory_regressed: rows_signals perdida/alterada


def test_f7b_linha_nova_preserva_as_antigas(tmp_path):
    import sqlite3
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=1)
    work = tmp_path / 'work'
    work.mkdir()
    snap = tmp_path / 's1.json'
    assert chk.main(['--db-path', str(db), '--work-root', str(work),
                     '--save-snapshot', str(snap)]) == 0
    conn = sqlite3.connect(db)  # append legitimo entre fases
    conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators)"
                 " VALUES('R_100',1700000009,'live','{}')")
    conn.commit()
    conn.close()
    assert chk.main(['--db-path', str(db), '--work-root', str(work),
                     '--expect-min', str(snap)]) == 0


def test_f7b_agent_score_reduzido_reprova(tmp_path):
    import sqlite3
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db)
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO agent_scores VALUES('ag','live',3,1)")
    conn.commit()
    conn.close()
    work = tmp_path / 'work'
    work.mkdir()
    snap = tmp_path / 's1.json'
    assert chk.main(['--db-path', str(db), '--work-root', str(work),
                     '--save-snapshot', str(snap)]) == 0
    conn = sqlite3.connect(db)
    conn.execute("UPDATE agent_scores SET wins=0 WHERE agent_name='ag'")
    conn.commit()
    conn.close()
    assert chk.main(['--db-path', str(db), '--work-root', str(work),
                     '--expect-min', str(snap)]) == 5


def test_f7b_conta_nao_demo_reprova(tmp_path):
    import sqlite3
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=1)
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO votes(signal_id,agent_name,approve,"
                 "confidence,rationale) VALUES(1,'ag',1,0.9,'x')")
    conn.execute("INSERT INTO journal(ts,kind,payload) "
                 "VALUES(1,'order','{\"conta\":\"REAL\"}')")
    conn.commit()
    conn.close()
    work = tmp_path / 'work'
    work.mkdir()
    _snapshots_validos(work)
    assert chk.main(['--db-path', str(db), '--work-root', str(work),
                     '--require-memory']) == 4  # conta_demo_violation


# ---- (o) v22m2f7b: controlador reforcado (Driver, 4 lacunas) ----------

def test_f7b_memoria_habilitada_e_checker_estrito():
    # lacuna 1: runner com memoria LIGADA + checker exigente
    assert "'--e4-memory-enabled'" in RESTART
    assert "'--require-memory'" in RESTART
    # baseline nao vazio exigido desde a exec 1 (sem --require-memory
    # condicional): UNICA chamada de checker por execucao, sempre estrita
    assert RESTART.count("'--require-memory'") == 1


def test_f7b_checker_rc_stderr_e_falha_na_hora():
    # lacuna 4: LASTEXITCODE inspecionado, stderr preservado, falha
    # encerra na hora (throw), nunca segue para B/C
    assert '$rc=$LASTEXITCODE' in RESTART
    assert 'stderr_tail' in RESTART
    assert "throw ('CHECKER_FALHOU:'+$Exec)" in RESTART
    assert "throw ('MEMORIA_RESTART_FALHOU:'+$j.status)" in RESTART
    # Check-Memory nao tem mais caminho que so registra e continua
    trecho = RESTART[RESTART.index('function Check-Memory'):]
    trecho = trecho[:trecho.index('\n}')]
    assert 'MEMORIA_RESTART_FALHOU' in trecho


def test_f7b_ausencia_final_e_creation_date():
    # lacuna 3: kill/stop verificam saida E ausencia da arvore; PID
    # reutilizado (CreationDate diferente) NUNCA e morto
    assert 'function Assert-ProcessGone' in RESTART
    assert RESTART.count('Assert-ProcessGone $Ctx') == 2  # graceful+kill9
    assert 'AUSENCIA_NAO_CONFIRMADA' in RESTART
    assert '.CreationDate -ne $RootCreation' in RESTART
    assert 'pid_reutilizado_ignorado' in RESTART
    # finally SEMPRE tenta encerrar a arvore do ultimo runner
    trecho = RESTART[RESTART.rindex('}finally{'):]
    assert 'Tree-Members $script:UltimoCtx' in trecho
    assert 'Stop-Process -Id $m -Force' in trecho


# ---- (p) v22m2f7c: painel REAL persistido sem ordens (Driver 23:58) --
# O smoke sai antes do caminho de sinal e NUNCA grava signals/votes;
# o teste 4 precisa de um ciclo REAL de DEMO sem ordens que persista
# o painel avaliado. Sem dado ficticio, sem relaxar o checker.

def _collected_fake():
    return {'records': {
        'agente_a': {'action': 'CALL', 'confidence': 0.9,
                     'rationale': 'tendencia de alta'},
        'agente_b': {'action': None, 'status': 'unavailable'},
        'agente_c': {'action': 'PUT', 'confidence': 0.4}},
        'rationales': {'agente_b': 'sem dados suficientes'}}


def test_f7c_persiste_painel_real_sem_ordem(tmp_path):
    import sqlite3
    db = tmp_path / 'a.sqlite'
    # autocommit: _tx exige o mesmo modo da conexao real do runner
    conn = sqlite3.connect(db, isolation_level=None)
    conn.executescript((REPO / 'engine' / 'storage' /
                        'schema.sql').read_text())

    class Sel:
        result = 'CALL'

    sid = runner._persist_panel_cycle(
        conn, symbol='R_100', epoch=1700000000,
        collected=_collected_fake(), selection=Sel())
    rows = conn.execute('SELECT * FROM signals').fetchall()
    assert len(rows) == 1 and rows[0][1] == 'R_100'
    assert rows[0][2] == 1700000000
    votes = conn.execute(
        'SELECT agent_name,approve,confidence,rationale FROM votes'
        ' ORDER BY agent_name').fetchall()
    assert [v[0] for v in votes] == ['agente_a', 'agente_b', 'agente_c']
    # approve so com direcao; rationale real (dict rationales tem
    # prioridade, mesma regra do export v22j)
    assert votes[0][1] == 1 and votes[0][2] == 0.9
    assert votes[0][3] == 'tendencia de alta'
    assert votes[1][1] == 0 and votes[1][3] == 'sem dados suficientes'
    assert votes[2][1] == 1
    dec = conn.execute(
        'SELECT signal_id,direction,approved,stake FROM decisions'
    ).fetchall()
    assert dec == [(sid, 'CALL', 1, 0.0)]  # stake ZERO: nenhuma ordem
    # NENHUMA ordem jamais
    assert conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0] == 0
    conn.close()


def test_f7c_no_quorum_persiste_approved_zero(tmp_path):
    import sqlite3
    db = tmp_path / 'a.sqlite'
    conn = sqlite3.connect(db, isolation_level=None)
    conn.executescript((REPO / 'engine' / 'storage' /
                        'schema.sql').read_text())

    class Sel:
        result = None

    runner._persist_panel_cycle(
        conn, symbol='R_100', epoch=1700000000,
        collected=_collected_fake(), selection=Sel())
    dec = conn.execute('SELECT direction,approved FROM decisions'
                       ).fetchall()
    assert dec == [('NONE', 0)]
    assert conn.execute('SELECT COUNT(*) FROM votes').fetchone()[0] == 3
    conn.close()


def test_f7c_flag_default_off_e_wiring():
    fonte = (REPO / 'scripts' / 'aceite_1_live_demo.py').read_text()
    assert "add_argument('--persist-panel-db'," \
        " action='store_true')" in fonte
    # DOIS pontos de persistencia: no_quorum e quorum (CALL/PUT)
    assert fonte.count('_persist_panel_cycle(') == 3  # def + 2 chamadas
    # NENHUM evento CYCLE novo: os contadores pinados do harness
    # (test_host_harness_contract) seguem 7 cycle_done / 5 waiting
    assert fonte.count("phase='cycle_done'") == 7
    assert fonte.count("phase='waiting_next_edge'") == 5
    # cada bloco da flag termina em continue ANTES de qualquer quote
    import re
    blocos = [m.start() for m in re.finditer(
        r"getattr\(args, 'persist_panel_db', False\)", fonte)
        if m.start() > fonte.index("add_argument('--persist-panel-db'")]
    assert len(blocos) == 2
    i_prop = fonte.index(
        'session.proposal(symbol=symbol, direction=direction)')
    for b in blocos:
        # o bloco persiste (ou salta por idempotencia) e termina em
        # continue ANTES de qualquer quote
        fim = fonte.index('continue', fonte.index('_persist_panel_cycle(', b))
        assert 'session.proposal' not in fonte[b:fim]
        assert i_prop > fim
        # v22n f8 (decisão registrada, pre-autorizado 00:32:14): skip de
        # borda ja decidida ANTES de persistir, com log proprio
        assert '_ja_decidiu_borda(' in fonte[b:fim]
        assert "'skip_already_decided'" in fonte[b:fim]
        # estaciona na MESMA borda pelo mecanismo de skip (sem recoletar)
        assert '_entries_puladas.add(entry_s)' in fonte[b:fim]


def test_f7c_controlador_ciclo_real_sem_smoke():
    # decisão registrada: teste 4 roda ciclo REAL (sem --v20-smoke) com
    # --persist-panel-db; memoria segue ligada; checker estrito
    assert "'--persist-panel-db'" in RESTART
    assert "'--v20-smoke'" not in RESTART
    assert "'--smoke-boundaries'" not in RESTART
    assert "'--e4-memory-enabled'" in RESTART
    assert "'--require-memory'" in RESTART
    # Driver (revisao f7c): baseline com o runner VIVO antes de
    # parar/matar, comparacao logo apos; rc!=0 SEMPRE reprova
    assert 'Wait-PanelCycle' in RESTART
    assert RESTART.count('Wait-PanelCycle') >= 4  # def + 3 execs
    assert 'Save-BaselineViva' in RESTART or '-pre' in RESTART
    trecho = RESTART[RESTART.index('function Check-Memory'):]
    trecho = trecho[:trecho.index('\n}')]
    # rc!=0 reprova SEMPRE, antes de interpretar o status do JSON
    assert '$r.rc -ne 0' in trecho
    assert trecho.index('$r.rc -ne 0') < \
        trecho.index("$j.status -ne 'memory_ok'")
    # CIM CreationDate sem cast para string (Driver: CIM e DateTime)
    assert '[string]$RootCreation' not in RESTART
    # finally registra excecao em vez de engolir
    trecho_f = RESTART[RESTART.rindex('}finally{'):]
    assert 'finally_erro' in trecho_f


# ---- (q) v22m2f7c: baseline viva, snapshots e fluxo do controlador ---

def _refusals_valido(work):
    d = work / 'refusals' / 'DEMO'
    d.mkdir(parents=True)
    (d / 'refusals.memory.json').write_text(json.dumps(
        {'schema_version': 1, 'kind': 'refusals', 'conta': 'DEMO',
         'reasons': {'no_quorum': 1}, 'stats': None}))


def test_f7c_refusals_obrigatorio_stream_stats_opcional(tmp_path):
    import sqlite3
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=1)
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO votes(signal_id,agent_name,approve,"
                 "confidence,rationale) VALUES(1,'ag',1,0.9,'x')")
    conn.commit()
    conn.close()
    work = tmp_path / 'work'
    work.mkdir()
    # SEM nenhum snapshot: reprova (memoria nao persistida de verdade)
    assert chk.main(['--db-path', str(db), '--work-root', str(work),
                     '--require-memory']) == 5
    # SO o de recusas valido (sem stream_stats, que este runner nao
    # grava): PASSA — exigir stream_stats seria falso vermelho
    _refusals_valido(work)
    assert chk.main(['--db-path', str(db), '--work-root', str(work),
                     '--require-memory']) == 0
    # stream_stats CORROMPIDO continua reprovando mesmo opcional
    (work / 'refusals' / 'DEMO' / 'stream_stats.memory.json'
     ).write_text('{"lixo": true}')
    assert chk.main(['--db-path', str(db), '--work-root', str(work),
                     '--require-memory']) == 4


def test_f7c_quorum_grava_recusa_real_de_dispatch():
    # a recusa panel_db_no_order e REAL (o gate do operador barrou o
    # caminho de ordem) e garante o snapshot de recusas no disco ainda
    # com o runner vivo
    fonte = (REPO / 'scripts' / 'aceite_1_live_demo.py').read_text()
    import re
    blocos = [m.start() for m in re.finditer(
        r"getattr\(args, 'persist_panel_db', False\)", fonte)]
    achou = False
    for b in blocos:
        i_per = fonte.index('_persist_panel_cycle(', b)
        fim = fonte.index('continue', i_per)
        if 'session.proposal' in fonte[fim:]:
            if "refusals.record(reason='panel_db_no_order')" in \
                    fonte[i_per:fim]:
                achou = True
    assert achou


def test_f8_idempotencia_borda_ja_decidida(tmp_path):
    # decisão registrada: kill -9 -> reabre na MESMA janela -> 0 decisoes
    # novas para a borda (skip_already_decided logado)
    import sqlite3
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=0)
    conn = sqlite3.connect(db, isolation_level=None)
    sel = type('S', (), {'result': 'CALL'})()
    col = {'records': {'ag': {'action': 'CALL', 'confidence': 0.9}},
           'rationales': {'ag': 'x'}}
    # 1a passada (antes do kill): decide e persiste
    assert not runner._ja_decidiu_borda(
        conn, symbol='R_100', epoch_ini=1700000000, epoch_fim=1700000000)
    runner._persist_panel_cycle(
        conn, symbol='R_100', epoch=1700000000, collected=col,
        selection=sel)
    # reabertura na MESMA borda: ja decidiu -> 0 linhas novas
    assert runner._ja_decidiu_borda(
        conn, symbol='R_100', epoch_ini=1700000000, epoch_fim=1700000000)
    n_signals = conn.execute('SELECT COUNT(*) FROM signals').fetchone()[0]
    n_decisions = conn.execute(
        'SELECT COUNT(*) FROM decisions').fetchone()[0]
    assert (n_signals, n_decisions) == (1, 1)
    # borda seguinte (entry_s + 900) NAO e coberta pelo skip
    assert not runner._ja_decidiu_borda(
        conn, symbol='R_100', epoch_ini=1700000900, epoch_fim=1700000900)
    # outro ativo na mesma borda decide normalmente
    assert not runner._ja_decidiu_borda(
        conn, symbol='frxEURUSD', epoch_ini=1700000000,
        epoch_fim=1700000000)
    # janela do caminho real (entry_s-3..entry_s+1) cobre o epoch
    # persistido na reserva (now//1000 dentro dos 1.5s finais)
    assert runner._ja_decidiu_borda(
        conn, symbol='R_100', epoch_ini=1700000000 - 3,
        epoch_fim=1700000000 + 1)
    conn.close()


def test_f8_idempotencia_caminho_real_antes_do_quote():
    # o caminho de ordem real tambem salta borda ja decidida ANTES do
    # quote (skip_already_decided), preservando os gates existentes
    fonte = (REPO / 'scripts' / 'aceite_1_live_demo.py').read_text()
    i_prop = fonte.index(
        'session.proposal(symbol=symbol, direction=direction)')
    trecho = fonte[fonte.index('_e4_reopen_blocks_buy(args)'):i_prop]
    assert '_ja_decidiu_borda(' in trecho
    assert "gate_reason='skip_already_decided'" in trecho
    assert 'entry_s - 3' in trecho and 'entry_s + 1' in trecho
    assert '_entries_puladas.add(entry_s)' in trecho
    # NENHUM evento CYCLE novo: contadores pinados do harness intactos
    assert fonte.count("phase='cycle_done'") == 7
    assert fonte.count("phase='waiting_next_edge'") == 5


def test_f7c_baseline_viva_antes_de_parar_ou_matar():
    # Driver (revisao f7c): baseline/checksum com o runner VIVO apos o
    # ciclo, comparacao IMEDIATAMENTE apos o stop/kill
    i1 = RESTART.index('Wait-PanelCycle 1')
    i2 = RESTART.index('Stop-Graceful $c', i1)
    assert i1 < i2
    i3 = RESTART.index('Wait-PanelCycle 2')
    i4 = RESTART.index('Kill-Tree9 $c')
    assert i3 < i4
    i5 = RESTART.index('Wait-PanelCycle 3')
    i6 = RESTART.index('Stop-Graceful $c', i5)
    assert i5 < i6
    # min crescente por execucao (ciclo NOVO persistido: signals sobem)
    assert RESTART.count('Get-SignalsCount') == 3  # def + execs 2 e 3
    assert '+1' in RESTART
    # estados transitorios explicitos na espera (db ausente, tabelas,
    # baseline, snapshots) e falha real encerra na hora
    for t in ('open_failed', 'tabelas_ausentes', 'baseline_vazio',
              'snapshots_ausentes'):
        assert t in RESTART
    assert "throw ('PANEL_WAIT_FALHOU:'+$j.status)" in RESTART
    # pre e pos de cada execucao
    for e in (1, 2, 3):
        assert ('memoria-r%d-pre.json' % e) in RESTART
        assert ('memoria-r%d-pos.json' % e) in RESTART


# ---- (r) v22n: conta=DEMO/REAL (decisão registrada, regra do dono) ------
# Migracao aditiva: coluna conta NOT NULL em signals/votes/decisions,
# backfill 'DEMO'; gravacao nova SEMPRE explicita; CHECK rejeita valor
# fora de DEMO/REAL. Nota: SQLite exige DEFAULT no ADD COLUMN NOT NULL
# — o default cobre backfill e escritores legados; a disciplina de
# gravacao explicita e verificada por teste estatico + consulta.


def _db_legado_sem_conta(path):
    import sqlite3
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE signals(id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " symbol TEXT NOT NULL, epoch INTEGER NOT NULL,"
        " regime TEXT NOT NULL, indicators TEXT NOT NULL);"
        "CREATE TABLE votes(id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " signal_id INTEGER NOT NULL, agent_name TEXT NOT NULL,"
        " approve INTEGER NOT NULL, confidence REAL NOT NULL,"
        " rationale TEXT NOT NULL);"
        "CREATE TABLE decisions(id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " signal_id INTEGER NOT NULL, direction TEXT NOT NULL,"
        " payout REAL NOT NULL, duration_s INTEGER NOT NULL,"
        " approved INTEGER NOT NULL, stake REAL NOT NULL,"
        " reasons TEXT NOT NULL);")
    conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators)"
                 " VALUES('R_100',1700000000,'live','{}')")
    conn.execute("INSERT INTO votes VALUES(1,1,'ag',1,0.9,'x')")
    conn.execute("INSERT INTO decisions VALUES(1,1,'CALL',0.9,900,1,0,'[]')")
    conn.commit()
    conn.close()


def test_conta_migracao_backfill_e_idempotente(tmp_path):
    import sqlite3
    from engine.storage.db import migra_conta_v22n
    db = tmp_path / 'legado.sqlite'
    _db_legado_sem_conta(db)
    conn = sqlite3.connect(db, isolation_level=None)
    migra_conta_v22n(conn)
    migra_conta_v22n(conn)  # idempotente: segunda vez nao faz nada
    for tabela in ('signals', 'votes', 'decisions'):
        colunas = [r[1] for r in conn.execute(
            'PRAGMA table_info(' + tabela + ')')]
        assert 'conta' in colunas
        rows = conn.execute('SELECT DISTINCT conta FROM ' + tabela
                            ).fetchall()
        assert rows == [('DEMO',)]  # backfill DEMO nas linhas antigas
    # NOT NULL: linha nova sem conta NUNCA fica sem tag (default DEMO);
    # conta=NULL e recusada pelo NOT NULL...
    import pytest as _pq
    with _pq.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO signals(symbol,epoch,regime,indicators,conta)"
            " VALUES('R_100',1,'live','{}',NULL)")
    # f9 (decisão registrada, autorizado e verificado na fonte): CHECK
    # (conta IN ('DEMO','REAL')) — valor fora de DEMO/REAL e RECUSADO
    # pelo proprio banco, nao so pego pela consulta de auditoria
    with _pq.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO signals(symbol,epoch,regime,indicators,conta)"
            " VALUES('R_100',1,'live','{}','XXX')")
    sujas = conn.execute(
        "SELECT COUNT(*) FROM signals WHERE conta IS NULL"
        " OR conta NOT IN ('DEMO','REAL')").fetchone()[0]
    assert sujas == 0  # o CHECK impede qualquer linha fora de DEMO/REAL
    # gravacao explicita REAL passa (a tag existe para os dois ambientes)
    conn.execute(
        "INSERT INTO signals(symbol,epoch,regime,indicators,conta)"
        " VALUES('R_100',2,'live','{}','REAL')")
    conn.close()


def test_conta_helper_persiste_explicito_e_consulta(tmp_path):
    # o helper do painel grava conta='DEMO' em TODA linha nova; a
    # consulta de auditoria falharia se alguma linha viesse sem conta
    import sqlite3
    db = tmp_path / 'a.sqlite'
    _db_com_linhas(db, n_signals=0)
    conn = sqlite3.connect(db, isolation_level=None)
    runner._persist_panel_cycle(
        conn, symbol='R_100', epoch=1700000000,
        collected={'records': {'ag': {'action': 'CALL',
                                      'confidence': 0.9}},
                   'rationales': {'ag': 'x'}},
        selection=type('S', (), {'result': 'CALL'})())
    for tabela in ('signals', 'votes', 'decisions'):
        sem_tag = conn.execute(
            'SELECT COUNT(*) FROM ' + tabela +
            " WHERE conta IS NULL OR conta NOT IN ('DEMO','REAL')"
        ).fetchone()[0]
        assert sem_tag == 0
        rows = conn.execute('SELECT DISTINCT conta FROM ' + tabela
                            ).fetchall()
        assert rows == [('DEMO',)]
    conn.close()


def test_conta_inserts_do_runner_nomeiam_a_coluna():
    # gravacao SEMPRE explicita: todo INSERT do runner nas tabelas do
    # painel nomeia conta (se algum INSERT novo vier sem conta, este
    # teste falha)
    import re
    fonte = (REPO / 'scripts' / 'aceite_1_live_demo.py').read_text()
    for tabela in ('signals', 'votes', 'decisions'):
        for m in re.finditer(
                r'INSERT INTO ' + tabela + r'\(([^)]*)\)', fonte):
            assert 'conta' in m.group(1), (tabela, m.group(1))
    # e o schema novo tem a coluna nas 3 tabelas
    schema = (REPO / 'engine' / 'storage' / 'schema.sql').read_text()
    assert schema.count("conta") >= 3
    assert schema.count("TEXT NOT NULL DEFAULT 'DEMO'") == 3


# ---- (s) v22n f8: validador de recursos do ensaio 5 (registro:03)

import importlib.util as _ilu


def _mod_recursos():
    spec = _ilu.spec_from_file_location(
        'check_recursos_ensaio5',
        REPO / 'scripts' / 'check_recursos_ensaio5.py')
    m = _ilu.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _csv_amostras(path, n=6, inicio=1700000000, passo=5,
                  cpu_total0=100.0, cpu_por_amostra=0.05,
                  rss=200 * 1024 * 1024, pid=4321):
    # f9c: 6a coluna monotonic_s (Stopwatch do amostrador)
    linhas = ['ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct,monotonic_s']
    cpus = __import__('os').cpu_count() or 1
    for i in range(n):
        cpu_total = cpu_total0 + cpu_por_amostra * i
        if i == 0:
            pct = ''  # primeira amostra: sem baseline, NUNCA 0 falso
        else:
            pct = '%.4f' % (100.0 * cpu_por_amostra / (passo * cpus))
        linhas.append('%d,%d,%.4f,%d,%s,%.1f' % (
            inicio + passo * i, pid, cpu_total, rss, pct,
            passo * i * 1.0))
    path.write_text('\n'.join(linhas) + '\n', encoding='utf-8')


def _diag_e_proc(tmp_path, pids_papeis=((4321, 'engine'),
                                        (8888, 'painel'))):
    # f9c: --diag (cpus_logicas da maquina do ensaio) + processos.csv
    # (identidade pid+creation+path+papel) OBRIGATORIOS
    cpus = __import__('os').cpu_count() or 1
    diag = tmp_path / 'ensaio5-diagnostic.json'
    diag.write_text(json.dumps({'cpus_logicas': cpus}), encoding='utf-8')
    proc = tmp_path / 'processos.csv'
    linhas = ['pid,creation_date,path,papel']
    for pid, papel in pids_papeis:
        linhas.append('%d,"2026-11-22T00:00:00",C:/venv/pythonw.exe,%s'
                      % (pid, papel))
    proc.write_text('\n'.join(linhas) + '\n', encoding='utf-8')
    return diag, proc


def _args_f9c(csvp, work, db, diag, proc, *extra):
    return ['--csv', str(csvp), '--db-path', str(db),
            '--work-root', str(work), '--diag', str(diag),
            '--processos-csv', str(proc)] + list(extra)


def _csv_serie_longa(path, n, passo=5, rss_engine=None, rss_painel=None,
                     cpu_por_amostra=0.05, inicio=1700000000):
    # f9c: serie longa engine+painel por tick; monotonic = decorrido
    cpus = __import__('os').cpu_count() or 1
    if rss_engine is None:
        rss_engine = lambda i: 200 * 1024 * 1024
    if rss_painel is None:
        rss_painel = lambda i: 100 * 1024 * 1024
    linhas = ['ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct,monotonic_s']
    for pid, fn, base in ((4321, rss_engine, 100.0),
                          (8888, rss_painel, 50.0)):
        for i in range(n):
            cpu_total = base + cpu_por_amostra * i
            pct = ('' if i == 0 else
                   '%.4f' % (100.0 * cpu_por_amostra / (passo * cpus)))
            linhas.append('%d,%d,%.4f,%d,%s,%.1f' % (
                inicio + passo * i, pid, cpu_total, fn(i), pct,
                passo * i * 1.0))
    path.write_text('\n'.join(linhas) + '\n', encoding='utf-8')


def _sondas_longas(work, n=25, inicio=1700000000, passo=300):
    work.mkdir(exist_ok=True)
    with open(work / 'token-probe.jsonl', 'w', encoding='utf-8') as f:
        for i in range(n):
            f.write(json.dumps({'type': 'TOKEN_PROBE', 'run_id': 't',
                                'pid': 1, 'probe_epoch': inicio + passo * i,
                                'result': 'ok'}, sort_keys=True) + '\n')


def _work_com_sondas(work, resultados=('ok', 'ok'), codigo=None):
    # f9 (cadencia): 1a sonda no inicio e ULTIMA no fim da janela (25s)
    # f9q: codigo opcional (linhas 'erro'/'fatal' com codigo Deriv)
    work.mkdir(exist_ok=True)
    with open(work / 'token-probe.jsonl', 'w', encoding='utf-8') as f:
        for i, r in enumerate(resultados):
            ep = 1700000000 if i == 0 else 1700000025
            linha = {'type': 'TOKEN_PROBE', 'run_id': 't', 'pid': 1,
                     'probe_epoch': ep, 'result': r}
            if r != 'ok':
                linha['error'] = 'DemoReadOnlyError'
            if codigo is not None:
                linha['codigo'] = codigo
            f.write(json.dumps(linha, sort_keys=True) + '\n')


def _db_ensaio_limpo(path):
    _db_com_linhas(path, n_signals=1)
    import sqlite3
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE IF NOT EXISTS order_intents'
                 ' (id INTEGER PRIMARY KEY)')
    conn.execute('CREATE TABLE IF NOT EXISTS forex_demo_terminal_outbox'
                 ' (intent_key TEXT PRIMARY KEY)')
    conn.commit()
    conn.close()


def _base(tmp_path, n_amostras=6, passo=5):
    import shutil
    shutil.copy(REPO / 'scripts' / 'check_recursos_ensaio5.py',
                tmp_path / 'chk_rec.py')
    m = _mod_recursos()
    csvp = tmp_path / 'amostras.csv'
    _csv_amostras(csvp, n=n_amostras, passo=passo)
    # f9c: painel medido junto, na mesma cadencia (cobertura por papel)
    cpus = __import__('os').cpu_count() or 1
    with open(csvp, 'a', encoding='utf-8') as f:
        for i in range(n_amostras):
            cpu_total = 50.0 + 0.05 * i
            pct = ('' if i == 0 else
                   '%.4f' % (100.0 * 0.05 / (passo * cpus)))
            f.write('%d,%d,%.4f,%d,%s,%.1f\n' % (
                1700000000 + passo * i, 8888, cpu_total,
                100 * 1024 * 1024, pct, passo * i * 1.0))
    work = tmp_path / 'work'
    _work_com_sondas(work)
    db = tmp_path / 'a.sqlite'
    _db_ensaio_limpo(db)
    diag, proc = _diag_e_proc(tmp_path)
    return m, csvp, work, db, diag, proc


def test_recursos_ensaio_valido_reporta_tres_agregados(tmp_path):
    m, csvp, work, db, diag, proc = _base(tmp_path)
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25',
                 '--painel', 'presente'))
    assert rc == 0


# ---- f9 (Driver 00:42 + decisão registrada): painel, cadencia, 500MB decimal
def test_recursos_sem_painel_e_parcial_nunca_ok(tmp_path):
    m, csvp, work, db, diag, proc = _base(tmp_path)
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25'))
    assert rc == 3  # PARCIAL: engine ok, painel ausente (nunca PASSOU)


def test_recursos_total_soma_arvore_e_reporta_por_processo(tmp_path, capsys):
    m, csvp, work, db, diag, proc = _base(tmp_path)
    # terceiro pid (segundo no do painel) com identidade registrada;
    # f9c: total sob a meta decidida (500 MB decimal) para fechar ok
    cpus = __import__('os').cpu_count() or 1
    with open(csvp, 'a', encoding='utf-8') as f:
        for i in range(6):
            ts = 1700000000 + 5 * i
            cpu_total = 50.0 + 0.05 * i
            pct = '' if i == 0 else '%.4f' % (100.0 * 0.05 / (5 * cpus))
            f.write('%d,%d,%.4f,%d,%s,%.1f\n' % (ts, 9999, cpu_total,
                                                  150 * 1024 * 1024, pct,
                                                  5.0 * i))
    with open(proc, 'a', encoding='utf-8') as f:
        f.write('9999,"2026-11-22T00:00:00",C:/venv/painel.exe,painel\n')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25',
                 '--painel', 'presente'))
    assert rc == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out['status'] == 'recursos_ok'
    assert set(out['desempenho']['por_processo']) == {'4321', '8888',
                                                     '9999'}
    # total = soma da arvore: 200MiB + 100MiB + 150MiB por amostra
    assert abs(out['desempenho']['ram_total']['pico']
               - 450 * 1024 * 1024) < 1
    assert 'pico_mib' in out['desempenho']['ram_total']


def test_recursos_meta_500mb_decimal_reporta_mib(tmp_path, capsys):
    m, csvp, work, db, diag, proc = _base(tmp_path)
    # 505.000.000 B: ACIMA da meta decimal, ABAIXO de 500 MiB; f9c:
    # a meta e DECIDIDA - estouro reprova (rc 5) e os agregados sao
    # reportados em desempenho, MiB junto (decisão registrada)
    _csv_amostras(csvp, rss=505_000_000)
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25'))
    assert rc == 5
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out['motivo'] == 'meta_estourada'
    assert out['falhas'] == ['meta_ram_p95']
    assert out['limiares']['ram_bytes'] == 500_000_000
    assert out['desempenho']['ram_total']['acima_limiar_s'] > 0
    assert out['desempenho']['ram_total']['pico'] == 505_000_000
    assert out['desempenho']['ram_total']['pico_mib'] < 500


def test_recursos_sonda_fora_da_cadencia_reprova(tmp_path):
    m, csvp, work, db, diag, proc = _base(tmp_path)
    _work_com_sondas  # noqa
    with open(work / 'token-probe.jsonl', 'w', encoding='utf-8') as f:
        for i, ep in enumerate((1700000000, 1700000000 - 5000)):
            f.write(json.dumps({'type': 'TOKEN_PROBE', 'run_id': 't',
                                'pid': 1, 'probe_epoch': ep,
                                'result': 'ok'}, sort_keys=True) + '\n')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25',
                 '--painel', 'presente'))
    assert rc == 5  # sonda final muito antes do fim
    # primeira sonda muito depois do inicio
    with open(work / 'token-probe.jsonl', 'w', encoding='utf-8') as f:
        for ep in (1700000000 + 5000, 1700000025):
            f.write(json.dumps({'type': 'TOKEN_PROBE', 'run_id': 't',
                                'pid': 1, 'probe_epoch': ep,
                                'result': 'ok'}, sort_keys=True) + '\n')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25',
                 '--painel', 'presente'))
    assert rc == 5


def test_recursos_runner_termina_antes_de_2h_reprova(tmp_path):
    m, csvp, work, db, diag, proc = _base(tmp_path)  # cobertura 25s << 7200s
    rc = m.main(_args_f9c(csvp, work, db, diag, proc))
    assert rc == 5


def test_recursos_cpu_sem_baseline_nunca_zero(tmp_path):
    # a primeira amostra NAO tem baseline: cpu_pct TEM que vir vazio;
    # um amostrador que escreve 0.0 ali e recusado (CPU 0 falso)
    m, csvp, work, db, diag, proc = _base(tmp_path)
    linhas = csvp.read_text().splitlines()
    partes = linhas[1].split(',')
    partes[4] = '0.0000'  # zero falso na amostra sem baseline
    linhas[1] = ','.join(partes)
    csvp.write_text('\n'.join(linhas) + '\n', encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25'))
    assert rc == 4


def test_recursos_csv_ptbr_recusado(tmp_path):
    # locale pt-BR (virgula decimal) NUNCA entra: cultura invariant
    m, csvp, work, db, diag, proc = _base(tmp_path)
    linhas = csvp.read_text().splitlines()
    partes = linhas[2].split(',')
    partes[2] = '100,0500'
    linhas[2] = ';'.join(partes)  # separador pt-BR tambem recusado
    csvp.write_text('\n'.join(linhas) + '\n', encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25'))
    assert rc == 4


def test_recursos_csv_malformado_recusado(tmp_path):
    m, csvp, work, db, diag, proc = _base(tmp_path)
    csvp.write_text('ts_epoch,pid\n1,2\n', encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25'))
    assert rc == 4


def test_recursos_token_revogado_com_time_ok_reprova(tmp_path):
    # a sonda via balance registrou erro (time seguiria ok: No auth) —
    # UMA sonda com erro invalida o ensaio inteiro
    m, csvp, work, db, diag, proc = _base(tmp_path)
    _work_com_sondas(work, resultados=('ok', 'erro'))
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25'))
    assert rc == 5


def test_recursos_nenhuma_ordem_em_2h(tmp_path):
    m, csvp, work, db, diag, proc = _base(tmp_path)
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO orders(decision_id,buy_price,epoch_open,"
                 "duration_s) VALUES(1,1.0,1700000000,900)")
    conn.commit()
    conn.close()
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25'))
    assert rc == 5


def test_recursos_guard_de_producao(tmp_path):
    # qualquer registro conta=REAL no banco do ensaio recusa tudo
    m, csvp, work, db, diag, proc = _base(tmp_path)
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute("UPDATE signals SET conta='REAL'")
    conn.commit()
    conn.close()
    rc = m.main(_args_f9c(csvp, work, db, diag, proc, '--min-cobertura-s', '25'))
    assert rc == 5


def test_ensaio_recursos_flag_validacao_e_default_off():
    # v22n f8 (registro:03): perfil do ensaio 2h e opt-in e EXIGE
    # persist-panel-db + memoria + reconnect + sonda de token
    SHA40 = 'a' * 40
    base = dict(aceite1_live_demo=True, aceite1_feed_smoke=False,
                aceite2_tokei_scan=False, aceite2_tokei_live=False,
                synthetic_r100=True, max_minutes=60, code_hash=SHA40,
                service='d', username='u', pin='p',
                llm_service='n', llm_username='lu', smoke_seconds=120,
                feed_reconnect_max_total_s=120.0)
    # ausente = OFF: legado identico (61 minutos segue invalido)
    ns = type('A', (), dict(base, max_minutes=61))()
    assert runner._valida_config_inicial(ns)[0] == 'config_invalid'
    # perfil incompleto: cada peca faltando reprova
    perfil = dict(base, ensaio_recursos=True, persist_panel_db=True,
                  e4_memory_enabled=True, feed_reconnect='on',
                  token_probe_s=300.0, max_minutes_ensaio=120)
    for falta in ('persist_panel_db', 'e4_memory_enabled',
                  'token_probe_s'):
        p = dict(perfil)
        p[falta] = False if falta != 'token_probe_s' else None
        ns = type('A', (), p)()
        assert runner._valida_config_inicial(ns) == (
            'config_invalid', ['ensaio_recursos'])
    p = dict(perfil, feed_reconnect='off')
    ns = type('A', (), p)()
    assert runner._valida_config_inicial(ns) == (
        'config_invalid', ['ensaio_recursos'])
    # perfil completo: 120 ok; fora de 61..180 reprova
    ns = type('A', (), dict(perfil))()
    assert runner._valida_config_inicial(ns) == ('ok', [])
    for ruim in (60, 181, 'x', None, True):
        ns = type('A', (), dict(perfil, max_minutes_ensaio=ruim))()
        assert runner._valida_config_inicial(ns) == (
            'config_invalid', ['max_minutes_ensaio'])


# ---- (t) v22n f8: controlador do ensaio 5 (registro:03) ---------

ENSAIO5 = (REPO / 'ops' / 'host'
           / 'controlador-ensaio5-recursos-v22m.ps1').read_text(
    encoding='utf-8-sig')


def test_ensaio5_script_e_ascii_com_bom():
    bruto = (REPO / 'ops' / 'host'
             / 'controlador-ensaio5-recursos-v22m.ps1').read_bytes()
    assert bruto[:3] == b'\xef\xbb\xbf'
    assert all(b < 128 for b in bruto[3:])


def test_ensaio5_perfil_demo_sem_ordens_e_flags():
    for flag in ("'--ensaio-recursos'", "'--persist-panel-db'",
                 "'--e4-memory-enabled'", "'--feed-reconnect','on'",
                 "'--token-probe-s'", "'--max-minutes-ensaio'"):
        assert flag in ENSAIO5
    assert "'--v20-smoke'" not in ENSAIO5
    assert '--real' not in ENSAIO5
    # sonda a cada 300s configuravel (parametro, nao literal fixo)
    assert '[int]$TokenProbeS=300' in ENSAIO5


def test_ensaio5_amostrador_cpu_sem_zero_falso_e_invariant():
    # primeira amostra sem baseline: cpu_pct VAZIO (nunca 0 falso)
    assert 'cpuPct=$null' in ENSAIO5
    # f8b (Driver 00:42): delta de wall por STOPWATCH, nunca UTC inteiro
    assert '$deltaWall=$monoAgora-$ant.mono' in ENSAIO5
    assert '100.0*$deltaCpu/($deltaWall*[Environment]::ProcessorCount)' \
        in ENSAIO5
    # cultura INVARIANT nas duas colunas decimais
    assert ENSAIO5.count('InvariantCulture') >= 2
    assert 'ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct' in ENSAIO5


def test_ensaio5_f8b_arvore_painel_e_travas_do_driver():
    # variavel automatica $Pid NUNCA como parametro/variavel (bind 5.1)
    assert '[int]$Pid' not in ENSAIO5
    assert 'Write-Amostra([int]$TargetPid' in ENSAIO5
    # parametro opcional NUNCA tipado [double] na ASSINATURA (null
    # virava 0 no bind); o cast no corpo so roda apos o null-check
    assinatura = [ln for ln in ENSAIO5.splitlines()
                  if 'function Write-Amostra' in ln][0]
    assert '[double]$CpuPctOuNull' not in assinatura
    assert '$CpuPctOuNull,$MonoSeg)' in assinatura
    assert '[double]$MonoSeg' not in assinatura
    assert 'CpuPctOuNull SEM cast [double]' in ENSAIO5
    # amostrador soma a ARVORE INTEIRA (runner+filhos+painel) por CIM
    assert 'Amostra-Tick $arvore' in ENSAIO5
    assert "Amostra-Tick $arvorePainel" in ENSAIO5
    assert "[string]$Papel" in ENSAIO5
    # identidade por processo persistida p/ auditoria + cpus_logicas
    assert 'processos.csv' in ENSAIO5
    assert 'pid,creation_date,path,papel' in ENSAIO5
    assert 'cpus_logicas' in ENSAIO5
    # painel: identidade registrada; sem painel = PARCIAL (rc 3)
    assert '[int]$PainelPid=0' in ENSAIO5
    assert "ENSAIO5_PARCIAL_SEM_PAINEL" in ENSAIO5
    # harmonizacao: fim normal = MaxMinutesEnsaio*60; saida antes FATAL
    assert '$DuracaoSegundos=$MaxMinutesEnsaio*60+300' in ENSAIO5
    assert 'RUNNER_TERMINOU_ANTES_DO_FIM' in ENSAIO5
    assert "throw ('ENSAIO5_INVALIDO:'+$script:Diag.failed)" in ENSAIO5


def test_ensaio5_pid_reutilizado_nao_e_medido_nem_morto():
    # CreationDate do CIM (DateTime) conferida a CADA amostra, sem cast
    assert '[string]$RootCreation' not in ENSAIO5
    assert '.CreationDate -ne $creation' in ENSAIO5
    assert 'pid_reutilizado_ignorado' in ENSAIO5
    # orfao: runner que sai antes interrompe a amostragem e reprova
    assert 'runner_saiu_antes' in ENSAIO5
    assert 'RUNNER_TERMINOU_ANTES_DO_FIM' in ENSAIO5


def test_ensaio5_sem_sobreviventes_e_ausencia_final():
    assert 'SOBREVIVENTE_PRE_EXISTENTE' in ENSAIO5
    assert ENSAIO5.count('Assert-ProcessGone') >= 2
    fin = ENSAIO5[ENSAIO5.index('}finally{'):]
    assert 'Tree-Members $script:UltimoCtx' in fin
    assert 'finally_erro' in fin
    # STOP gracioso no fim do ensaio, NUNCA kill no fluxo normal
    assert "New-Item -ItemType File -Path (Join-Path $WorkRoot 'STOP')" \
        in ENSAIO5
    assert 'GRACEFUL_NAO_HONRADO' in ENSAIO5


def test_ensaio5_validador_offline_e_rc_sempre_reprova():
    assert 'check_recursos_ensaio5.py' in ENSAIO5
    i_v = ENSAIO5.index('check_recursos_ensaio5.py')
    trecho = ENSAIO5[i_v:]
    assert '$rc=$LASTEXITCODE' in trecho
    assert "if($rc -ne 0)" in trecho
    assert 'ENSAIO5_REPROVADO' in trecho
    assert 'ENSAIO5_RECURSOS_OK' in ENSAIO5
    # Remove-Item so toca STOP e envs (nunca app/db/memoria)
    for linha in ENSAIO5.splitlines():
        if 'Remove-Item' in linha and 'Env:' not in linha:
            assert 'STOP' in linha


# ---- f9c (Driver 01:24, decisão registrada/02:02:56) ----------
# CSV com monotonic_s (o validador USA, nunca UTC); cpus_logicas do
# diag; processos.csv obrigatorio; cobertura por PAPEL; gap de sondas
# <= 2x cadencia; metas DECIDIDAS (CPU media <5%, RAM p95 <500 MB
# decimal, 300s iniciais fora quando ha amostras alem); vazamento
# 30-60 vs 90-120 min; saida separa dados_validos de desempenho.

def test_f9c_meta_estourada_reprova_caso_do_driver(tmp_path, capsys):
    # o caso exato reproduzido pelo Driver no f9 (600 MB / 50% CPU):
    # antes saia rc 0 recursos_ok; f9c reprova com as DUAS metas
    m, csvp, work, db, diag, proc = _base(tmp_path)
    _sondas_longas(work, n=2, passo=495)
    cpus = __import__('os').cpu_count() or 1
    _csv_serie_longa(csvp, 100, cpu_por_amostra=1.25 * cpus,
                     rss_engine=lambda i: 400_000_000,
                     rss_painel=lambda i: 200_000_000)
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '495',
                          '--painel', 'presente'))
    assert rc == 5
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out['motivo'] == 'meta_estourada'
    assert out['falhas'] == ['meta_ram_p95', 'meta_cpu_media']
    assert out['desempenho']['meta']['cpu_media'] >= 5.0
    assert out['desempenho']['meta']['ram_p95'] >= 500_000_000


def test_f9c_aquecimento_300s_excluido_da_meta(tmp_path):
    # arranque pesado nos 300s iniciais NAO reprova; depois, na meta
    m, csvp, work, db, diag, proc = _base(tmp_path)
    _sondas_longas(work, n=2, passo=495)
    _csv_serie_longa(
        csvp, 100,
        rss_engine=lambda i: 600_000_000 if i < 60 else 150_000_000,
        rss_painel=lambda i: 200_000_000 if i < 60 else 100_000_000)
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '495',
                          '--painel', 'presente'))
    assert rc == 0


def test_f9c_vazamento_ram_reprova_e_no_limite_aceita(tmp_path):
    # decisão registrada + 01:24:14: RAM media 90-120 min <= 1.15x a de
    # 30-60 min do tempo decorrido da sessao
    m, csvp, work, db, diag, proc = _base(tmp_path)
    _sondas_longas(work)

    def rss_sobe(i):
        return 300_000_000 if 5 * i >= 5400 else 200_000_000

    _csv_serie_longa(csvp, 1441, rss_engine=rss_sobe)
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '7200',
                          '--painel', 'presente'))
    assert rc == 5  # 400 MB vs 300 MB: razao 1.33 > 1.15

    def rss_leve(i):
        return 230_000_000 if 5 * i >= 5400 else 200_000_000

    _csv_serie_longa(csvp, 1441, rss_engine=rss_leve)
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '7200',
                          '--painel', 'presente'))
    assert rc == 0  # 330 MB vs 300 MB: razao 1.10 <= 1.15


def test_f9c_sonda_gap_interno_reprova(tmp_path, capsys):
    # registro: gap entre sondas <= 2x a cadencia (300s -> 600s)
    m, csvp, work, db, diag, proc = _base(tmp_path)
    with open(work / 'token-probe.jsonl', 'w', encoding='utf-8') as f:
        for ep in (1700000000, 1700000010, 1700000025, 1700000725):
            f.write(json.dumps({'type': 'TOKEN_PROBE', 'run_id': 't',
                                'pid': 1, 'probe_epoch': ep,
                                'result': 'ok'}, sort_keys=True) + '\n')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25',
                          '--painel', 'presente'))
    assert rc == 5
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out['motivo'] == 'sonda_gap'
    assert out['gap_s'] == 700


def test_f9c_monotonic_divergente_recusado(tmp_path, capsys):
    # cpu_pct escrito como delta de 5s; o monotonic prova 50s:
    # o validador RECOMPUTA por monotonic_s e recusa a divergencia
    m, csvp, work, db, diag, proc = _base(tmp_path)
    cpus = __import__('os').cpu_count() or 1
    pct_errado = '%.4f' % (100.0 * 12.5 * cpus / (5 * cpus))
    linhas = ['ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct,monotonic_s',
              '1700000000,4321,100.0000,100000000,,0.0']
    for k in range(1, 6):
        linhas.append('170000%04d,4321,%.4f,100000000,%s,%.1f' % (
            1700000000 % 100000 + 5 * k, 100.0 + 12.5 * cpus * k,
            pct_errado, 50.0 * k))
    csvp.write_text('\n'.join(linhas) + '\n', encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25'))
    assert rc == 4
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out['motivo'] == 'cpu_divergente'


def test_f9c_csv_legado_5_colunas_recusado(tmp_path):
    m, csvp, work, db, diag, proc = _base(tmp_path)
    csvp.write_text('ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct\n'
                    '1700000000,4321,100.0,100000000,\n',
                    encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25'))
    assert rc == 4  # csv_header_invalido: contrato novo tem 6 colunas


def test_f9c_diag_e_identidade_obrigatorios(tmp_path):
    m, csvp, work, db, diag, proc = _base(tmp_path)
    # diag ausente
    rc = m.main(_args_f9c(csvp, work, db, tmp_path / 'sem.json', proc,
                          '--min-cobertura-s', '25'))
    assert rc == 4
    # diag sem cpus_logicas validas
    ruim = tmp_path / 'ruim.json'
    ruim.write_text('{"cpus_logicas": 0}', encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, ruim, proc,
                          '--min-cobertura-s', '25'))
    assert rc == 4
    # processos.csv ausente
    rc = m.main(_args_f9c(csvp, work, db, diag, tmp_path / 'sem.csv',
                          '--min-cobertura-s', '25'))
    assert rc == 4
    # pid amostrado sem identidade registrada (8888 fora do csv)
    proc2 = tmp_path / 'proc2.csv'
    proc2.write_text('pid,creation_date,path,papel\n'
                     '4321,"2026-11-22T00:00:00",C:/venv/pythonw.exe,engine\n',
                     encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc2,
                          '--min-cobertura-s', '25'))
    assert rc == 4


def test_f9c_painel_que_some_reprova(tmp_path, capsys):
    # registro: painel que some no meio = REPROVADO, nunca verde
    m, csvp, work, db, diag, proc = _base(tmp_path)
    linhas = csvp.read_text().splitlines()
    engine = [l for l in linhas[1:] if l.split(',')[1] == '4321']
    painel = [l for l in linhas[1:] if l.split(',')[1] == '8888']
    csvp.write_text('\n'.join([linhas[0]] + engine + painel[:2]) + '\n',
                    encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25',
                          '--painel', 'presente'))
    assert rc == 5
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out['motivo'] == 'painel_sumiu'


def test_f9c_saida_separa_dados_validos_e_desempenho(tmp_path, capsys):
    m, csvp, work, db, diag, proc = _base(tmp_path)
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25',
                          '--painel', 'presente'))
    assert rc == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out['dados_validos'] is True
    assert 'ram_total' not in out  # agregados vivem em desempenho
    d = out['desempenho']
    assert d['meta']['aquecimento_s'] == 300.0
    assert d['vazamento'] is None  # janelas 30-60/90-120 fora dos 25s
    assert abs(d['ram_total']['pico'] - 300 * 1024 * 1024) < 1


def test_f9c_controlador_csv_6_colunas_e_validador_com_diag():
    assert 'ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct,monotonic_s' \
        in ENSAIO5
    i_v = ENSAIO5.index('check_recursos_ensaio5.py')
    trecho = ENSAIO5[i_v:ENSAIO5.index('$out=', i_v)]
    for arg in ("'--diag'", "'--processos-csv'", "'--sonda-cadencia-s'",
                'ensaio5-diagnostic.json', '$ProcCsvPath'):
        assert arg in trecho, arg


def _tokens_ps_array_f9c(bloco):
    import re as _r
    toks = []
    for raw in bloco.replace('\n', ' ').split(','):
        tok = raw.strip()
        if not tok:
            continue
        mm = _r.fullmatch(r"'([^']*)'", tok)
        toks.append(mm.group(1) if mm else '<' + tok + '>')
    return toks


def test_f9c_controlador_argv_e_o_launcher_de_producao_mais_extras():
    # decisão registrada (vale pro 5): o controlador NAO monta argv proprio;
    # usa o Build-RunnerArgv do supervisor_producao.ps1 (dot-source) e
    # so adiciona as flags do ensaio 5 por cima (RunnerExtraArgs)
    assert ". (Join-Path $PSScriptRoot 'supervisor_producao.ps1')" \
        in ENSAIO5
    assert 'Build-RunnerArgv $cfg5' in ENSAIO5
    k = ENSAIO5.index('$extras5=@(')
    extras = _tokens_ps_array_f9c(
        ENSAIO5[k + len('$extras5=@('):ENSAIO5.index(')', k)])
    assert extras == ['--max-minutes-ensaio', '<"$MaxMinutesEnsaio">',
                      '--persist-panel-db', '--ensaio-recursos',
                      '--token-probe-s', '<"$TokenProbeS">',
                      '--feed-reconnect', 'on',
                      '--feed-tick-watchdog-s', '10',
                      '--e4-memory-enabled', '--feed-tick-log',
                      '--export-votes-jsonl', '--prompt-variant',
                      'anti_bias']
    import re as _re
    src_runner = (REPO / 'scripts' / 'aceite_1_live_demo.py'
                  ).read_text(encoding='utf-8')
    flags = set(_re.findall(r"add_argument\('(--[a-z0-9-]+)'",
                            src_runner))
    for tok in extras:
        if tok.startswith('--'):
            assert tok in flags, tok


# ---- f9d (Driver 04:46/04:47, decisão registrada): 4 negativos novos ----
# 1) painel so na 1a+ultima amostra (sumido no meio) reprova;
# 2) engine sem nenhuma amostra reprova;
# 3) processos.csv com path vazio = identidade incompleta (rc4);
# 4) UTC 7200s com monotonic 1s = dados invalidos (rc4);
# 5) pid reutilizado com (creation, path) distinto = ambiguo (rc4).

def test_f9d_painel_sozinho_nas_pontas_reprova(tmp_path, capsys):
    # Driver 04:46 negativo 1: painel com so 2 amostras (primeira e
    # ultima) passava no min/max; gap interno > 15s reprova.
    m, csvp, work, db, diag, proc = _base(tmp_path)
    linhas = csvp.read_text().splitlines()
    engine = [l for l in linhas[1:] if l.split(',')[1] == '4321']
    painel = [l for l in linhas[1:] if l.split(',')[1] == '8888']
    csvp.write_text('\n'.join([linhas[0]] + engine
                              + [painel[0], painel[-1]]) + '\n',
                    encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25',
                          '--painel', 'presente'))
    assert rc == 5
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out['motivo'] == 'painel_gap_interno'


def test_f9d_engine_sem_amostras_reprova(tmp_path, capsys):
    # Driver 04:46 negativo 2: painel completo, engine com 0 amostras.
    m, csvp, work, db, diag, proc = _base(tmp_path)
    linhas = csvp.read_text().splitlines()
    painel = [l for l in linhas[1:] if l.split(',')[1] == '8888']
    csvp.write_text('\n'.join([linhas[0]] + painel) + '\n',
                    encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25',
                          '--painel', 'presente'))
    assert rc == 5
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out['motivo'] == 'engine_sumiu'


def test_f9d_processos_path_vazio_recusado(tmp_path):
    # Driver 04:46 negativo 3: identidade sem path = incompleta.
    m, csvp, work, db, diag, proc = _base(tmp_path)
    proc.write_text('pid,creation_date,path,papel\n'
                    '4321,"2026-11-22T00:00:00",,engine\n'
                    '8888,"2026-11-22T00:00:00",,painel\n',
                    encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25'))
    assert rc == 4


def test_f9d_utc_longo_monotonic_curto_recusado(tmp_path, capsys):
    # Driver 04:47 negativo 4: UTC cobre 7200s, monotonic cobre 1s,
    # contadores CPU coerentes com 0 - NUNCA recursos_ok.
    m, csvp, work, db, diag, proc = _base(tmp_path)
    linhas = ['ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct,monotonic_s']
    for k in range(6):
        # cpu_total constante (0 CPU), cpu_pct vazio (sem divergencia)
        linhas.append('%d,4321,100.0000,100000000,,%.1f'
                      % (1700000000 + 1440 * k, 0.2 * k))
    csvp.write_text('\n'.join(linhas) + '\n', encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25',
                          '--max-gap-s', '3600'))
    assert rc == 4
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out['motivo'] == 'cobertura_mono_curta'


def test_f9d_pid_reuso_ambiguo_recusado(tmp_path):
    # registro: pid com (creation, path) distintos = atribuicao
    # ambigua das amostras; reprova (o amostrador chaveia por
    # PID|CreationDate, mas um CSV ambiguo nunca passa).
    m, csvp, work, db, diag, proc = _base(tmp_path)
    proc.write_text('pid,creation_date,path,papel\n'
                    '4321,"2026-11-22T00:00:00",C:/venv/pythonw.exe,engine\n'
                    '4321,"2026-11-22T01:00:00",C:/venv/pythonw.exe,engine\n'
                    '8888,"2026-11-22T00:00:00",C:/venv/painel.exe,painel\n',
                    encoding='utf-8')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25'))
    assert rc == 4


def test_f9d_amostrador_chaveia_baseline_por_pid_e_creation():
    # estatico (sem pwsh): baseline/identidade NUNCA so por PID.
    src = (REPO / 'ops' / 'host'
           / 'controlador-ensaio5-recursos-v22m.ps1').read_text(
               encoding='utf-8-sig')
    assert 'function Chave-Proc' in src
    assert "UltimaPorPid[(Chave-Proc $procCim $idAlvo)]" in src
    assert 'PidsRegistrados.ContainsKey($chave)' in src
    assert 'UltimaPorPid[$chave]' in src


class _SessaoCodigoExplicito:
    # f9p: a Deriv responde EXPLICITAMENTE que o token e invalido.
    def __init__(self, codigo='InvalidToken'):
        self.codigo = codigo
        self.chamadas = 0

    async def balance(self):
        self.chamadas += 1
        raise DemoReadOnlyError(codigo=self.codigo)


def test_probe_codigo_explicito_confirmado_duas_vezes_para(tmp_path):
    # f9p (decisão registrada): fatal SOMENTE com codigo explicito
    # (InvalidToken/AuthorizationRequired) confirmado em 2 sondas
    # consecutivas - ai sim stop limpo.
    linhas, diag, stop_antes = _roda_probe_com_stop(
        _SessaoCodigoExplicito(), tmp_path, rodadas=8)
    assert stop_antes is True
    resultados = [l['result'] for l in linhas]
    assert resultados == ['erro', 'erro', 'fatal']
    assert linhas[0]['codigo'] == 'InvalidToken'
    assert linhas[-1]['codigo'] == 'InvalidToken'


def test_probe_codigo_explicito_uma_vez_nao_para(tmp_path):
    # f9p: codigo explicito UMA vez nao para - precisa confirmar 2x.

    class _Sessao:
        def __init__(self):
            self.chamadas = 0

        async def balance(self):
            self.chamadas += 1
            if self.chamadas == 1:
                raise DemoReadOnlyError(codigo='AuthorizationRequired')
            return {'ok': True}

    linhas, diag, stop_antes = _roda_probe_com_stop(_Sessao(), tmp_path)
    assert stop_antes is False
    resultados = [l['result'] for l in linhas]
    assert resultados[0] == 'erro' and resultados[1] == 'ok'
    assert linhas[0]['codigo'] == 'AuthorizationRequired'


class _SessaoSocketMortoUmaVez:
    # f9p (Driver 07:46, decisão registrada): socket autenticado morre
    # ocioso; a sonda reconecta (reabre + reautentica) e o retry sai ok.
    def __init__(self):
        self.morto = True
        self.reconexoes = 0

    async def balance(self):
        if self.morto:
            raise DemoReadOnlyError(classe='ConnectionClosed',
                                    ws_close=1006)
        return {'ok': True}

    async def connect_and_verify(self):
        self.reconexoes += 1
        self.morto = False
        return {'verified': True}


def test_probe_socket_morto_reconecta_e_prova_diagnostico(tmp_path):
    ses = _SessaoSocketMortoUmaVez()
    linhas, diag, stop_antes = _roda_probe_com_stop(ses, tmp_path)
    assert stop_antes is False
    assert ses.reconexoes >= 1
    resultados = [l['result'] for l in linhas]
    assert resultados[0] == 'erro'
    assert linhas[0]['classe'] == 'ConnectionClosed'
    assert linhas[0]['ws_close'] == 1006
    assert 'ok' in resultados[1:]


class _SessaoSocketFechado:
    # f9p (decisão registrada): socket encontrado FECHADO entre sondas ->
    # a sonda reabre e reautentica ANTES de reportar erro.
    def __init__(self):
        self.estado = 'CLOSED'
        self.reconexoes = 0

    def _diagnostico_socket(self):
        return dict(estado=self.estado, ultimo_trafego_epoch=None,
                    ws_close_codigo=1006, pings='a_cada_30s')

    async def connect_and_verify(self):
        self.reconexoes += 1
        self.estado = 'OPEN'
        return {'verified': True}

    async def balance(self):
        assert self.estado == 'OPEN'
        return {'ok': True}


def test_probe_socket_fechado_reabre_antes_de_reportar_erro(tmp_path):
    ses = _SessaoSocketFechado()
    linhas, diag, stop_antes = _roda_probe_com_stop(ses, tmp_path)
    assert stop_antes is False
    assert ses.reconexoes >= 1
    resultados = [l['result'] for l in linhas]
    assert resultados[0] == 'reconectado'
    assert resultados[1] == 'ok'
    assert 'erro' not in resultados


def test_probe_socket_autenticado_keepalive_30s():
    # f9p (decisão registrada): o socket autenticado manda ping a cada 30s.
    fonte = (REPO / 'engine' / 'data' / 'deriv_demo_readonly.py').read_text()
    assert 'ping_interval=30' in fonte


# ---- f9q (Driver 08:18/08:19 + decisão registrada): integracao sonda ->
# validador. Transitorio RECUPERADO conta no relatorio e nao reprova;
# reprovam fatal 2x e erro sem recuperacao. Demais criterios intactos.


def _base_ensaio(tmp_path):
    return _base(tmp_path)


def test_recursos_reconectado_depois_ok_aprovado(tmp_path):
    m, csvp, work, db, diag, proc = _base_ensaio(tmp_path)
    _work_com_sondas(work, resultados=('reconectado', 'ok', 'ok'))
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25',
                          '--painel', 'presente'))
    assert rc == 0


def test_recursos_timeout_recuperado_aprovado(tmp_path):
    m, csvp, work, db, diag, proc = _base_ensaio(tmp_path)
    _work_com_sondas(work, resultados=('ok', 'erro', 'ok'))
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25',
                          '--painel', 'presente'))
    assert rc == 0


def test_recursos_invalidtoken_1x_recuperado_aprovado(tmp_path):
    # codigo explicito UMA vez + ok depois: sem confirmacao 2x, NAO
    # reprova (decisão registrada).
    m, csvp, work, db, diag, proc = _base_ensaio(tmp_path)
    _work_com_sondas(work, resultados=('ok', 'erro', 'ok'),
                     codigo='InvalidToken')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25',
                          '--painel', 'presente'))
    assert rc == 0


def test_recursos_fatal_confirmado_2x_reprova(tmp_path, capsys):
    m, csvp, work, db, diag, proc = _base_ensaio(tmp_path)
    _work_com_sondas(work, resultados=('ok', 'erro', 'fatal'),
                     codigo='InvalidToken')
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25'))
    assert rc == 5
    saida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert saida['motivo'] == 'token_invalido'
    assert saida['erro'] == 'InvalidToken'


def test_recursos_erro_sem_recuperar_reprova(tmp_path, capsys):
    m, csvp, work, db, diag, proc = _base_ensaio(tmp_path)
    _work_com_sondas(work, resultados=('ok', 'erro'))
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25'))
    assert rc == 5
    saida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert saida['motivo'] == 'sonda_sem_recuperacao'


def test_recursos_relatorio_conta_reconexoes_e_recuperadas(tmp_path, capsys):
    # transitorio recuperado REGISTRADO E CONTADO no relatorio
    m, csvp, work, db, diag, proc = _base_ensaio(tmp_path)
    _work_com_sondas(work, resultados=('reconectado', 'erro', 'ok'))
    rc = m.main(_args_f9c(csvp, work, db, diag, proc,
                          '--min-cobertura-s', '25',
                          '--painel', 'presente'))
    assert rc == 0
    saida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert saida['sondas_reconectadas'] == 1
    assert saida['sondas_recuperadas'] == 1


def test_sonda_final_roda_apos_transitorio_recuperado(tmp_path):
    # registro: apos transitorio recuperado, o ESTADO atual limpa
    # (historico preservado) e a guarda do finally roda a sonda final.
    ses = _SessaoSocketMortoUmaVez()
    linhas, diag, stop_antes = _roda_probe_com_stop(ses, tmp_path)
    assert stop_antes is False
    assert ses.reconexoes >= 1
    assert 'token_probe' not in diag
    assert diag['token_probe_historico'] == ['DemoReadOnlyError']
    # a guarda do finally continua EXATAMENTE a mesma
    fonte = (REPO / 'scripts' / 'aceite_1_live_demo.py').read_text()
    assert "and 'token_probe' not in pump_diag" in fonte


def test_sonda_fatal_marca_estado_e_para(tmp_path):
    linhas, diag, stop_antes = _roda_probe_com_stop(
        _SessaoCodigoExplicito(), tmp_path, rodadas=8)
    assert stop_antes is True
    assert diag['token_probe'] == 'fatal:InvalidToken'


class _SessaoRevogadaParaNoSexto:
    # fix3 (decisão registrada): cenario time-ok/balance-revogada com stop
    # INTERNO no 6o balance (fim do 2o ciclo completo de 3 sondas) -
    # sem thread nem relogio de parede.
    def __init__(self, stop_flag):
        self._stop_flag = stop_flag
        self.chamadas = 0

    async def _time_message(self):
        return ('{"time":1795319000}', 1)

    async def balance(self):
        from engine.data.deriv_demo_readonly import DemoReadOnlyError
        self.chamadas += 1
        if self.chamadas >= 6:
            self._stop_flag['stop'] = True
        raise DemoReadOnlyError()


async def _sleep_zero(_segundos):
    # relogio injetado: nenhuma espera real (decisão registrada)
    return None


def test_probe_transitorio_deterministico_sem_sleep_de_parede(tmp_path):
    # fix3 (decisão registrada): mesmo cenario do
    # test_probe_token_revogado_com_time_ok, mas dirigido por relogio
    # injetado (sleep zero) e stop interno da propria sessao. O ciclo
    # COMPLETA antes de parar, entao a classificacao final do diag e
    # estavel - a versao com thread+sleep de parede podia parar no
    # meio do backoff e deixar o diag com o valor por-sonda (flake).
    stop_flag = {'stop': False}
    diag = {}
    ses = _SessaoRevogadaParaNoSexto(stop_flag)
    asyncio.run(runner._token_probe(
        ses, tmp_path, stop_flag, monotonic=time.monotonic,
        utc=lambda: float(NOW), sleep=_sleep_zero,
        interval_s=300.0, diag=diag, backoff_s=(5.0, 15.0)))
    assert ses.chamadas == 6  # 2 ciclos x 3 sondas (1 + 2 do backoff)
    assert stop_flag['stop'] is True
    arq = tmp_path / 'token-probe.jsonl'
    linhas = [json.loads(l) for l in arq.read_text().splitlines() if l]
    assert len(linhas) == 6
    for l in linhas:
        assert l['result'] == 'erro'
        assert l['error'] == 'DemoReadOnlyError'
    assert diag['token_probe'] == 'transitorio:DemoReadOnlyError'


class _SessaoParaNoSegundo:
    # fix4 (decisão registrada): stop INTERNO durante a 1a sonda do backoff
    # (2o balance) - a proxima verificacao de stop cai no meio do
    # backoff, a condicao exata do flake do teste antigo.
    def __init__(self, stop_flag):
        self._stop_flag = stop_flag
        self.chamadas = 0

    async def balance(self):
        from engine.data.deriv_demo_readonly import DemoReadOnlyError
        self.chamadas += 1
        if self.chamadas >= 2:
            self._stop_flag['stop'] = True
        raise DemoReadOnlyError()


def test_stop_no_meio_do_backoff_mantem_prefixo_transitorio(tmp_path):
    # fix4 (decisão registrada): parada externa no meio do backoff NUNCA
    # deixa o diag com a classe pura por-sonda; o estado final mantem
    # o prefixo 'transitorio:'. Dirigido por relogio injetado (sleep
    # zero) e stop interno - deterministico.
    stop_flag = {'stop': False}
    diag = {}
    ses = _SessaoParaNoSegundo(stop_flag)
    asyncio.run(runner._token_probe(
        ses, tmp_path, stop_flag, monotonic=time.monotonic,
        utc=lambda: float(NOW), sleep=_sleep_zero,
        interval_s=300.0, diag=diag, backoff_s=(5.0, 15.0)))
    assert ses.chamadas == 2  # sonda inicial + 1a do backoff
    linhas = [json.loads(l) for l in
              (tmp_path / 'token-probe.jsonl').read_text().splitlines()
              if l]
    assert len(linhas) == 2
    for l in linhas:
        assert l['result'] == 'erro'
        assert l['error'] == 'DemoReadOnlyError'
    assert diag['token_probe'] == 'transitorio:DemoReadOnlyError'
