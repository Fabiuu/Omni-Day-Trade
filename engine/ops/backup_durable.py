"""Publicação de backup com término abrupto de processo em mente (frente F,
P4, rev. 2). Módulo puro, só stdlib, sem rede. ESCOPO: só o backup
criptografado de engine/ops/backup.py. Outros escritores (ex.: backup online
em texto claro do P4) NÃO são cobertos aqui.

O que é provado pelos testes: um processo que morre (os._exit) em qualquer
ponto não deixa arquivo parcial com nome final. O que NÃO é provado: perda de
energia ou queda do SO; fdatasync/fsync de diretório são pedidos ao SO, mas
a durabilidade real depende do disco e do sistema de arquivos e não foi
testada (nem em Windows/NTFS).

Protocolo:
1. escreve num temporário `.<nome>.<12 hex>.part` no mesmo diretório (O_EXCL,
   0600), flush + fdatasync (fsync se não houver);
2. publica com os.link (falha se o destino existe: nunca sobrescreve);
3. o par é publicado .enc e DEPOIS .manifest.json: o manifesto é o marcador de
   commit. Regra central: NUNCA apagar o .enc se o manifesto existe ou se o
   estado do manifesto é desconhecido;
4. escritor e recuperação usam um lease de arquivo (lock exclusivo não
   bloqueante, liberado pelo SO quando o processo morre). Quem obtém o lease
   sabe que nenhum escritor vivo existe; idade de arquivo não é usada."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
from contextlib import contextmanager
from pathlib import Path
from engine.ops.linkguard import is_link

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
if os.name == "nt":
    import msvcrt
else:
    msvcrt = None

LEASE_NAME = ".backup.lock"
PART_SUFFIX = ".part"
_ENC_RE = re.compile(r"^backup-(\d+)\.enc$")
# nomes EXATOS do protocolo; qualquer outro .part é de terceiros e fica.
_PART_RE = re.compile(
    r"^\.backup-\d+\.(?:enc|manifest\.json)\.[0-9a-f]{12}\.part$")
_USER_RE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")


class WriterBusy(RuntimeError):
    """Outro processo detém o lease de escrita."""


class DurabilityUnknown(OSError):
    """O arquivo FOI publicado (link feito) mas a sincronização falhou:
    estado de persistência desconhecido. Nunca tratar como não publicado."""

    published = True


class PairStateUnknown(RuntimeError):
    """O par .enc/manifesto pode estar publicado. Nada foi apagado."""


@contextmanager
def writer_lease(out_dir):
    """Lease exclusivo e não bloqueante da pasta. Levanta WriterBusy."""
    lock = Path(out_dir) / LEASE_NAME
    fd = os.open(str(lock), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif msvcrt is not None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                raise WriterBusy("lock_unavailable")
        except OSError:
            raise WriterBusy("writer_busy")
        try:
            yield
        finally:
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


def _sync_fd(fd: int) -> None:
    getattr(os, "fdatasync", os.fsync)(fd)


def _open_for_sync(path) -> int:
    """fd para fsync do conteudo. No Windows fsync exige fd gravavel (O_RDONLY
    da EBADF); no POSIX segue O_RDONLY. Nao altera o arquivo."""
    if os.name == "nt":
        return os.open(str(path), os.O_RDWR | getattr(os, "O_BINARY", 0))
    return os.open(str(path), os.O_RDONLY)


def _sync_dir(directory: Path) -> None:
    if os.name == "nt":      # Windows não permite fsync de diretório
        return
    fd = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def durable_write_exclusive(path, data: bytes) -> None:
    """Cria `path` com `data`, sem sobrescrever. Falha ANTES do link: nada
    publicado, o .part é removido. Falha DEPOIS do link: DurabilityUnknown
    (publicado, persistência incerta)."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(6)}{PART_SUFFIX}")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    linked = False
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            _sync_fd(fh.fileno())
        os.link(str(tmp), str(path))     # FileExistsError se já existe
        linked = True
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    try:
        _sync_dir(path.parent)
    except OSError as exc:
        raise DurabilityUnknown(
            "publicado, sincronização do diretório falhou") from exc
    assert linked


def publish_pair(enc_path, enc_bytes: bytes, man_path, man_bytes: bytes) -> None:
    """.enc, depois manifesto (commit). Reconcilia sem rollback cego:
    - falha do .enc antes de publicar: nada a limpar;
    - .enc publicado e manifesto NÃO publicado e comprovadamente ausente:
      remove o .enc (sem marcador não há backup);
    - manifesto publicado ou estado desconhecido: não apaga nada e levanta
      PairStateUnknown para o operador/recuperação decidir."""
    enc_path, man_path = Path(enc_path), Path(man_path)
    try:
        durable_write_exclusive(enc_path, enc_bytes)
    except DurabilityUnknown as exc:
        raise PairStateUnknown("enc publicado, persistência incerta; "
                               "manifesto não escrito") from exc
    try:
        durable_write_exclusive(man_path, man_bytes)
    except DurabilityUnknown as exc:
        raise PairStateUnknown("manifesto publicado, persistência incerta; "
                               "nada apagado") from exc
    except BaseException:
        try:
            marker = man_path.exists()
        except OSError:
            marker = True             # não deu para provar ausência
        if not marker:
            try:
                enc_path.unlink()
            except OSError:
                pass
        raise


def recover_orphans(out_dir, *, remove_uncommitted_enc: bool = False) -> dict:
    """Após reinício. Exige o lease (nenhum escritor vivo). Se ocupado,
    não faz nada. Remove só `.part` com nome EXATO do protocolo. Um .enc sem
    manifesto só é removido com remove_uncommitted_enc=True (sem marcador de
    commit ele nunca foi um backup). Par com manifesto divergente NUNCA é
    apagado: entra em `corrupt`."""
    out = Path(out_dir)
    rep = _new_report()
    if not out.is_dir():
        return rep
    try:
        with writer_lease(out):
            _recover_locked(out, rep, remove_uncommitted_enc)
    except WriterBusy:
        rep["skipped"] = "writer_busy"
    return rep


def recover_locked(out: Path, remove_enc: bool = False) -> dict:
    """Recuperação com o lease JÁ em mãos do chamador."""
    rep = _new_report()
    _recover_locked(Path(out), rep, remove_enc)
    return rep


def _new_report() -> dict:
    return {"removed_part": [], "removed_orphan_enc": [], "corrupt": [],
            "uncommitted_enc": [], "skipped": None}


def _recover_locked(out: Path, rep: dict, remove_enc: bool) -> None:
    try:
        _recover_scan(out, rep, remove_enc)
    finally:
        if rep["removed_part"] or rep["removed_orphan_enc"]:
            try:
                _sync_dir(out)
            except OSError:
                rep["sync_dir_failed"] = True   # remoção feita, persistência incerta


def _recover_scan(out: Path, rep: dict, remove_enc: bool) -> None:
    for p in sorted(out.iterdir()):
        if is_link(p) or not p.is_file():
            continue
        if _PART_RE.match(p.name):
            p.unlink()
            rep["removed_part"].append(p.name)
            continue
        m = _ENC_RE.match(p.name)
        if not m:
            continue
        man = out / f"backup-{m.group(1)}.manifest.json"
        if not man.exists():
            if remove_enc:
                p.unlink()
                rep["removed_orphan_enc"].append(p.name)
            else:
                rep["uncommitted_enc"].append(p.name)
            continue
        try:
            ext = json.loads(man.read_text(encoding="utf-8"))
            ok = (ext["file"] == p.name and ext["bytes_enc"] == p.stat().st_size
                  and ext["sha256_enc"] == hashlib.sha256(p.read_bytes()).hexdigest())
        except (OSError, ValueError, KeyError, TypeError):
            ok = False
        if not ok:
            rep["corrupt"].append(p.name)


def publish_file_with_marker(tmp, final, marker_path, marker_bytes: bytes) -> bool:
    """Para arquivos já escritos por terceiros (ex.: sqlite backup API) num
    temporário: sync do conteúdo, publica `final` por link (sem overwrite),
    depois o marcador (manifesto). Mesma regra de reconciliação do
    publish_pair: o payload só é removido se o marcador comprovadamente não
    existe e a falha foi antes de publicá-lo; estado desconhecido levanta
    PairStateUnknown e não apaga nada. Devolve False (e remove o tmp) se
    `final` já existia: nesse caso o marcador NÃO é escrito."""
    tmp, final, marker_path = Path(tmp), Path(final), Path(marker_path)
    fd = _open_for_sync(tmp)
    try:
        _sync_fd(fd)
    finally:
        os.close(fd)
    try:
        os.link(str(tmp), str(final))
    except FileExistsError:
        tmp.unlink()
        return False
    try:
        tmp.unlink()
    except OSError:
        pass
    try:
        _sync_dir(final.parent)
    except OSError as exc:
        raise PairStateUnknown("payload publicado, persistência incerta; "
                               "marcador não escrito") from exc
    try:
        durable_write_exclusive(marker_path, marker_bytes)
    except DurabilityUnknown as exc:
        raise PairStateUnknown("marcador publicado, persistência incerta; "
                               "nada apagado") from exc
    except BaseException:
        try:
            present = marker_path.exists()
        except OSError:
            present = True
        if not present:
            try:
                final.unlink()
            except OSError:
                pass
        raise
    return True


def publish_file_exclusive(tmp, final) -> bool:
    """Sem marcador (ex.: arquivo mensal nomeado pelo hash). sync, link sem
    overwrite, remove tmp, sync do diretório. False = destino já existia.
    Falha só do sync do diretório: DurabilityUnknown (publicado)."""
    tmp, final = Path(tmp), Path(final)
    fd = _open_for_sync(tmp)
    try:
        _sync_fd(fd)
    finally:
        os.close(fd)
    try:
        os.link(str(tmp), str(final))
    except FileExistsError:
        tmp.unlink()
        return False
    try:
        tmp.unlink()
    except OSError:
        pass
    try:
        _sync_dir(final.parent)
    except OSError as exc:
        raise DurabilityUnknown("publicado, sync do diretório falhou") from exc
    return True


def recover_dir_locked(out_dir, *, part_re, payload_re, marker_suffix,
                       check, remove_uncommitted: bool = False) -> dict:
    """Recuperação genérica por nomes exatos (regex fornecidos pelo chamador),
    sob o lease. marker_suffix=None: payload sem marcador (só verifica via
    check). check(payload_path, marker_path_or_None) -> bool; exceção = False.
    Nunca apaga payload com marcador nem payload sem marcador cujo hash falha."""
    out = Path(out_dir)
    rep = {"removed_part": [], "removed_orphan_enc": [], "corrupt": [],
           "uncommitted_enc": [], "skipped": None}
    if not out.is_dir():
        return rep
    try:
        with writer_lease(out):
            removed = False
            for p in sorted(out.iterdir()):
                if is_link(p) or not p.is_file():
                    continue
                if part_re.match(p.name):
                    p.unlink()
                    rep["removed_part"].append(p.name)
                    removed = True
                    continue
                if not payload_re.match(p.name):
                    continue
                man = None
                if marker_suffix is not None:
                    man = out / (p.name + marker_suffix)
                    if not man.exists():
                        if remove_uncommitted:
                            p.unlink()
                            rep["removed_orphan_enc"].append(p.name)
                            removed = True
                        else:
                            rep["uncommitted_enc"].append(p.name)
                        continue
                try:
                    ok = bool(check(p, man))
                except Exception:
                    ok = False
                if not ok:
                    rep["corrupt"].append(p.name)
            if removed:
                try:
                    _sync_dir(out)
                except OSError:
                    rep["sync_dir_failed"] = True
    except WriterBusy:
        rep["skipped"] = "writer_busy"
    return rep


def acl_command(path, username: str) -> list[str]:
    """argv do icacls: desliga a herança e CONCEDE controle total ao usuário
    informado. NÃO remove ACEs explícitas de outros usuários/grupos já
    existentes na pasta, então isto NÃO prova que só o usuário tem acesso.
    Conferir a ACL resultante (icacls <pasta>) é passo manual não coberto."""
    if not isinstance(username, str) or not _USER_RE.match(username):
        raise ValueError("usuário inválido para ACL")
    return ["icacls", str(path), "/inheritance:r", "/grant:r",
            f"{username}:(OI)(CI)F"]


def apply_windows_acl(path, username: str, *, runner=subprocess.run,
                      is_windows: bool | None = None) -> bool:
    """Executa acl_command no Windows (sem shell, timeout 30 s). No-op fora
    do Windows. Falha levanta. Sucesso significa só que o icacls retornou 0."""
    if is_windows is None:
        is_windows = os.name == "nt"
    if not is_windows:
        return False
    res = runner(acl_command(path, username), shell=False,
                 capture_output=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError("icacls falhou: ACL não aplicada")
    return True
