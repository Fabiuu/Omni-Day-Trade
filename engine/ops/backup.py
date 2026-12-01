"""B4: backup criptografado AEAD com restore verificado. PREPARADO, NÃO
enviado: destino externo é decisão registrada FORA do repo. Não executar backup real
nem pedir segredo antes da liberação.

Criptografia: AES-256-GCM (AEAD via `cryptography`), chave por scrypt de
OMNI_BACKUP_PASS (mínimo 12 caracteres, nunca logada) com sal por backup. O
manifesto completo vai DENTRO do blob cifrado (autenticado pela tag GCM); o
arquivo externo por backup leva só metadados + sha256 do cifrado.

Entrada segura: allowlist de TIPOS de arquivo (.db/.sqlite/.csv/.json/...),
tudo dentro do root confiável do projeto (symlink recusado em qualquer pai),
caminho relativo preservado (basenames de dirs diferentes não colidem).
SQLite é detectado pelo header, nunca copiado vivo: snapshot binário via API
de backup online. Restore: destino vazio, O_EXCL+0600 atômico, sem execução
de SQL, integrity_check em cada DB. Limites anti tar-bomb em todos os níveis."""
from __future__ import annotations

import contextlib
import hashlib
import gzip
import io
import json
import os
import sqlite3
import stat
import tarfile
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from engine.ops.backup_durable import (durable_write_exclusive, publish_pair,
                                       recover_locked, writer_lease)
from engine.ops.linkguard import is_link

PASS_ENV = "OMNI_BACKUP_PASS"
MIN_PASS_CHARS = 12
# Alvo da senha de recuperacao no Credential Manager (mesmo da rota
# /config/segredos/backup-senha da Configuracao Inicial).
_ALVO_CREDENCIAL_BACKUP = 'OmniDayTrade/BackupSenha'
MAX_SOURCE_BYTES = 512_000_000
MAX_ENC_BYTES = 800_000_000
MAX_TAR_BYTES = 768_000_000
MAX_TAR_UNCOMPRESSED = 512_000_000
MAX_FILES = 5_000
MAX_MEMBER_BYTES = 256_000_000
ALLOWED_SUFFIXES = frozenset({
    ".db", ".sqlite", ".sqlite3", ".csv", ".json", ".jsonl", ".ndjson",
    ".txt", ".md", ".parquet", ".gz",
})
SECRET_MARKERS = ("secret", "token", "cookie", "credential", "key")
SQLITE_HEADER = b"SQLite format 3\0"
ONLINE_SUFFIX = ".onlinesql"
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2 ** 15, 8, 1
# v22x36b-drive (decisão registrada): destino do backup criptografado e o Google
# Drive via API (nao ha Drive sincronizado na PC). O .enc local e gravado
# e DEPOIS enviado ao Drive (best-effort): falha de rede ou a falta das
# credenciais OAuth NUNCA derruba o backup local. Os caminhos vem de env.
DRIVE_CRED_ENV = 'OMNI_DRIVE_CREDENTIALS'
DRIVE_TOKEN_ENV = 'OMNI_DRIVE_TOKEN'


def _password() -> str:
    # v22x36b-config (decisão registrada): senha de recuperacao gravada pela
    # Configuracao Inicial vai para o Credential Manager do Windows;
    # a env OMNI_BACKUP_PASS segue como fallback. O valor NUNCA vai
    # para log/excecao (a mensagem so cita a origem esperada).
    pw = ""
    try:
        from engine.application import windows_credential as _cred
        pw = _cred.ler_credencial(_ALVO_CREDENCIAL_BACKUP) or ""
    except (RuntimeError, OSError, AttributeError):
        pw = ""
    if not pw:
        pw = os.environ.get(PASS_ENV) or ""
    if len(pw) < MIN_PASS_CHARS:
        raise ValueError(
            f"{PASS_ENV} ausente ou abaixo de {MIN_PASS_CHARS} caracteres")
    return pw


def _key(password: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=_SCRYPT_N, r=_SCRYPT_R,
                  p=_SCRYPT_P).derive(password.encode())


FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _no_symlink_in_path(p: Path) -> Path:
    """Recusa symlink ou reparse point (junction/mount point do Windows) em
    QUALQUER componente, antes de resolve: no Windows is_symlink não pega
    junction de diretório, então o lstat de cada componente confere também
    FILE_ATTRIBUTE_REPARSE_POINT. Fail-closed: reparse point = recusado,
    nunca resolvido para fora do projeto."""
    parts = p.absolute().parts
    current = Path(parts[0])
    for part in parts[1:]:
        current = current / part
        try:
            lst = os.lstat(current)
        except OSError:
            continue  # componente inexistente: resolve() trata depois
        if stat.S_ISLNK(lst.st_mode):
            raise ValueError("symlink no caminho não é aceito")
        if (getattr(lst, "st_file_attributes", 0) or 0) & FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("reparse point no caminho não é aceito")
    return p.resolve()


def _check_root(path, root: Path, what: str) -> Path:
    resolved = _no_symlink_in_path(Path(path))
    if resolved != root and root not in resolved.parents:
        raise ValueError(f"{what} fora do root do projeto")
    return resolved


def _is_sqlite(path: Path) -> bool:
    with path.open("rb") as fh:
        return fh.read(16) == SQLITE_HEADER


def _collect(source_files, root: Path) -> list[Path]:
    """Allowlist de TIPOS + root confiável. Caminho relativo preservado."""
    out = []
    total = 0
    seen_rel = set()
    for f in source_files:
        p = _check_root(f, root, "arquivo de origem")
        if not p.is_file():
            raise ValueError(f"origem não é arquivo regular: {p.name}")
        if p.suffix not in ALLOWED_SUFFIXES:
            raise ValueError(f"tipo fora da allowlist: {p.name}")
        lowered = p.name.lower()
        if lowered.startswith(".env") or any(m in lowered for m in SECRET_MARKERS):
            raise ValueError(f"arquivo sensível não entra no backup: {p.name}")
        rel = p.relative_to(root)
        if rel in seen_rel:
            raise ValueError("origem duplicada")
        seen_rel.add(rel)
        total += p.stat().st_size
        out.append(p)
    if not out or len(out) > MAX_FILES or total > MAX_SOURCE_BYTES:
        raise ValueError("conjunto de origem fora dos limites")
    return out


def _sqlite_snapshot(db_path: Path) -> bytes:
    """Snapshot binário consistente de DB vivo via API de backup online do
    SQLite. Temporário 0600 limpo em finally (único jeito no Python 3.10)."""
    fd, tmp = tempfile.mkstemp(prefix=".omni_snap_", suffix=".db")
    try:
        os.fchmod(fd, 0o600)
        os.close(fd)
        src = sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro", uri=True)
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        return Path(tmp).read_bytes()
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _write_atomic(path: Path, data: bytes) -> None:
    """Durável e sem overwrite: temporário + fdatasync + publicação por link
    (ver backup_durable). Nunca deixa arquivo parcial com nome final."""
    durable_write_exclusive(path, data)


def create_backup(source_files, project_root, out_dir, *, now,
                  destination="drive_api") -> dict:
    """Cria backup-<now>.enc (sal+nonce+GCM(manifesto+tar.gz)) e
    backup-<now>.manifest.json externo. Não sobrescreve: um par por backup.
    Destino: Google Drive via API (v22x36b-drive, decisão registrada) — o .enc
    local e gravado primeiro e o envio ao Drive e best-effort (uma falha
    nunca derruba o backup local)."""
    password = _password()
    if type(now) is not int or now < 0:
        raise ValueError("clock inteiro UTC obrigatório")
    root = _no_symlink_in_path(Path(project_root))
    if not root.is_dir():
        raise ValueError("root do projeto inexistente")
    files = _collect(source_files, root)
    out = _check_root(out_dir, root, "destino")
    out.mkdir(parents=True, exist_ok=True)
    # Lease do escritor até o fim: sem escritor vivo concorrente. Sob o lease,
    # .part do protocolo e .enc sem manifesto (nunca foram backup) são limpos;
    # par com manifesto nunca é apagado. WriterBusy sobe ao chamador.
    with contextlib.ExitStack() as stack:
        stack.enter_context(writer_lease(out))
        rec = recover_locked(out, remove_enc=True)
        external = _create_locked(password, root, out, files, now, destination)
    # relatório de recuperação auditável (não vai para o manifesto em disco)
    notable = {k: v for k, v in rec.items() if v}
    if notable:
        external = dict(external, recovery=notable)
    return external


def _create_locked(password, root, out, files, now, destination) -> dict:
    enc_path = out / f"backup-{now}.enc"
    man_path = out / f"backup-{now}.manifest.json"
    if enc_path.exists() or man_path.exists():
        raise ValueError("backup deste timestamp já existe: não sobrescrever")

    tar_buf = io.BytesIO()
    snapshot_total = 0
    with tarfile.open(fileobj=tar_buf, mode="w:gz") as tar:
        for p in files:
            rel = p.relative_to(root).as_posix()
            if _is_sqlite(p):
                blob = _sqlite_snapshot(p)
                if len(blob) > MAX_MEMBER_BYTES:
                    raise ValueError("snapshot acima do limite")
                snapshot_total += len(blob)
                if snapshot_total > MAX_SOURCE_BYTES:
                    raise ValueError("snapshots acima do limite")
                info = tarfile.TarInfo(rel + ONLINE_SUFFIX)
                info.size = len(blob)
                info.mode = 0o600
                tar.addfile(info, io.BytesIO(blob))
            else:
                tar.add(p, arcname=rel, recursive=False)
    tar_bytes = tar_buf.getvalue()
    if len(tar_bytes) > MAX_TAR_BYTES:
        raise ValueError("tar acima do limite")

    manifest = {"created_at": now,
                "files": [p.relative_to(root).as_posix() for p in files],
                "sha256_plain": hashlib.sha256(tar_bytes).hexdigest(),
                "cipher": "aes-256-gcm-scrypt",
                "sent": False, "destination": destination}
    salt, nonce = os.urandom(16), os.urandom(12)
    blob = salt + nonce + AESGCM(_key(password, salt)).encrypt(
        nonce, json.dumps(manifest).encode() + b"\0" + tar_bytes, None)
    external = {"file": enc_path.name, "created_at": now,
                "sha256_enc": hashlib.sha256(blob).hexdigest(),
                "bytes_enc": len(blob), "cipher": "aes-256-gcm-scrypt",
                "sent": False, "destination": destination}
    publish_pair(enc_path, blob, man_path,
                 json.dumps(external, indent=2).encode())
    # Upload ao Drive via API, best-effort. A falha (rede, OAuth pendente)
    # so atualiza o manifesto externo; o .enc local ja esta gravado.
    if destination == "drive_api":
        try:
            from engine.ops import backup_drive as _drive
            env = _drive.upload_para_drive(
                enc_path, man_path,
                credentials_path=os.environ.get(DRIVE_CRED_ENV, ""),
                token_path=os.environ.get(DRIVE_TOKEN_ENV, ""))
        except Exception as exc:  # nunca derruba o backup local
            env = {"sent": False, "drive": "erro",
                   "detail": f"{type(exc).__name__}: {exc}"}
        external.update(env)
        if env.get("sent"):
            external["sent"] = True
        # regrava o manifesto externo com o resultado do envio
        man_path.write_bytes(json.dumps(external, indent=2).encode())
    return external


def _decrypt_blob(blob: bytes, password: str) -> tuple[dict, bytes]:
    """Decifra bytes já lidos (a retenção lê com O_NOFOLLOW + cap e decifra
    os MESMOS bytes, sem reabrir o caminho)."""
    if len(blob) > MAX_ENC_BYTES or len(blob) < 29:
        raise ValueError("arquivo cifrado fora dos limites")
    salt, nonce, ct = blob[:16], blob[16:28], blob[28:]
    try:
        plain = AESGCM(_key(password, salt)).decrypt(nonce, ct, None)
    except Exception:
        raise ValueError("decifragem falhou: adulterado ou senha errada")
    manifest_raw, _, tar_bytes = plain.partition(b"\0")
    manifest = json.loads(manifest_raw.decode())
    if hashlib.sha256(tar_bytes).hexdigest() != manifest["sha256_plain"]:
        raise ValueError("restore corrompido: hash do plaintext diverge")
    return manifest, tar_bytes


def _decrypt(enc_path: Path, password: str) -> tuple[dict, bytes]:
    with enc_path.open("rb") as fh:
        blob = fh.read(MAX_ENC_BYTES + 1)
    return _decrypt_blob(blob, password)


def verify_restore(enc_path, project_root, dest_dir) -> dict:
    """Restore real: tag GCM autentica tudo; destino vazio obrigatório; cada
    membro gravado com O_EXCL+0600; .onlinesql volta como DB binário (SEM
    executar SQL); integrity_check em cada DB; falha limpa TODO parcial."""
    password = _password()
    root = _no_symlink_in_path(Path(project_root))
    enc = _check_root(enc_path, root, "arquivo cifrado")
    man_path = enc.with_name(enc.name.replace(".enc", ".manifest.json"))
    if is_link(man_path) or man_path.stat().st_size > 65536:
        raise ValueError("manifesto inválido")
    external = json.loads(man_path.read_text(encoding="utf-8"))
    if external["file"] != enc.name:
        raise ValueError("manifesto não corresponde ao arquivo")
    if enc.stat().st_size > MAX_ENC_BYTES or man_path.stat().st_size > 65536:
        raise ValueError("arquivo/manifesto acima do limite")
    if hashlib.sha256(enc.read_bytes()).hexdigest() != external["sha256_enc"]:
        raise ValueError("cifrado diverge do manifesto externo")
    manifest, tar_bytes = _decrypt(enc, password)
    dest = _check_root(dest_dir, root, "destino do restore")
    if dest.exists() and any(dest.iterdir()):
        raise ValueError("destino não vazio: restore nunca sobrescreve")
    dest.mkdir(parents=True, exist_ok=True)

    created: list[Path] = []
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(tar_bytes), mode="rb") as zipped:
            expanded = zipped.read(MAX_TAR_UNCOMPRESSED + 1)
        if len(expanded) > MAX_TAR_UNCOMPRESSED:
            raise ValueError("tar-bomb: expansão acima do limite")
        with tarfile.open(fileobj=io.BytesIO(expanded), mode="r:") as tar:
            members = tar.getmembers()
            if len(members) > MAX_FILES:
                raise ValueError("tar-bomb: membros demais")
            total = 0
            for member in members:
                if not member.isfile() or member.size > MAX_MEMBER_BYTES:
                    raise ValueError("tar-bomb: membro fora dos limites")
                total += member.size
                if total > MAX_TAR_UNCOMPRESSED:
                    raise ValueError("tar-bomb: total descomprimido acima do limite")
                if member.issym() or member.islnk():
                    raise ValueError("membro malicioso no tar")
                rel = Path(member.name)
                if rel.is_absolute() or ".." in rel.parts:
                    raise ValueError("caminho malicioso no tar")
                fh = tar.extractfile(member)
                data = fh.read(MAX_MEMBER_BYTES + 1)
                if len(data) > MAX_MEMBER_BYTES or len(data) != member.size:
                    raise ValueError("membro acima do limite")
                if member.name.endswith(ONLINE_SUFFIX):
                    # snapshot binário: grava bytes, nunca executa SQL
                    target = dest / rel.with_name(rel.name[:-len(ONLINE_SUFFIX)])
                else:
                    target = dest / rel
                target = target.resolve()
                if dest.resolve() not in target.parents:
                    raise ValueError("membro fora do destino")
                if target.exists() or target in created:
                    raise ValueError("overwrite recusado no restore")
                target.parent.mkdir(parents=True, exist_ok=True)
                _write_atomic(target, data)  # O_EXCL+0600 atômico
                created.append(target)
                if data[:16] == SQLITE_HEADER:
                    conn = sqlite3.connect(str(target))
                    try:
                        ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
                        if ok != "ok":
                            raise ValueError(f"integrity_check falhou: {ok}")
                    finally:
                        conn.close()
    except BaseException:
        for path in created:
            try:
                path.unlink()
            except OSError:
                pass
        raise
    return {"verified": True,
            "restored": sorted(p.relative_to(dest).as_posix() for p in created),
            "files": manifest["files"], "created_at": manifest["created_at"]}
