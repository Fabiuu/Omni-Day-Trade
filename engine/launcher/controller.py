"""Controle do launcher: lógica pura e testável, sem GUI e sem rede.

Regras (dono): início manual, NUNCA com o Windows (nenhum código de registro,
Startup ou tarefa agendada aqui); ao fechar a janela (X) o app continua na
bandeja; só 'Sair' encerra, de forma limpa; no máximo metade do PC.
Somente DEMO: ambiente 'real' é bloqueado antes de qualquer coisa.

CONTRATO do retorno de quit() (Dev A): o bool diz apenas "NADA VIVO ficou
para trás" (terminou) - NUNCA "limpo". Limpeza é SÓ clean_exit (False trava
rc5 no entrypoint), inclusive quando quit() devolve True.

Status sinalizados via on_status(status, state=..., error_class=...):
'running' (start), 'stopping' (quit pedido), 'failed_pending' (teto do
quit estourado com recurso VIVO; trava MANTIDA), 'failed' (morte espontânea
do worker, error_class preenchido), 'stopped' (nada vivo; clean_exit diz
se foi limpo). O callback NÃO deve levantar exceção: ela propagaria para
a thread chamadora (visível, nunca mascarada).
"""
from __future__ import annotations

import os
import threading

from engine.ops.demo_guard import assert_demo_environment

STOP_TIMEOUT_S = 10.0
TICK_S = 1.0


class AlreadyRunning(RuntimeError):
    """Já existe outra instância do Omni Day Trade neste PC."""


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from engine.launcher.win_api import kernel32
        k32 = kernel32()
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()  # wintypes.DWORD e c_ulong no Windows
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class SingleInstance:
    """Trava por arquivo PID dentro da pasta de dados do app (nunca fora dela)."""

    def __init__(self, path, *, alive=_pid_alive, pid=None):
        self.path = str(path)
        self._alive = alive
        self._pid = os.getpid() if pid is None else pid
        self.held = False

    def acquire(self):
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                if self._stale():
                    try:
                        os.remove(self.path)
                    except FileNotFoundError:
                        pass
                    continue
                raise AlreadyRunning() from None
            with os.fdopen(fd, "w") as f:
                f.write(str(self._pid))
            self.held = True
            return self
        raise AlreadyRunning()

    def _stale(self):
        try:
            with open(self.path) as f:
                pid = int(f.read().strip() or 0)
        except (OSError, ValueError):
            return True
        return not self._alive(pid)

    def release(self):
        if self.held:
            self.held = False
            try:
                os.remove(self.path)
            except FileNotFoundError:
                pass

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()
        return False


class Launcher:
    """Estados: stopped -> running -> stopping -> stopped; running -> failed
    (morte espontânea); failed -> stopped (quit conclui). 'failed_pending' é
    STATUS de um 'stopping' que estourou o teto com recurso vivo (trava mantida).

    work(stop_event) é injetado (o motor); deve voltar logo após stop_event.set().
    Fechar a janela só esconde (window_visible=False); o worker segue.
    """

    def __init__(self, work, lock_path, *, environment="demo",
                 stop_timeout=STOP_TIMEOUT_S, on_visibility=None,
                 on_status=None, low_priority=None):
        self.environment = assert_demo_environment(environment)
        self._work = work
        self._lock = SingleInstance(lock_path)
        self._stop = threading.Event()
        self._thread = None
        self._timeout = stop_timeout
        self._on_visibility = on_visibility
        self._on_status = on_status
        self._low_priority = low_priority
        self.state = "stopped"
        self.window_visible = True
        self.tray_ok = False  # só True depois que o ícone existir de verdade
        self.ui_status_failed = False  # True se um aviso NÃO chegou à UI
        self.error_class = ""
        self.clean_exit = None

    def start(self):
        # Reinício BLOQUEADO enquanto houver QUALQUER recurso vivo (worker
        # ou trava) - mesmo num 'stopped' recente cuja thread ainda morre.
        if self.state != "stopped" or self.worker_alive or self._lock.held:
            raise RuntimeError(
                f"reinicio bloqueado: estado={self.state} "
                f"worker_vivo={self.worker_alive} trava={self._lock.held}")
        self._lock.acquire()
        self._stop.clear()
        self.error_class = ""
        self.clean_exit = None
        self.state = "running"
        # 'running' ANTES de liberar o worker: uma morte imediata emite
        # 'failed' DEPOIS de 'running' (nunca o contrário - negativo
        # status_order do Dev A: buffer guardava 'running' e escondia a morte).
        self._status("running")
        try:
            t = threading.Thread(target=self._run, name="omni-worker", daemon=True)
            t.start()
        except Exception as exc:
            # Falha ao CRIAR/INICIAR a thread: trava liberada + 'failed'
            # (nunca fica 'running' fantasma), e o erro sobe visível.
            self.error_class = type(exc).__name__
            self.clean_exit = False
            self.state = "failed"
            self._lock.release()
            self._status("failed")
            raise
        self._thread = t

    def _run(self):
        try:
            if self._low_priority:
                self._low_priority()
            self._work(self._stop)
        except Exception as exc:  # sem mensagem: pode vazar dado
            self.error_class = type(exc).__name__
        else:
            if self.state == "running":
                # worker VOLTOU sem ninguém pedir parada: encerramento
                # anômalo, classificado (nunca silencioso).
                self.error_class = "WorkerReturned"
        if self.state == "running" and self.error_class:
            # MORTE ESPONTÂNEA do worker: estado terminal 'failed' (NUNCA
            # 'stopped' - senão tray/loop seguiriam como se estivesse
            # rodando ou encerrado normalmente), trava liberada (nada vivo)
            # e status sinalizado na hora.
            self.clean_exit = False
            self.state = "failed"
            self._lock.release()
            self._status("failed")

    def on_window_close(self):
        """Botão X: esconde SÓ se o ícone da bandeja existe; senão a janela
        continua visível (nunca deixar o programa inacessível). Devolve se escondeu."""
        if not self.tray_ok:
            return False
        self.window_visible = False
        if self._on_visibility:
            self._on_visibility(False)
        return True

    def on_open(self):
        self.window_visible = True
        if self._on_visibility:
            self._on_visibility(True)

    def quit(self):
        """'Sair' da bandeja: para o worker, solta a trava. Idempotente.

        RETORNO (contrato Dev A): True = NADA vivo ficou (terminou) - NUNCA
        quer dizer 'limpo'. False = ainda há recurso VIVO: parada PENDENTE,
        trava MANTIDA, estado 'stopping', status 'failed_pending' sinalizado;
        re-tente quit() (a UI segue acessível). Se a instância não cooperar,
        a orientação assistida (describe_lock_owner + mensagem do entrypoint)
        confere PID/exe/cmdline AO VIVO e orienta o encerramento MANUAL -
        este módulo NUNCA mata processo (PID pode ser reutilizado; o arquivo
        de trava não prova propriedade). Limpeza é SÓ clean_exit: False
        (trava rc5) se houve erro ou timeout de parada, mesmo quando o
        retorno é True.
        """
        if self.state == "stopped":
            t0 = self._thread
            # NUNCA confirmar encerramento com thread viva (regra Dev A).
            return not (t0 is not None and t0.is_alive())
        if self.state == "failed":
            # Morte espontânea já classificada e sem nada vivo: só conclui.
            self.state = "stopped"
            self._status("stopped")
            return True
        self.state = "stopping"
        self._status("stopping")
        self._stop.set()
        t = self._thread
        if t is not None:
            t.join(self._timeout)
        if t is not None and t.is_alive():
            # Timeout com recurso VIVO: rc5 TRAVADO (mesmo se a parada
            # concluir limpa depois, houve parada pendente).
            self.clean_exit = False
            self._status("failed_pending")  # trava MANTIDA; estado 'stopping'
            return False
        if self.error_class:
            self.clean_exit = False
        elif self.clean_exit is None:
            self.clean_exit = True
        self._lock.release()
        self.state = "stopped"
        self._status("stopped")
        return True

    def _status(self, status):
        cb = self._on_status
        if cb is not None:
            cb(status, state=self.state, error_class=self.error_class)

    @property
    def worker_alive(self):
        return self._thread is not None and self._thread.is_alive()


def read_lock_pid(lock_path, *, alive=_pid_alive):
    """PID EXATO gravado na trava, ou None se não há trava viva."""
    try:
        with open(str(lock_path)) as f:
            pid = int(f.read().strip() or 0)
    except (OSError, ValueError):
        return None
    return pid if alive(pid) else None


def _describe_process(pid):
    """(exe, cmdline) do PID, AO VIVO. (None, None) quando a plataforma não
    permite conferir - nesse caso NADA se afirma sobre o dono do PID."""
    if os.name != "nt":
        try:
            exe = os.readlink(f"/proc/{pid}/exe")
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmdline = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
            return exe, cmdline or None
        except OSError:
            return None, None
    import subprocess
    try:
        r = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW)
        exe = r.stdout.split('","')[0].strip('"') if '","' in r.stdout else None
    except (OSError, subprocess.SubprocessError):
        exe = None
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}')"
             ".CommandLine"],
            capture_output=True, text=True, timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW)
        cmdline = r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        cmdline = None
    return exe, cmdline


def describe_lock_owner(lock_path, *, alive=_pid_alive, describe=None):
    """Quem detém a trava, conferido AO VIVO: {pid, exe, cmdline}.

    SÓ DESCREVE, para orientação humana: NUNCA encerra processo. Um PID
    pode ser REUTILIZADO por outro programa (o arquivo de trava não prova
    propriedade); por isso exe/cmdline vão juntos e cabe ao USUÁRIO
    confirmar que batem com o Omni Day Trade antes de qualquer encerramento
    manual. exe/cmdline None = não conferível nesta plataforma. Retorno
    None = não há instância viva na trava.
    """
    pid = read_lock_pid(lock_path, alive=alive)
    if pid is None:
        return None
    if describe is None:
        describe = _describe_process
    exe, cmdline = describe(pid)
    return {"pid": pid, "exe": exe, "cmdline": cmdline}
