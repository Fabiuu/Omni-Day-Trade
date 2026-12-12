"""Subepisodios DEMO (<=60 min, limite real do runner), pendencias de
settlement, gate de encerramento e prova e2e do argv no parser real."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from scripts import longa_demo_portatil as portatil
from scripts.evidencia_harness import longa_demo_windows as roteiro

REPO = Path(__file__).resolve().parents[1]
ENV = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}


def _db(path, linhas=()):
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE IF NOT EXISTS order_intents'
                 ' (state TEXT, settle_profit TEXT)')
    conn.executemany('INSERT INTO order_intents VALUES (?, ?)', linhas)
    conn.commit()
    conn.close()


class _Filho:
    def __init__(self, cmd, agora, efeito=None):
        self.cmd = cmd
        self.pid = 7
        self._handle = 0
        self.minutos = int(cmd[cmd.index('--max-minutes') + 1])
        self.nascimento = agora()
        self.agora = agora
        self.terminado = False
        self.efeito = efeito

    def poll(self):
        if self.terminado:
            return 1
        if self.agora() >= self.nascimento + self.minutos * 60:
            if self.efeito:
                self.efeito()
                self.efeito = None
            return 0
        return None

    def terminate(self):
        self.terminado = True

    def wait(self, timeout=None):
        return 1


def _relogio(t0):
    r = {'t': t0}
    return (lambda: r['t']), (lambda s: r.__setitem__('t', r['t'] + s))


def _spawn(tmp_path, agora, dormir, filhos, db):
    def popen(cmd, cwd=None):
        f = _Filho(cmd, agora)
        filhos.append(f)
        return f
    return roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path=str(db), service='s', username='u', pin='VRTC1',
        llm_service='l', llm_username='lu', stop_port=49999,
        agora=agora, dormir=dormir, popen=popen)


def test_subepisodios_no_limite_real_e_saida_graciosa(tmp_path):
    db = tmp_path / 'db.sqlite'
    _db(db)
    agora, dormir = _relogio(0.0)
    filhos = []
    rc, met = _spawn(tmp_path, agora, dormir, filhos, db)('A', 210 * 60)
    assert rc == 0
    minutos = [f.minutos for f in filhos]
    assert minutos == [52, 52, 52, 52]
    assert all(m <= 60 for m in minutos)  # limite REAL do runner
    assert not any(f.terminado for f in filhos)  # nunca mata antes


def test_pendencias_bloqueiam_proximo_subepisodio(tmp_path):
    db = tmp_path / 'db.sqlite'
    _db(db)
    agora, dormir = _relogio(0.0)
    filhos = []

    def popen(cmd, cwd=None):
        def efeito():
            _db(db, [('bought_unrecorded', None)])
        f = _Filho(cmd, agora, efeito=efeito)
        filhos.append(f)
        return f

    spawn = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path=str(db), service='s', username='u', pin='VRTC1',
        llm_service='l', llm_username='lu', stop_port=49999,
        agora=agora, dormir=dormir, popen=popen)
    rc, met = spawn('A', 210 * 60)
    assert rc != 0 and len(filhos) == 1


def test_verifica_encerramento_gate_de_reabertura(tmp_path):
    db = tmp_path / 'db.sqlite'
    _db(db)
    vivo = _Filho(['x', '--max-minutes', '1'], lambda: 0.0)
    assert roteiro.verifica_encerramento(vivo, db) == 'filho_ativo'
    vivo.terminado = True
    assert roteiro.verifica_encerramento(vivo, db) == 'ok'
    _db(db, [('unknown', None)])
    assert roteiro.verifica_encerramento(vivo, db) == 'intents_pendentes'


def test_e2e_argv_gerado_passa_na_validacao_real_do_runner(tmp_path):
    """argv real (perfil fixo do launcher + max-minutes do subepisodio)
    no parser/validador REAL do aceite_1_live_demo via --validate-config-only."""
    args = SimpleNamespace(runner_root=str(REPO), runner_commit='c' * 40,
                           work_root=str(tmp_path),
                           db_path=str(tmp_path / 'db.sqlite'),
                           service='svc', username='usr', pin='VRTC123456',
                           llm_service='lsvc', llm_username='lusr',
                           max_minutes=52, stop_port=49999, symbols=None)
    from scripts.launcher_demo_continuo import argv_runner
    cmd = [sys.executable, str(REPO / 'scripts' / 'aceite_1_live_demo.py')]
    cmd += argv_runner(portatil._cfg_perfil(args))[5:]
    cmd += ['--validate-config-only']
    r = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True,
                       env=ENV, timeout=120)
    assert r.returncode == 0 and 'config_valid' in r.stdout


def test_e2e_max_minutes_210_e_recusado_pelo_runner_real(tmp_path):
    args = SimpleNamespace(runner_root=str(REPO), runner_commit='c' * 40,
                           work_root=str(tmp_path),
                           db_path=str(tmp_path / 'db.sqlite'),
                           service='svc', username='usr', pin='VRTC123456',
                           llm_service='lsvc', llm_username='lusr',
                           max_minutes=210, stop_port=49999, symbols=None)
    from scripts.launcher_demo_continuo import argv_runner
    cmd = [sys.executable, str(REPO / 'scripts' / 'aceite_1_live_demo.py')]
    cmd += argv_runner(portatil._cfg_perfil(args))[5:]
    cmd += ['--validate-config-only']
    r = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True,
                       env=ENV, timeout=120)
    assert r.returncode == 2 and 'config_invalid' in r.stdout
    assert 'max_minutes' in r.stdout


def test_cli_propaga_int_e_recusa_tipo_inesperado(tmp_path):
    def base():
        return ['--runner-root', str(REPO), '--runner-commit', _head(),
                '--work-root', str(tmp_path),
                '--db-path', str(tmp_path / 'db.sqlite'),
                '--service', 'svc', '--username', 'usr', '--pin', 'VRTC123456',
                '--max-minutes', '52', '--stop-port', '49157']
    assert portatil.cli(base(), run_func=lambda *a: 0) == 0
    assert portatil.cli(base(), run_func=lambda *a: 3) == 3
    assert portatil.cli(base(), run_func=lambda *a: 'session_failed') == 1
    assert portatil.cli(base(), run_func=lambda *a: {'status': 'ok'}) == 1
    assert portatil.cli(base(), run_func=lambda *a: True) == 1


def _head():
    return subprocess.run(['git', '-C', str(REPO), 'rev-parse', 'HEAD'],
                          capture_output=True, text=True, check=True).stdout.strip()


class _FilhoTravado:
    """Filho que nao termina no prazo; terminate corta settlement."""
    def __init__(self, cmd, db):
        self.cmd = cmd
        self.pid = 9
        self._handle = 0
        self.db = db
        self.terminado = False
        self._morto = False

    def poll(self):
        return 1 if self._morto else None

    def terminate(self):
        self.terminado = True
        _db(self.db, [('bought_unrecorded', None)])
        self._morto = True

    def wait(self, timeout=None):
        return 1


def test_filho_atrasado_nao_abre_outro_nem_permite_reabrir(tmp_path):
    db = tmp_path / 'db.sqlite'
    _db(db)
    agora, dormir = _relogio(0.0)
    filhos = []

    def popen(cmd, cwd=None):
        f = _FilhoTravado(cmd, db)
        filhos.append(f)
        return f

    spawn = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path=str(db), service='s', username='u', pin='VRTC1',
        llm_service='l', llm_username='lu', stop_port=49999,
        agora=agora, dormir=dormir, popen=popen)
    rc, met = spawn('A', 210 * 60)
    assert rc != 0 and len(filhos) == 1
    assert roteiro.verifica_encerramento(filhos[0], db) == 'intents_pendentes'


def test_verifica_encerramento_db_ausente_depois_de_sessao(tmp_path):
    ausente = tmp_path / 'sem.sqlite'
    assert roteiro.verifica_encerramento(None, ausente,
                                         sessao_houve=True) == 'db_ausente'
    assert roteiro.verifica_encerramento(None, ausente,
                                         sessao_houve=False) == 'ok'


def test_watchdog_kill_sempre_com_wait(tmp_path):
    db = tmp_path / 'db.sqlite'
    _db(db)
    agora, dormir = _relogio(0.0)
    chamadas = []

    class FilhoTeimoso:
        def __init__(self, cmd):
            self.pid = 5
            self._handle = 0

        def poll(self):
            return None if 'kill' not in chamadas else 1

        def terminate(self):
            chamadas.append('terminate')
            raise RuntimeError('recusado')

        def kill(self):
            chamadas.append('kill')

        def wait(self, timeout=None):
            chamadas.append('wait')
            if self.poll() is None:
                raise TimeoutError('timeout')
            return 1

    spawn = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path=str(db), service='s', username='u', pin='VRTC1',
        llm_service='l', llm_username='lu', stop_port=49999,
        agora=agora, dormir=dormir,
        popen=lambda cmd, cwd=None: FilhoTeimoso(cmd))
    rc, met = spawn('A', 210 * 60)
    assert rc != 0
    assert chamadas == ['terminate', 'wait', 'kill', 'wait']


def test_ultimo_subepisodio_desconta_a_graca_do_fim(tmp_path):
    db = tmp_path / 'db.sqlite'
    _db(db)
    agora, dormir = _relogio(0.0)
    filhos = []

    def popen(cmd, cwd=None):
        f = _Filho(cmd, agora)
        filhos.append(f)
        return f

    spawn = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path=str(db), service='s', username='u', pin='VRTC1',
        llm_service='l', llm_username='lu', stop_port=49999,
        agora=agora, dormir=dormir, popen=popen)
    rc, met = spawn('A', 210 * 60)
    assert rc == 0
    for f in filhos:
        # cada filho tem prazo proprio + gracia de 120s DENTRO do fim absoluto
        assert f.nascimento + f.minutos * 60 + 120 <= 210 * 60
