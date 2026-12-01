"""Hooks reais do update in-place (v22x37z, decisão registrada).

parar: espera janela sem contrato aberto (banco E API), para o motor com
um sentinela PROPRIO do updater (HALT_SISTEMA com motivo update_in_place e
nonce; o launcher/runner ja o honram, sem mudar motor nem gate), espera o
runner sair SOZINHO, reconfirma zero exposicao,
para tray/relay/painel e confirma que nenhum processo do app segura app\\.
Se algo nao parar no tempo limite: levanta erro (o update aborta sem trocar
nada e aplica_update religa tudo). NUNCA forca o motor; processos que nao
sao o motor so sao encerrados depois de provada exposicao zero.
iniciar: remove SO o proprio sentinela (confere o nonce) e sobe a bandeja
(que sobe motor, relay e painel). O STOP_DONO (PARAR do dono) NUNCA e
criado, removido nem alterado aqui: se estava ativo antes, continua ativo
depois e o motor nao volta a operar sozinho.
smoke: python embed isolado confere MANIFEST/commit e importa painel e runner.

FAIL-CLOSED: o que depende do Windows entra por Prims injetavel; os
defaults reais so se provam no ensaio Windows v0->v1 (nada no host sem
janela). Unico sentinela gravado: o proprio HALT_SISTEMA do update (ordem
decisão registrada). Nao toca o gate nem o motor.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import subprocess
import tempfile
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

ESTADOS_ABERTOS = ('bought', 'bought_unrecorded')
MARCAS_MOTOR = ('launcher_demo_continuo', 'aceite_1_live_demo')
MARCA_TRAY = 'omni-tray'
SQL_ABERTOS = ("SELECT count(*) FROM order_intents "
               "WHERE state IN ('bought','bought_unrecorded')")
MOTIVO_UPDATE = 'update_in_place'
BORDA_S = 900  # candles M15 (premissa a provar no ensaio)


class HookError(Exception):
    """Falha esperada de hook. Mensagem ASCII, sem dados sensiveis."""


def contratos_abertos_db(db_path):
    """Numero de contratos abertos no ledger (leitura ro). 0 se o banco
    ainda nao existe; None se existe e nao foi possivel ler (fail-closed)."""
    db = Path(db_path).absolute()
    if not db.exists():
        return 0
    if db.is_symlink() or not db.is_file():
        return None
    try:
        with sqlite3.connect(db.as_uri() + '?mode=ro', uri=True,
                             timeout=1.0) as c:
            c.execute('PRAGMA query_only=ON')
            return int(c.execute(SQL_ABERTOS).fetchone()[0])
    except (sqlite3.Error, ValueError, TypeError):
        return None


def _http(metodo, url, timeout=5):
    req = urllib.request.Request(url, method=metodo,
                                 data=b'' if metodo == 'POST' else None)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def _ps_json(comando):
    cp = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
                         '-Command', comando], capture_output=True,
                        timeout=30)
    if cp.returncode != 0:
        raise HookError('powershell_rc_%d' % cp.returncode)
    txt = cp.stdout.decode('utf-8', 'replace').strip()
    if not txt:
        return []
    dados = json.loads(txt)
    return dados if isinstance(dados, list) else [dados]


def processos_do_app_real(install_dir):
    """[(pid, nome, linha_de_comando)] dos processos cujo executavel ou
    linha de comando esta sob install_dir. Windows (CIM)."""
    alvo = str(Path(install_dir)).replace("'", "''")
    cmd = ("Get-CimInstance Win32_Process | Where-Object { "
           "($_.ExecutablePath -and $_.ExecutablePath.StartsWith('%s', "
           "[StringComparison]::OrdinalIgnoreCase)) -or "
           "($_.CommandLine -and $_.CommandLine.IndexOf('%s', "
           "[StringComparison]::OrdinalIgnoreCase) -ge 0) } | "
           "Select-Object ProcessId,Name,CommandLine | "
           "ConvertTo-Json -Compress" % (alvo, alvo))
    out = []
    for d in _ps_json(cmd):
        if int(d['ProcessId']) == os.getpid():
            continue
        out.append((int(d['ProcessId']), str(d.get('Name') or ''),
                    str(d.get('CommandLine') or '')))
    return out


def encerra_processo_real(pid):
    """Encerra UM processo e a arvore dele. So usado fora do motor."""
    subprocess.run(['taskkill.exe', '/PID', str(int(pid)), '/T', '/F'],
                   capture_output=True, timeout=30)


def sobe_bandeja_real(install_dir):
    ps1 = str(Path(install_dir) / 'app' / 'ops' / 'painel' / 'omni-tray.ps1')
    subprocess.Popen(['powershell.exe', '-NoProfile', '-ExecutionPolicy',
                      'Bypass', '-WindowStyle', 'Hidden', '-File', ps1,
                      '-InstallDir', str(install_dir)])


SMOKE_PY = '''import hashlib, importlib.util, os, re, sys
from pathlib import Path
inst = Path(sys.argv[1])
app = inst / 'app'
sys.path.insert(0, str(app))
commit = (inst / 'COMMIT').read_text(encoding='utf-8').strip()
if re.fullmatch(r'[0-9a-f]{40}', commit) is None:
    sys.exit(11)
if not (inst / 'evidence' / 'dry-evidence.json').is_file():
    sys.exit(12)
from scripts.launcher_demo_continuo import _confere_manifesto
if not _confere_manifesto(app, commit):
    sys.exit(13)
import engine.api.painel_readonly_main
s = importlib.util.spec_from_file_location(
    'runner', str(app / 'scripts' / 'aceite_1_live_demo.py'))
m = importlib.util.module_from_spec(s)
s.loader.exec_module(m)
print('SMOKE_OK')
'''


def smoke_real(install_dir):
    py = Path(install_dir) / 'python' / 'python.exe'
    if not py.is_file():
        return False
    with tempfile.TemporaryDirectory(prefix='omni-smoke-') as d:
        f = Path(d) / 'smoke_update.py'
        f.write_text(SMOKE_PY, encoding='utf-8')
        cp = subprocess.run([str(py), '-I', '-B', str(f), str(install_dir)],
                            capture_output=True, timeout=180)
    return cp.returncode == 0 and b'SMOKE_OK' in cp.stdout


@dataclass
class Prims:
    """Tudo que toca o mundo, injetavel. Defaults = Windows real."""
    contratos_db: Callable = contratos_abertos_db
    http: Callable = _http
    processos: Callable = processos_do_app_real
    encerra: Callable = encerra_processo_real
    sobe: Callable = sobe_bandeja_real
    smoke: Callable = smoke_real
    sleep: Callable = time.sleep
    agora: Callable = time.time


@dataclass
class Opcoes:
    porta_api: int = 3100
    janela_timeout_s: float = 1800.0
    janela_estavel_checks: int = 2
    poll_s: float = 5.0
    margem_borda_s: float = 150.0
    motor_timeout_s: float = 600.0
    pos_timeout_s: float = 60.0


def _api(prims, op, caminho, metodo='GET'):
    url = 'http://127.0.0.1:%d%s' % (op.porta_api, caminho)
    st, corpo = prims.http(metodo, url)
    return st, corpo


def _exposicao_api(prims, op):
    """True=ha contrato, False=nao ha, None=nao deu para provar."""
    try:
        st, corpo = _api(prims, op, '/api/forex/relay/status')
        d = json.loads(corpo.decode('utf-8'))
    except Exception:
        return None
    if st != 200 or type(d) is not dict or 'contrato_aberto' not in d:
        return None
    return bool(d['contrato_aberto'])


def _sem_exposicao(prims, op, db_path):
    """Banco E API devem provar zero. Qualquer duvida = False."""
    return (prims.contratos_db(db_path) == 0
            and _exposicao_api(prims, op) is False)


def _eh_motor(linha):
    return any(m in linha for m in MARCAS_MOTOR)


class Hooks:
    def __init__(self, work_root, db_path, *, prims=None, opcoes=None,
                 log=print):
        self.work = Path(work_root)
        self.db = str(db_path)
        self.p = prims or Prims()
        self.op = opcoes or Opcoes()
        self.log = log
        self.criei_halt = False  # fui eu quem gravou o HALT_SISTEMA
        self.nonce = None

    def _segundos_ate_borda(self):
        return BORDA_S - (int(self.p.agora()) % BORDA_S)

    def _espera_janela(self):
        fim = self.p.agora() + self.op.janela_timeout_s
        ok_seguidos = 0
        while True:
            livre = (self._segundos_ate_borda() >= self.op.margem_borda_s
                     and _sem_exposicao(self.p, self.op, self.db))
            ok_seguidos = ok_seguidos + 1 if livre else 0
            if ok_seguidos >= self.op.janela_estavel_checks:
                return
            if self.p.agora() >= fim:
                raise HookError('janela_sem_contrato_nao_veio')
            self.p.sleep(self.op.poll_s)

    def _grava_halt(self):
        """Cria HALT_SISTEMA proprio (O_EXCL: nunca sobrescreve um halt
        existente). Retorna True se fui eu quem criou."""
        alvo = self.work / 'HALT_SISTEMA'
        self.work.mkdir(parents=True, exist_ok=True)
        self.nonce = secrets.token_hex(8)
        corpo = json.dumps({'motivo': MOTIVO_UPDATE, 'nonce': self.nonce,
                            'ts': int(self.p.agora())}, sort_keys=True)
        try:
            fd = os.open(str(alvo), os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except FileExistsError:
            self.nonce = None
            return False
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(corpo)
        return True

    def _remove_halt_proprio(self):
        """Remove HALT_SISTEMA SO se for o meu (motivo + nonce)."""
        alvo = self.work / 'HALT_SISTEMA'
        if not self.criei_halt or not self.nonce:
            return
        try:
            d = json.loads(alvo.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if (type(d) is dict and d.get('motivo') == MOTIVO_UPDATE
                and d.get('nonce') == self.nonce):
            alvo.unlink()
            self.criei_halt = False

    def parar(self, install_dir):
        op, p = self.op, self.p
        self._espera_janela()
        # STOP_DONO ativo ou halt alheio: o motor ja esta parado, nao toco
        self.criei_halt = self._grava_halt()
        fim = p.agora() + op.motor_timeout_s
        while any(_eh_motor(c) for _pid, _n, c in p.processos(install_dir)):
            if p.agora() >= fim:
                raise HookError('motor_nao_saiu_no_tempo')
            p.sleep(op.poll_s)
        if not _sem_exposicao(p, op, self.db):
            raise HookError('exposicao_apos_parada')
        # tray primeiro (nao respawna), depois o resto do app
        for pid, _n, c in p.processos(install_dir):
            if MARCA_TRAY in c:
                p.encerra(pid)
        fim = p.agora() + op.pos_timeout_s
        while True:
            restantes = p.processos(install_dir)
            if not restantes:
                return
            if any(_eh_motor(c) for _pid, _n, c in restantes):
                raise HookError('motor_voltou')
            for pid, _n, _c in restantes:
                p.encerra(pid)
            if p.agora() >= fim:
                raise HookError('processos_seguram_app')
            p.sleep(op.poll_s)

    def iniciar(self, install_dir):
        # so o meu sentinela sai; STOP_DONO fica como estava (se ativo, o
        # launcher honra e o motor NAO opera sozinho)
        self._remove_halt_proprio()
        self.p.sobe(install_dir)

    def smoke(self, install_dir):
        return bool(self.p.smoke(install_dir))

    def registra_atualizado(self, versao, commit):
        """Aviso para o painel: work\\update-status.json (o painel ainda
        nao le; exibir 'Atualizado para vX' e mudanca de codigo futura)."""
        self.work.mkdir(parents=True, exist_ok=True)
        (self.work / 'update-status.json').write_text(json.dumps({
            'status': 'atualizado', 'versao': versao, 'commit': commit,
            'ts': int(self.p.agora())}, sort_keys=True), encoding='utf-8')


def cria_hooks(install_dir, **kw):
    inst = Path(install_dir)
    h = Hooks(inst / 'work', inst / 'data' / 'omni.db', **kw)
    return {'parar': h.parar, 'iniciar': h.iniciar, 'smoke': h.smoke,
            'objeto': h}
