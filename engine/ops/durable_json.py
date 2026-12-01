"""Escrita durável de um arquivo pequeno de estado/saída (JSON ou texto).

Protocolo por escritor: lock do arquivo (.<nome>.lock) -> limpa só temporários
de nome EXATO deste protocolo (.<nome>.<12hex>.djtmp) -> tmp único O_EXCL 0600
-> write+flush+fsync -> os.replace -> fsync do diretório.
- Falha antes do replace: o destino antigo fica intacto e o tmp é removido.
- Falha só no fsync do diretório (depois do replace): DurabilityUnknown; o novo
  conteúdo ESTÁ no lugar, mas pode não sobreviver a queda do SO.
- Nunca usa nome de tmp derivado do destino por troca de sufixo (o antigo
  with_suffix('.tmp') colidia com saída terminada em .tmp).
Provas: término de processo; não prova queda de energia. Windows: não testado
(fsync de diretório é ignorado lá)."""
from __future__ import annotations

import logging
import os
import re
import secrets
import time
from pathlib import Path

from engine.ops.filelock import file_lock
from engine.ops.linkguard import is_link

try:
    import fcntl
except ImportError:          # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None

TMP_SUFFIX = ".djtmp"


class DurabilityUnknown(OSError):
    """Substituído, mas o fsync do diretório falhou."""

    replaced = True


class StatusOwnerBusy(RuntimeError):
    """Outro processo/instância já é o dono deste arquivo de status."""


def lock_for(path):
    """Lock de seção crítica do arquivo (o mesmo usado por write_text_durable).
    Reentrante na mesma thread: dá para fazer ler-modificar-gravar sob ele."""
    path = Path(path)
    return file_lock(path.parent / f".{path.name}.lock")


class OwnerLease:
    """Posse EXCLUSIVA e não bloqueante, de longa duração, de um arquivo de
    status (arquivo .<nome>.owner): no máximo um dono vivo por status. O SO
    libera se o processo morre. acquire() levanta StatusOwnerBusy."""

    def __init__(self, path):
        path = Path(path)
        self.path = path.parent / f".{path.name}.owner"
        self.fd = None

    def acquire(self):
        if self.fd is not None:
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif msvcrt is not None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                raise StatusOwnerBusy("lock_unavailable")
        except OSError:
            os.close(fd)
            raise StatusOwnerBusy("status_owner_busy") from None
        except StatusOwnerBusy:
            os.close(fd)
            raise
        self.fd = fd
        return self

    def release(self):
        fd, self.fd = self.fd, None
        if fd is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
            elif msvcrt is not None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        finally:
            os.close(fd)

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()
        return False

    def __del__(self):
        try:
            self.release()
        except Exception:
            pass


def _tmp_re(name: str):
    return re.compile(r"^\." + re.escape(name) + r"\.[0-9a-f]{12}"
                      + re.escape(TMP_SUFFIX) + r"$")


def _sync_dir(directory: Path) -> None:
    if os.name == "nt":
        return
    fd = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def clean_orphans(path) -> list[str]:
    """Remove só temporários de nome exato deste destino. Chamar sob o lock."""
    path = Path(path)
    rx = _tmp_re(path.name)
    removed = []
    for p in path.parent.iterdir():
        if rx.match(p.name) and p.is_file() and not is_link(p):
            try:
                p.unlink()
                removed.append(p.name)
            except OSError:
                pass
    return removed


_RETRY_STATS = {"retries": 0, "esgotados": 0, "ultimo_ts": None, "ultimo_destino": None}
_RETRY_LOG = logging.getLogger("omni.durable_json")


def retry_stats() -> dict:
    """Copia dos contadores de retry (painel de saude etapa 2 le daqui)."""
    return dict(_RETRY_STATS)


def _replace_com_retry(src, dst, *, nt=None, sleep=None, tentativas=6):
    """os.replace; no Windows o destino aberto por outro leitor (antivirus,
    indexador, painel) da PermissionError transitorio: tenta de novo
    (ate `tentativas`, 20ms crescente) e so entao propaga. POSIX: 1 chamada."""
    import time as _t
    if nt is None:
        nt = os.name == "nt"
    if sleep is None:
        sleep = _t.sleep
    for i in range(tentativas if nt else 1):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if not nt:
                raise
            _RETRY_STATS["ultimo_ts"] = time.time()
            _RETRY_STATS["ultimo_destino"] = os.path.basename(str(dst))
            if i == tentativas - 1:
                _RETRY_STATS["esgotados"] += 1
                _RETRY_LOG.warning("os.replace travado, retries esgotados: %s", os.path.basename(str(dst)))
                raise
            _RETRY_STATS["retries"] += 1
            _RETRY_LOG.info("os.replace travado, retry %d: %s", i + 1, os.path.basename(str(dst)))
            sleep(0.02 * (i + 1))


def read_text_com_retry(path, *, nt=None, sleep=None, tentativas=6, encoding=None):
    """Path.read_text; no Windows, ler enquanto outro processo/thread faz
    os.replace no mesmo arquivo da PermissionError transitorio: tenta de novo
    (ate `tentativas`, 20ms crescente, mesmo contador/log do replace) e so
    entao propaga. Outros erros (arquivo ausente etc.) propagam na hora.
    POSIX: 1 leitura."""
    import time as _t
    if nt is None:
        nt = os.name == "nt"
    if sleep is None:
        sleep = _t.sleep
    for i in range(tentativas if nt else 1):
        try:
            return Path(path).read_text(encoding=encoding)
        except PermissionError:
            if not nt:
                raise
            _RETRY_STATS["ultimo_ts"] = time.time()
            _RETRY_STATS["ultimo_destino"] = os.path.basename(str(path))
            if i == tentativas - 1:
                _RETRY_STATS["esgotados"] += 1
                _RETRY_LOG.warning("leitura travada, retries esgotados: %s", os.path.basename(str(path)))
                raise
            _RETRY_STATS["retries"] += 1
            _RETRY_LOG.info("leitura travada, retry %d: %s", i + 1, os.path.basename(str(path)))
            sleep(0.02 * (i + 1))


def write_text_durable(path, text: str) -> None:
    write_bytes_durable(path, text.encode("utf-8"))


def write_bytes_durable(path, data: bytes, mode: int = 0o600) -> None:
    path = Path(path)
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    with lock_for(path):
        clean_orphans(path)
        tmp = parent / f".{path.name}.{secrets.token_hex(6)}{TMP_SUFFIX}"
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            _replace_com_retry(str(tmp), str(path))
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        try:
            _sync_dir(parent)
        except OSError as exc:
            raise DurabilityUnknown(
                "substituído, fsync do diretório falhou") from exc


def unlink_durable(path) -> bool:
    """Remove (sob o lock do arquivo) e sincroniza o diretório. False se não
    existia ou é symlink. DurabilityUnknown se removeu mas o fsync falhou."""
    path = Path(path)
    with lock_for(path):
        if not path.exists() or is_link(path):
            return False
        path.unlink()
        try:
            _sync_dir(path.parent)
        except OSError as exc:
            raise DurabilityUnknown(
                "removido, fsync do diretório falhou") from exc
        return True
