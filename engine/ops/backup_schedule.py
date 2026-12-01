"""Agendamento DIÁRIO do backup (decisão registrada FORA do repo).

Marca de "último diário feito" validada com rigor (data real YYYY-MM-DD,
nunca no futuro: marca adiante/corrompida = fail-closed ValueError, NUNCA
pula backup em silêncio). Escrita 0600 atômica com tmp ÚNICO O_EXCL e
recusa de symlink. Slot de execução sob lock de arquivo (filelock): dois
runners no mesmo dia não disparam dois backups.

RETENÇÃO: este módulo NÃO apaga backup antigo — a poda (30 dias, decisão
registrada FORA do repo) mora em backup_retention.py, com testes.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from engine.ops.filelock import file_lock
from engine.ops.linkguard import is_link

MARKER_VERSION = 1
_DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_HOUR_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}")
# Unidade da marca: "day" (legado, padrao) ou "hour" (backup horario, dono
# 30/11; marca em arquivo SEPARADO, a diaria nao e tocada).
_FMT = {"day": "%Y-%m-%d", "hour": "%Y-%m-%dT%H"}


def _day(now: int, unit: str = "day") -> str:
    return time.strftime(_FMT[unit], time.gmtime(now))


def _validate_day(day, today: str, unit: str = "day") -> str:
    """Data estrita e real, nunca no futuro. Qualquer desvio = corrompida."""
    rx = _HOUR_RE if unit == "hour" else _DAY_RE
    if (type(day) is not str or not rx.fullmatch(day)):
        raise ValueError("marca diária corrompida: resolver manualmente")
    try:
        datetime.strptime(day, _FMT[unit]).replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError("marca diária corrompida: resolver manualmente")
    if day > today:
        raise ValueError("marca diária no futuro: resolver manualmente")
    return day


def _read_marker(path: Path, today: str, unit: str = "day") -> str | None:
    if is_link(path):
        raise ValueError("marca diária não pode ser symlink")
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise ValueError("marca diária corrompida: resolver manualmente")
    if not isinstance(data, dict) or data.get("version") != MARKER_VERSION:
        raise ValueError("marca diária corrompida: resolver manualmente")
    return _validate_day(data.get("day"), today, unit)


def due_for_daily(marker_path, *, now: int, unit: str = "day") -> bool:
    """True se o backup diário de hoje (UTC) ainda não foi feito."""
    if type(now) is not int or now < 0:
        raise ValueError("clock inteiro UTC obrigatório")
    last = _read_marker(Path(marker_path), _day(now, unit), unit)
    return last is None or last < _day(now, unit)


def mark_done(marker_path, *, now: int, unit: str = "day") -> None:
    """Grava a marca do dia: 0600, tmp ÚNICO O_EXCL + fsync + replace."""
    if type(now) is not int or now < 0:
        raise ValueError("clock inteiro UTC obrigatório")
    path = Path(marker_path)
    if is_link(path):
        raise ValueError("marca diária não pode ser symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(
        f"{path.name}.tmp-{os.getpid()}-{threading.get_ident()}")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"version": MARKER_VERSION, "day": _day(now, unit)}))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class daily_slot:
    """Context manager: segura o lock do marcador durante TODA a janela
    (checar -> rodar backup -> marcar). Dois runners no mesmo dia: o segundo
    espera o primeiro terminar e vê a marca feita — um backup por dia."""

    def __init__(self, marker_path, *, now: int, unit: str = "day"):
        self.marker = Path(marker_path)
        self.now = now
        self.unit = unit
        self._lock = file_lock(self.marker.with_name(self.marker.name + ".lock"))
        self.due = False

    def __enter__(self):
        self.marker.parent.mkdir(parents=True, exist_ok=True)
        self._lock.__enter__()
        try:
            self.due = due_for_daily(self.marker, now=self.now, unit=self.unit)
        except BaseException:
            self._lock.__exit__(None, None, None)
            raise
        return self

    def done(self) -> None:
        mark_done(self.marker, now=self.now, unit=self.unit)

    def __exit__(self, *exc):
        return self._lock.__exit__(*exc)


# Intencao duravel do backup diario (migrada do backup_runner, o dono 28/11):
# gravada ANTES de rodar o backup; so sai quando o resultado e conhecido.
# Enquanto existir, o diario nao roda (estado incerto, fail-closed).
ATTEMPT_SUFFIX = ".attempt"


def attempt_path(marker_path) -> Path:
    return Path(str(marker_path) + ATTEMPT_SUFFIX)


def pending_attempt(marker_path) -> bool:
    return attempt_path(marker_path).exists()


def _proc_token_windows(pid: int):
    """OpenProcess + GetExitCodeProcess + GetProcessTimes via ctypes (sem
    dependencia nova). Inexistente (ERROR_INVALID_PARAMETER) ou terminado =>
    None. Sem permissao (ERROR_ACCESS_DENIED) => existe, token ""."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k32.GetProcessTimes.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return "" if ctypes.get_last_error() == 5 else None
    try:
        code = wintypes.DWORD()
        if k32.GetExitCodeProcess(h, ctypes.byref(code)) and code.value != 259:
            return None  # ja terminou (259 = STILL_ACTIVE)
        c, e, kt, ut = (wintypes.FILETIME() for _ in range(4))
        if k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e),
                               ctypes.byref(kt), ctypes.byref(ut)):
            return str((c.dwHighDateTime << 32) | c.dwLowDateTime)
        return ""
    finally:
        k32.CloseHandle(h)


def proc_token(pid: int):
    """Marca do INICIO do processo (distingue reuso de PID depois de queda ou
    reinicio da maquina). None = processo nao existe. "" = existe mas nao deu
    para ler o inicio (so conta como vivo). Linux: /proc; Windows: API
    OpenProcess/GetProcessTimes (so o Driver prova no Windows)."""
    if type(pid) is not int or pid <= 0:
        return None
    if os.name == "nt":
        return _proc_token_windows(pid)
    try:
        txt = Path("/proc/%d/stat" % pid).read_text()
        # o campo 2 (comm) pode ter espacos/parenteses: corta no ultimo ')'
        campos = txt[txt.rindex(")") + 2:].split()
        if campos[0] == "Z":
            return None  # zumbi: ja terminou
        return campos[19]  # starttime (campo 22 do stat)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, IndexError):
        try:
            os.kill(pid, 0)
            return ""
        except ProcessLookupError:
            return None
        except OSError:
            return ""


def record_attempt(marker_path, *, now: int | None = None) -> None:
    """Grava a intencao com PID, horario e inicio do processo (O_EXCL + fsync
    + fsync do diretorio). Levanta se nao der: o backup NAO deve rodar sem a
    intencao registrada."""
    from engine.ops.backup_durable import durable_write_exclusive
    a = attempt_path(marker_path)
    a.parent.mkdir(parents=True, exist_ok=True)
    pid = os.getpid()
    dados = {"v": 2, "pid": pid, "ts": int(time.time() if now is None else now),
             "proc": proc_token(pid) or ""}
    durable_write_exclusive(a, json.dumps(dados, sort_keys=True).encode())


def attempt_state(marker_path) -> str:
    """'none' | 'alive' (dono ainda vivo: recusar) | 'dead' (dono morto, ou
    intencao ilegivel/antiga sem PID: o backup nao estava rodando)."""
    a = attempt_path(marker_path)
    try:
        raw = a.read_bytes()
    except FileNotFoundError:
        return "none"
    try:
        d = json.loads(raw.decode("utf-8"))
        pid, tok = d["pid"], d.get("proc", "")
        if type(pid) is not int or type(tok) is not str:
            raise ValueError
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return "dead"
    atual = proc_token(pid)
    if atual is None:
        return "dead"
    if tok and atual and tok != atual:
        return "dead"  # PID reaproveitado por outro processo
    return "alive"


def resolve_attempt(marker_path, *, now: int) -> str:
    """Chamar sob o daily_slot. 'none' | 'alive' | 'interrupted'. Dono morto:
    PRESERVA o registro (renomeia para .interrompido-<ts>, nunca apaga),
    anota um evento em <marcador>.eventos.jsonl e libera o backup novo."""
    st = attempt_state(marker_path)
    if st != "dead":
        return st
    a = attempt_path(marker_path)
    try:
        antigo = a.read_text(encoding="utf-8", errors="replace")[:300]
    except OSError:
        antigo = ""
    alvo = Path(str(a) + ".interrompido-%d" % int(now))
    n = 0
    while alvo.exists():
        n += 1
        alvo = Path(str(a) + ".interrompido-%d-%d" % (int(now), n))
    a.rename(alvo)
    from engine.ops.backup_durable import _sync_dir
    try:
        _sync_dir(a.parent)
    except Exception:
        pass
    ev = {"ts": int(now), "evento": "BACKUP_INTERROMPIDO", "arquivo": alvo.name,
          "intencao": antigo}
    ev_path = Path(str(marker_path) + ".eventos.jsonl")
    with open(ev_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(ev, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return "interrupted"


def drop_attempt(marker_path) -> str:
    """"cleared", "cleared_unsynced" (unlink feito, fsync do diretorio falhou)
    ou "left" (nao removida)."""
    from engine.ops.backup_durable import _sync_dir
    a = attempt_path(marker_path)
    try:
        a.unlink()
    except FileNotFoundError:
        return "cleared"
    except Exception:
        return "left"
    try:
        _sync_dir(a.parent)
    except Exception:
        return "cleared_unsynced"
    return "cleared"
