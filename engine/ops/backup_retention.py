"""Retenção do backup: diário, mantém os últimos 30 dias.

Decisão registrada FORA do repo (canal do usuário): diário,
guardando os últimos 30 dias.

Travas do pedido (registradas fora do repo) + re-revisões do dev:
- só apaga backup VERIFICADO: par .enc + manifesto externo coerente (nome,
  tamanho, sha256) e manifesto interno decifrado com created_at íntegro,
  com created_at externo == interno. Arquivo alheio só com nome de backup
  NUNCA é apagado e não conta como backup;
- a idade vem do created_at do manifesto INTERNO decifrado, não do nome —
  renomear um backup velho não o torna novo;
- a cópia de nome mais recente PRECISA verificar (inclui manifesto externo,
  como verify_restore exige): se não verificar, ValueError e nada é apagado
  — a poda nunca remove o último par restaurável;
- NUNCA apaga a última cópia verificada, sem janela de corrida: a poda
  inteira roda sob file lock e o par preservado é REVALIDADO (resolvendo
  alvos) imediatamente antes de CADA unlink; se ele sumiu ou não verifica
  mais, ValueError e o candidato atual não é apagado;
- leituras de verificação com O_NOFOLLOW + fstat + teto de bytes: checar
  antes não impede troca por symlink, então o open já recusa symlink e o
  tamanho é conferido no descriptor aberto;
- só dentro da pasta de backup, sem seguir symlink (pasta e alvos).

Fail-closed: senha ausente, decifragem falha, candidato mais recente sem
verificação ou cópia preservada perdida no meio da poda => nada (mais) é
apagado.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

from engine.ops.backup import (
    MAX_ENC_BYTES, _decrypt_blob, _no_symlink_in_path, _password)
from engine.ops.filelock import file_lock
from engine.ops.linkguard import is_link

RETENTION_DAYS = 30
DAY_S = 86400
MAX_MANIFEST_BYTES = 65536
_ENC_RE = re.compile(r"^backup-(\d{1,20})\.enc$")


FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _read_regular_capped(path: Path, cap: int) -> bytes:
    """Lê arquivo regular com proteção contra symlink e leitura com teto.

    POSIX: O_NOFOLLOW no open — symlink no componente final falha com ELOOP.
    Windows (sem O_NOFOLLOW): caminho seguro por handle — lstat recusa
    symlink/reparse point ANTES, open com O_BINARY, fstat confere regular +
    tamanho no descriptor e o par (st_dev, st_ino) do pós-open é comparado
    com o lstat anterior: troca no meio do open é detectada.
    Plataforma sem nenhum dos dois caminhos: ValueError explícito — a poda
    é adiada e NADA é apagado (fail-closed, nunca leitura desprotegida)."""
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is not None:
        flags = os.O_RDONLY | nofollow
        pre = None
    elif sys.platform == "win32":
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        pre = os.lstat(path)  # não segue symlink
        if stat.S_ISLNK(pre.st_mode):
            raise ValueError("symlink não é aceito")
        if (getattr(pre, "st_file_attributes", 0) or 0) & FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("reparse point não é aceito")
    else:
        raise ValueError("safe_nofollow_unavailable")
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > cap:
            raise ValueError("arquivo fora dos limites")
        if pre is not None:
            # ino/dev zero = identidade indisponível: sem prova de que o
            # arquivo aberto é o mesmo do lstat, recusa fail-closed
            if not pre.st_dev or not pre.st_ino or not st.st_dev or not st.st_ino:
                raise ValueError("identidade de arquivo indisponível")
            if st.st_dev != pre.st_dev or st.st_ino != pre.st_ino:
                raise ValueError("arquivo trocado durante a abertura")
        data = b""
        while len(data) <= cap:
            chunk = os.read(fd, cap + 1 - len(data))
            if not chunk:
                break
            data += chunk
        if len(data) > cap:
            raise ValueError("arquivo fora dos limites")
        return data
    finally:
        os.close(fd)


def _candidates(folder: Path) -> list[Path]:
    """Arquivos backup-*.enc regulares, sem symlink (nome é só pista),
    ordenados pelo epoch do nome."""
    out: list[tuple[int, Path]] = []
    for entry in folder.iterdir():
        m = _ENC_RE.match(entry.name)
        if not m or is_link(entry) or not entry.is_file():
            continue
        out.append((int(m.group(1)), entry))
    return [p for _, p in sorted(out)]


def _verify_backup(enc: Path, password: str) -> int | None:
    """Autentica o par: manifesto externo coerente + decifragem íntegra.
    Devolve o created_at do manifesto INTERNO ou None (não é backup
    verificado: nunca apagado, nunca conta)."""
    man = enc.with_name(enc.name[:-len(".enc")] + ".manifest.json")
    try:
        if is_link(man):
            return None
        external = json.loads(
            _read_regular_capped(man, MAX_MANIFEST_BYTES).decode("utf-8"))
        if not isinstance(external, dict) or external.get("file") != enc.name:
            return None
        blob = _read_regular_capped(enc, MAX_ENC_BYTES)
        if len(blob) != external.get("bytes_enc"):
            return None
        if hashlib.sha256(blob).hexdigest() != external.get("sha256_enc"):
            return None
        # decifra os MESMOS bytes lidos com O_NOFOLLOW + cap, sem reabrir
        manifest, _tar = _decrypt_blob(blob, password)
        created = manifest.get("created_at")
        if type(created) is not int or created < 0:
            return None
        if external.get("created_at") != created:
            return None
    except (ValueError, OSError, KeyError,
            json.JSONDecodeError, UnicodeDecodeError):
        return None
    return created


def _revalidate_preserved(newest: Path, password: str) -> None:
    """Revalida o par preservado imediatamente antes de um unlink: resolve o
    caminho de novo e exige que ainda exista e verifique. Sem isso, se o
    backup mais novo some entre a verificação inicial e o delete, a poda
    apagaria a última cópia."""
    resolved = _no_symlink_in_path(newest)
    if _verify_backup(resolved, password) is None:
        raise ValueError("cópia preservada não verifica mais: poda abortada")


def prune_old_backups(folder, *, now: int,
                      retention_days: int = RETENTION_DAYS,
                      apenas_relatorio: bool = False) -> dict:
    """Apaga backups verificados com created_at < now - retention_days.

    apenas_relatorio=True (o dono 28/11): NAO apaga; lista em
    result['apagaria'] o que apagaria. Default False = comportamento antigo.

    Sob lock do início ao fim. Levanta ValueError (sem apagar nada) se a
    pasta tiver symlink, a senha faltar, a cópia de nome mais recente não
    verificar ou a cópia preservada sumir no meio da poda."""
    if type(now) is not int or now < 0:
        raise ValueError("clock inteiro UTC obrigatório")
    if type(retention_days) is not int or retention_days < 1:
        raise ValueError("retenção inválida")
    f = _no_symlink_in_path(Path(folder))  # recusa symlink em qualquer componente
    if not f.is_dir():
        raise ValueError("pasta de backup inexistente")
    with file_lock(str(f / ".retention.lock")):
        candidates = _candidates(f)
        result = {"deleted": [], "kept": 0, "verified_newest": False,
                  "pruned": False}
        if apenas_relatorio:
            result["apagaria"] = []
        if not candidates:
            return result

        password = _password()  # ausente/curta: ValueError antes de qualquer delete
        verified: dict[Path, int] = {}
        for enc in candidates:
            created = _verify_backup(enc, password)
            if created is not None:
                verified[enc] = created

        newest_named = candidates[-1]
        if newest_named not in verified:
            # algo com cara de backup mais novo não autentica: fail-closed
            raise ValueError("cópia mais recente não verificada: poda recusada")
        result["verified_newest"] = True

        order = sorted(verified.items(), key=lambda kv: (kv[1], kv[0].name))
        newest_verified = order[-1][0]
        cutoff = now - retention_days * DAY_S
        for enc, created in order:
            if enc == newest_verified:
                continue  # nunca apaga a última cópia verificada
            if created >= cutoff:
                continue
            target = _no_symlink_in_path(enc)
            if target.parent != f or is_link(target):
                continue
            man = enc.with_name(enc.name[:-len(".enc")] + ".manifest.json")
            if apenas_relatorio:
                result["apagaria"].append(target.name)
                if man.exists() and not is_link(man):
                    result["apagaria"].append(man.name)
                continue
            _revalidate_preserved(newest_verified, password)
            target.unlink()
            result["deleted"].append(target.name)
            if man.exists() and not is_link(man):
                mres = _no_symlink_in_path(man)
                if mres.parent == f:
                    _revalidate_preserved(newest_verified, password)
                    mres.unlink()
                    result["deleted"].append(mres.name)
        result["kept"] = len(verified) - sum(
            1 for d in result["deleted"] if d.endswith(".enc"))
        result["pruned"] = bool(result["deleted"])
        return result
