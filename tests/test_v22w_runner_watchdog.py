# v22w (decisão registrada; gate do Driver 23:46): watchdog com relaunch
# automatico, limite de taxa (nunca loop), traceback por queda, gate
# de intent preservado (o watchdog nunca toca no SQLite - a
# reconciliacao acontece dentro do runner relancado).
import json
import os
from pathlib import Path

from scripts import runner_watchdog


class _Proc:
    def __init__(self, rc):
        self.returncode = rc


def _run_fake(resultados, chamadas):
    def run(cmd):
        chamadas.append(list(cmd))
        return _Proc(resultados[min(len(chamadas) - 1, len(resultados) - 1)])
    return run


def _le_log(path):
    return [json.loads(l) for l in
            path.read_text(encoding='utf-8').splitlines()]


def _sitecustomize_fake_ws(directory):
    """Instala uma sonda WS local deterministica apenas no filho real."""
    code = '''import asyncio
import json
import os
try:
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    SYMBOLS = sorted(set(FOREX_UNIVERSE_20261112) | {'frxEURUSD', 'frxGBPUSD', 'frxUSDJPY'})
except Exception:
    SYMBOLS = ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY']
MODE = os.environ.get('ODT_FAKE_WS_MODO')
class _FakeWS:
    def __init__(self):
        self.queue = asyncio.Queue()
    async def __aenter__(self):
        return self
    async def __aexit__(self, *args):
        return False
    async def send(self, payload):
        request = json.loads(payload)
        rid = request['req_id']
        if 'trading_times' in request:
            opened = {'open': ['00:00:00'], 'close': ['23:59:59']} if MODE == 'open' else {'open': ['--'], 'close': ['--']}
            response = {'msg_type': 'trading_times', 'req_id': rid,
                        'echo_req': {'req_id': rid, 'trading_times': request['trading_times']},
                        'trading_times': {'markets': [{'submarkets': [{'symbols': [
                            {'underlying_symbol': sym, 'times': opened} for sym in SYMBOLS
                        ]}]}]}}
        elif 'active_symbols' in request:
            response = {'msg_type': 'active_symbols', 'req_id': rid,
                        'echo_req': {'req_id': rid, 'active_symbols': 'brief'},
                        'active_symbols': [{'underlying_symbol': sym,
                            'exchange_is_open': 1 if MODE == 'open' else 0,
                            'is_trading_suspended': 0} for sym in SYMBOLS]}
        else:
            return
        await self.queue.put(json.dumps(response))
    async def recv(self):
        return await self.queue.get() if not self.queue.empty() else await asyncio.Future()
def _connect(*args, **kwargs):
    return _FakeWS()
if MODE in ('open', 'closed'):
    import websockets.asyncio.client as _wac
    _wac.connect = _connect
'''
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'sitecustomize.py').write_text(code, encoding='utf-8')


def test_saida_limpa_nunca_relanca(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([0], chamadas))
    assert rc == 0 and len(chamadas) == 1
    eventos = _le_log(log)
    assert [e['event'] for e in eventos] == ['clean_exit']


def test_relanca_ate_o_runner_estabilizar(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([1, 6, 0], chamadas))
    assert rc == 0 and len(chamadas) == 3
    eventos = [e['event'] for e in _le_log(log)]
    assert eventos == ['crash', 'relaunch', 'crash', 'relaunch',
                       'clean_exit']


def test_limite_de_taxa_para_com_rc3(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--max-relaunches', '3', '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([1] * 99, chamadas))
    assert rc == 3
    assert len(chamadas) == 4  # 1 original + 3 relancamentos
    eventos = _le_log(log)
    assert eventos[-1]['event'] == 'rate_limited'


def test_backoff_limitado_a_60s(tmp_path):
    chamadas = []
    esperas = []
    log = tmp_path / 'w.jsonl'
    runner_watchdog.main(
        ['--log', str(log), '--max-relaunches', '8', '--', 'runner'],
        sleep=esperas.append, run=_run_fake([1] * 99, chamadas))
    assert esperas == [2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0, 60.0]


def test_queda_registra_traceback_do_cycle_log(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    cycle = tmp_path / 'cycle-log.jsonl'
    cycle.write_text(json.dumps(dict(gate_reason='fatal_error',
                                     traceback='Traceback (fake)')) + '\n',
                     encoding='utf-8')
    runner_watchdog.main(
        ['--log', str(log), '--cycle-log', str(cycle),
         '--max-relaunches', '0', '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([1], chamadas))
    crash = [e for e in _le_log(log) if e['event'] == 'crash'][0]
    assert crash['traceback'] == 'Traceback (fake)'
    assert crash['exit_code'] == 1


def test_sem_cycle_log_queda_registra_traceback_none(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    runner_watchdog.main(
        ['--log', str(log), '--max-relaunches', '0', '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([6], chamadas))
    crash = [e for e in _le_log(log) if e['event'] == 'crash'][0]
    assert crash['traceback'] is None


def test_stop_file_impede_relancamento(tmp_path):
    # v22w2 (Driver 00:06): o STOP vence ANTES de qualquer launch -
    # com o arquivo ja presente na largada, o runner NUNCA executa
    # (semantica anterior, checar so apos crash, removida a pedido do
    # gate do Driver).
    chamadas = []
    log = tmp_path / 'w.jsonl'
    stop = tmp_path / 'STOP'
    stop.write_text('x', encoding='utf-8')
    rc = runner_watchdog.main(
        ['--log', str(log), '--stop-file', str(stop), '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([1, 0], chamadas))
    assert rc == 0 and chamadas == []
    assert _le_log(log)[-1]['event'] == 'stop_file'


def test_watchdog_nunca_toca_no_sqlite(tmp_path):
    # Gate do Driver: o watchdog so relanca o processo; o DB de
    # intents fica byte-identico (reconciliacao e do runner).
    import sqlite3
    db = tmp_path / 'mem.sqlite'
    conn = sqlite3.connect(str(db))
    conn.execute('CREATE TABLE order_intents(state TEXT)')
    conn.execute("INSERT INTO order_intents VALUES('intent')")
    conn.commit()
    antes = open(str(db), 'rb').read()
    chamadas = []
    runner_watchdog.main(
        ['--log', str(tmp_path / 'w.jsonl'), '--max-relaunches', '0',
         '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([1], chamadas))
    conn.close()
    assert open(str(db), 'rb').read() == antes


# v22w2 (Driver 00:06/00:07, decisão registrada): STOP sagrado antes de
# cada launch e apos cada sleep; allowlist de rc recuperavel; denylist
# de seguranca escala sem relancar; gate de intents por leitura.
import sqlite3 as _sqlite3

import pytest as _pytest




def test_stop_durante_backoff_nao_relanca(tmp_path):
    # Repro do gate do Driver (c423e771): STOP criado DURANTE o sleep
    # de backoff - o runner NUNCA e relancado.
    chamadas = []
    log = tmp_path / 'w.jsonl'
    stop = tmp_path / 'STOP'

    def _sleep_com_stop(_s):
        stop.write_text('PARAR TUDO', encoding='utf-8')

    rc = runner_watchdog.main(
        ['--log', str(log), '--stop-file', str(stop),
         '--max-relaunches', '9', '--', 'runner'],
        sleep=_sleep_com_stop, run=_run_fake([1, 1, 1], chamadas))
    assert rc == 0 and len(chamadas) == 1
    eventos = [e['event'] for e in _le_log(log)]
    assert eventos == ['crash', 'relaunch', 'stop_file']


@_pytest.mark.parametrize('rc_saida', [2, 3, 5, 42])
def test_rc_de_seguranca_ou_desconhecido_nao_relanca(tmp_path, rc_saida):
    # Denylist (2 config/drain, 3 manual_review, 5 stop_failed) e rc
    # DESCONHECIDO (42): erro de seguranca NUNCA relanca, escala rc 3.
    chamadas = []
    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--max-relaunches', '9', '--', 'runner'],
        sleep=lambda s: None,
        run=_run_fake([rc_saida, 0], chamadas))
    assert rc == 3 and len(chamadas) == 1
    evento = _le_log(log)[-1]
    assert evento['event'] == 'escalate_manual_review'
    assert evento['exit_code'] == rc_saida


def test_rc_stopped_by_owner_propaga_sem_relancar(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--max-relaunches', '9', '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([4, 0], chamadas))
    assert rc == 4 and len(chamadas) == 1
    assert _le_log(log)[-1]['event'] == 'stopped_by_owner'


def test_morte_por_sinal_relanca(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--max-relaunches', '9', '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([130, 0], chamadas))
    assert rc == 0 and len(chamadas) == 2


def _db_com_intents(db, estados):
    conn = _sqlite3.connect(str(db))
    conn.execute('CREATE TABLE order_intents('
                 'idempotency_key TEXT, scope TEXT, decision_id INTEGER,'
                 ' proposal_id INTEGER, created_ms INTEGER,'
                 ' contract_id INTEGER, state TEXT)')
    for i, st in enumerate(estados):
        conn.execute('INSERT INTO order_intents VALUES(?,?,?,?,?,?,?)',
                     ('k%d' % i, 'sc', 1, 10, 1000, i, st))
    conn.commit()
    conn.close()


@_pytest.mark.parametrize('estado', ['bought_unrecorded', 'unknown',
                                     'uncertain'])
def test_intent_pendente_bloqueia_segundo_envio(tmp_path, estado):
    # Teste integrado watchdog+intents (Driver 00:07): crash
    # recuperavel com intent sentado em bought_unrecorded/unknown/
    # uncertain = NAO relanca (segundo envio impossivel, nunca duplica
    # frame nem ordem), escala rc 3 para revisao manual.
    db = tmp_path / 'mem.sqlite'
    _db_com_intents(db, ['intent', estado])
    chamadas = []
    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--db-path', str(db),
         '--max-relaunches', '9', '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([1, 1], chamadas))
    assert rc == 3 and len(chamadas) == 1
    assert _le_log(log)[-1]['event'] == 'intents_manual_review'


def test_intents_reconciliados_permitem_relancamento(tmp_path):
    # Estados finais/recentes NAO bloqueiam: so os sentados exigem
    # revisao.
    db = tmp_path / 'mem.sqlite'
    _db_com_intents(db, ['intent', 'sent', 'settled'])
    chamadas = []
    rc = runner_watchdog.main(
        ['--log', str(tmp_path / 'w.jsonl'), '--db-path', str(db),
         '--max-relaunches', '9', '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([1, 0], chamadas))
    assert rc == 0 and len(chamadas) == 2


def test_db_ilegivel_fail_closed_nao_relanca(tmp_path):
    # Sem prova de intents limpos, NAO relanca (fail-closed).
    db = tmp_path / 'mem.sqlite'
    db.write_bytes(b'nao e sqlite')
    chamadas = []
    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--db-path', str(db),
         '--max-relaunches', '9', '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([1, 0], chamadas))
    assert rc == 3 and len(chamadas) == 1
    assert _le_log(log)[-1]['event'] == 'intents_manual_review'


def test_runner_real_rc_de_seguranca_nao_relanca(tmp_path):
    # Runner REAL (subprocesso): --aceite1-live-demo sem credenciais
    # sai rc 2 (session_config_missing) - saida de seguranca, o
    # watchdog NUNCA relanca e escala rc 3 com UMA unica execucao.
    import subprocess
    import sys
    script = str(Path(__file__).resolve().parents[1]
                 / 'scripts' / 'aceite_1_live_demo.py')
    fake_ws_dir = tmp_path / 'fake-ws-open'
    _sitecustomize_fake_ws(fake_ws_dir)
    chamadas = []

    def _run_real(cmd):
        env = {**os.environ,
               'PYTHONPATH': str(fake_ws_dir) + os.pathsep + os.environ.get('PYTHONPATH', ''),
               'ODT_FAKE_WS_MODO': 'open'}
        proc = subprocess.run(cmd, capture_output=True, timeout=120, env=env)
        chamadas.append(proc.returncode)
        return proc

    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--max-relaunches', '9',
         '--', sys.executable, script, '--aceite1-live-demo'],
        sleep=lambda s: None, run=_run_real)
    assert rc == 3 and chamadas == [2]
    assert _le_log(log)[-1]['event'] == 'escalate_manual_review'


def test_runner_market_closed_rc0_nao_relanca(tmp_path):
    import subprocess
    import sys
    script = str(Path(__file__).resolve().parents[1]
                 / 'scripts' / 'aceite_1_live_demo.py')
    fake_ws_dir = tmp_path / 'fake-ws-closed'
    _sitecustomize_fake_ws(fake_ws_dir)
    chamadas = []

    def _run_real(cmd):
        env = {**os.environ,
               'PYTHONPATH': str(fake_ws_dir) + os.pathsep + os.environ.get('PYTHONPATH', ''),
               'ODT_FAKE_WS_MODO': 'closed'}
        proc = subprocess.run(cmd, capture_output=True, timeout=120, env=env)
        chamadas.append(proc.returncode)
        return proc

    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--max-relaunches', '9',
         '--', sys.executable, script, '--aceite1-live-demo'],
        sleep=lambda s: None, run=_run_real)
    eventos = [e['event'] for e in _le_log(log)]
    assert rc == 0, f'rc obtido: {rc}'
    assert chamadas == [0], f'chamadas obtidas: {chamadas}'
    assert 'escalate_manual_review' not in eventos, f'eventos obtidos: {eventos}'


def test_injecao_fake_ws_nao_vaza_para_codigo_de_producao():
    raiz = Path(__file__).resolve().parents[1]
    arquivos = (p for pasta in ('engine', 'scripts', 'web')
                for p in (raiz / pasta).rglob('*.py'))
    proibidas = ('ODT_FAKE_WS_MODO', 'sitecustomize')
    infracoes = [f'{arquivo}: {termo}' for arquivo in arquivos
                 for termo in proibidas
                 if termo in arquivo.read_text(encoding='utf-8')]
    assert not infracoes, 'Mecanismo fake vazou para producao: ' + ', '.join(infracoes)


def test_child_log_recebe_saida_do_filho(tmp_path):
    # --child-log: stdout+stderr do filho anexados no arquivo (uso sob
    # o wrapper Windows, que redireciona streams so em processo - o
    # log de evidencia do runner segue no arquivo que os gates leem).
    import subprocess
    import sys
    child_log = tmp_path / 'child.log'
    chamadas = []

    def _run(cmd, **kw):
        chamadas.append(kw)
        return subprocess.run(cmd, **kw)

    rc = runner_watchdog.main(
        ['--log', str(tmp_path / 'w.jsonl'), '--child-log',
         str(child_log), '--', sys.executable, '-c',
         'print("ola-runner")'],
        sleep=lambda s: None, run=_run)
    assert rc == 0
    assert 'ola-runner' in child_log.read_text(encoding='utf-8')
    assert chamadas[0].get('stdout') is not None


def test_intents_fecha_conexao_sqlite(tmp_path, monkeypatch):
    # Driver 00:22 (Windows real): a leitura ro do DB fecha o handle
    # EXPLICITAMENTE - sem close, a limpeza do DB temporario no Windows
    # falha com WinError 32.
    db = tmp_path / 'mem.sqlite'
    _db_com_intents(db, ['sent'])
    fechadas = []
    real = _sqlite3.connect

    class _Conn:
        def __init__(self, c):
            self._c = c

        def execute(self, *a, **k):
            return self._c.execute(*a, **k)

        def close(self):
            fechadas.append(True)
            return self._c.close()

    monkeypatch.setattr(runner_watchdog.sqlite3, 'connect',
                        lambda *a, **k: _Conn(real(*a, **k)))
    assert runner_watchdog._intents_pendentes(str(db)) is False
    assert fechadas == [True]
