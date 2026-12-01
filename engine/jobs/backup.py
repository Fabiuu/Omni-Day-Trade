"""Job de backup/exportação do banco SQLite. Completo: função pura + CLI.

Limites e garantias (sem alegar além):
- Conserva ao menos `keep` backups db ESTRUTURALMENTE verificados (manifesto
  estrito + header SQLite + integrity_check). NÃO prova que o backup é o mais
  atual nem completo, e NÃO prova autenticidade: um SQLite válido com manifesto
  forjado passa. Não há chave que autentique o manifesto.
- A retenção pode apagar um candidato mais antigo que só passou em manifesto
  estrito + sha256 + header SQLite (não necessariamente integrity_check),
  depois de manter `keep` verificados. Não afirmar que todo apagado passou
  integrity_check.
- Nomes com data até 24h no futuro (_FUTURE_SLACK_S) são aceitos.
- Custo: hash, expansão e integrity_check de até 2 GiB por candidato; precisa
  de orçamento de disco/tempo e NÃO deve rodar no ciclo de decisão/trade.
- source e out_dir só checam symlink final; sem confinamento forte de caminho.
- O arquivo é gzip em TEXTO CLARO local; NÃO é o backup criptografado do diário
  (engine/ops/backup.py). sql nunca é podado nem executado aqui.
- Provas: término de processo; não prova queda de energia. Windows/Codespace:
  não testado.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
import zlib
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from engine.ops.backup_durable import (DurabilityUnknown, PairStateUnknown,
                                       WriterBusy, _sync_dir, _sync_fd,
                                       publish_file_with_marker, writer_lease)
from engine.ops.linkguard import is_link


_NAME_RE = re.compile(r"^backup_(\d{8}_\d{6}_\d{6})\.(db|sql)\.gz$")
_PART_RE = re.compile(r"^\.backup_\d{8}_\d{6}_\d{6}\.(?:db|sql)\.gz(?:\.manifest\.json)?\.[0-9a-f]{12}\.part$")
MANIFEST_SUFFIX = ".manifest.json"
MANIFEST_VERSION = 1
_FUTURE_SLACK_S = 86400


def _name_time(name: str):
    """Timestamp UTC real do nome, ou None (data impossível, ex. 99999999)."""
    m = _NAME_RE.match(name)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y%m%d_%H%M%S_%f").replace(
            tzinfo=timezone.utc)
    except ValueError:
        return None


def _gz_ok(path: Path, sql: bool = False) -> bool:
    """Lê o .gz inteiro (CRC) sem guardar em memória. Só integridade do gzip:
    NÃO prova que o conteúdo é um SQLite/SQL restaurável."""
    try:
        last = b""
        with gzip.open(path, "rb") as f:
            while True:
                blk = f.read(1 << 20)
                if not blk:
                    break
                last = (last + blk)[-16:]
        return (not sql) or last.rstrip().endswith(b"COMMIT;")
    except (OSError, EOFError, zlib.error):
        return False


def _sha_stream(opener) -> str:
    h = hashlib.sha256()
    with opener() as f:
        while True:
            blk = f.read(1 << 20)
            if not blk:
                break
            h.update(blk)
    return h.hexdigest()


def _sha_file(path: Path) -> str:
    return _sha_stream(lambda: path.open("rb"))


_SQLITE_MAGIC = b"SQLite format 3\x00"
_VERIFIED = {"db": "sqlite_integrity_ok+sha256", "sql": "crc+commit_suffix_only"}
MAX_VERIFY_BYTES = 2 * 1024 ** 3          # teto da expansão ao verificar
_MAN_KEYS_DB = {"version", "file", "format", "bytes", "raw_bytes", "sha256",
                "created_utc", "verified"}
_MAN_KEYS_SQL = _MAN_KEYS_DB - {"raw_bytes"}


def _manifest_strict(gz: Path, now: datetime):
    """Manifesto com schema/tipos estritos, ou None. created_utc igual ao nome,
    verified exato por formato, bytes e sha256 do .gz conferem. Checksum NÃO é
    proveniência: quem troca payload e manifesto forja os dois; por isso a
    retenção também exige conteúdo db verificado (ver _verify_db)."""
    ts = _name_time(gz.name)
    if ts is None or ts.timestamp() > now.timestamp() + _FUTURE_SLACK_S:
        return None
    man = gz.with_name(gz.name + MANIFEST_SUFFIX)
    try:
        if is_link(man) or is_link(gz) or man.stat().st_size > 4096:
            return None
        m = json.loads(man.read_text(encoding="utf-8"))
        mm = _NAME_RE.match(gz.name)
        fmt = mm.group(2)
        if not isinstance(m, dict):
            return None
        if set(m) != (_MAN_KEYS_DB if fmt == "db" else _MAN_KEYS_SQL):
            return None
        ints = ["bytes"] + (["raw_bytes"] if fmt == "db" else [])
        for k in ints:
            if type(m[k]) is not int or m[k] < 0:
                return None
        if not (m["version"] == MANIFEST_VERSION and type(m["version"]) is int
                and m["file"] == gz.name and m["format"] == fmt
                and m["created_utc"] == mm.group(1)
                and m["verified"] == _VERIFIED[fmt]
                and type(m["sha256"]) is str
                and m["bytes"] == gz.stat().st_size
                and m["sha256"] == _sha_file(gz)):
            return None
        return m
    except (OSError, ValueError):
        return None


def _header_ok(gz: Path) -> bool:
    try:
        with gzip.open(gz, "rb") as f:
            return f.read(len(_SQLITE_MAGIC)) == _SQLITE_MAGIC
    except (OSError, EOFError, zlib.error):
        return False


def _verify_db(gz: Path, m: dict) -> bool:
    """Expande para um temporário LIMITADO (tamanho exato do manifesto, teto
    MAX_VERIFY_BYTES, espaço livre checado) e roda integrity_check somente
    leitura. Nunca executa SQL de dump. False = não verificado (não conta)."""
    raw = m["raw_bytes"]
    if raw <= 0 or raw > MAX_VERIFY_BYTES:
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="omnidayt-verify-") as tmp:
            if shutil.disk_usage(tmp).free < raw + (64 << 20):
                return False
            dest = Path(tmp) / "v.db"
            n = 0
            with gzip.open(gz, "rb") as src, dest.open("wb") as out:
                while True:
                    blk = src.read(min(1 << 20, raw + 1 - n))
                    if not blk:
                        break
                    n += len(blk)
                    if n > raw:
                        return False
                    out.write(blk)
            if n != raw:
                return False
            with open(dest, "rb") as f:
                if f.read(len(_SQLITE_MAGIC)) != _SQLITE_MAGIC:
                    return False
            with closing(sqlite3.connect(dest.as_uri() + "?mode=ro", uri=True)) as c:
                return c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except (OSError, EOFError, zlib.error, sqlite3.Error):
        return False


def _recover_parts(out_dir: Path) -> list[str]:
    """Sob o lease: remove só .part com o nome EXATO deste protocolo."""
    removed = []
    for p in out_dir.iterdir():
        if _PART_RE.match(p.name) and p.is_file() and not is_link(p):
            try:
                p.unlink()
                removed.append(p.name)
            except OSError:
                pass
    return removed


def _prune(out_dir: Path, keep: int, report: dict, now: datetime) -> None:
    """Retenção automática CONSERVADORA, só para backups db do protocolo.
    Do mais novo para o mais antigo (timestamp do nome, não mtime): um
    candidato só CONTA como bom se tem manifesto estrito E o conteúdo passa em
    _verify_db (header + integrity_check). Os `keep` primeiros bons ficam. Só
    é apagado um candidato MAIS ANTIGO que o keep-ésimo bom, com manifesto
    estrito + sha256 + header SQLite. Qualquer outra coisa (legado, sem
    manifesto, forjado, sql, data inválida/futura, manifesto órfão, não
    verificável) vai para `unmanaged`, não conta, não desloca e NUNCA é
    apagada. Se houver menos de `keep` bons verificados, nada é apagado."""
    cands = []
    for p in sorted(out_dir.iterdir(), key=lambda q: q.name, reverse=True):
        if p.name.endswith(MANIFEST_SUFFIX):
            if not (out_dir / p.name[: -len(MANIFEST_SUFFIX)]).exists():
                report["unmanaged"].append(p.name)        # manifesto órfão
            continue
        if not p.name.startswith("backup_") or not p.is_file() or is_link(p):
            continue
        m = _manifest_strict(p, now) if _name_time(p.name) else None
        if m is None or m["format"] != "db":
            report["unmanaged"].append(p.name)
            continue
        cands.append((p, m))
    good = 0
    for p, m in cands:
        if good < keep:
            if _verify_db(p, m):
                good += 1
            else:
                report["unmanaged"].append(p.name)        # não verificado: não conta
            continue
        if not _header_ok(p):
            report["unmanaged"].append(p.name)
            continue
        try:
            p.unlink()
            report["pruned"].append(p.name)
            p.with_name(p.name + MANIFEST_SUFFIX).unlink()
        except OSError:
            report["prune_failed"].append(p.name)
    if report["pruned"]:
        try:
            _sync_dir(out_dir)
        except OSError:
            report["sync_dir_failed"] = True


def export_database_report(
    db_path: str,
    output_dir: str,
    format: str = "db",
    keep: int = 7,
) -> dict:
    """Backup durável: lease da pasta, escrita em .part, verificação, publicação
    sem sobrescrever, fsync, e só então a retenção. Levanta WriterBusy se outro
    escritor vive e DurabilityUnknown se publicou mas o sync do diretório falhou
    (o backup EXISTE; não repetir às cegas). Retorna {"path", "recovery"}.
    Cada backup ganha manifesto (.manifest.json) publicado como par. A retenção
    automática só atua em backups db com manifesto estrito e conteúdo
    verificado (integrity_check); sql e desconhecidos nunca são podados.
    Levanta PairStateUnknown/DurabilityUnknown (par publicado, estado incerto),
    FileExistsError se o destino já existia. O backup é
    COMPACTADO mas em TEXTO CLARO (não é criptografado); o formato sql não é
    executado nem provado restaurável aqui."""
    src = Path(db_path)
    if not src.exists():
        raise FileNotFoundError(f"Banco não encontrado: {db_path}")
    if format not in ("db", "sql"):
        raise ValueError(f"Formato inválido: {format}. Use 'db' ou 'sql'.")
    if type(keep) is not int or not 1 <= keep <= 100:
        raise ValueError("keep deve ser inteiro entre 1 e 100")
    out_dir = Path(output_dir)
    if is_link(out_dir):
        raise ValueError("output_dir não pode ser symlink")
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"removed_part": [], "unmanaged": [], "pruned": [],
              "prune_failed": [], "sync_dir_failed": False}

    with writer_lease(out_dir):
        report["removed_part"] = _recover_parts(out_dir)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        backup_path = out_dir / f"backup_{timestamp}.{format}.gz"
        part = out_dir / f".{backup_path.name}.{secrets.token_hex(6)}.part"
        try:
            # Snapshot online do SQLite (inclui WAL confirmado); nunca copiar
            # o arquivo vivo nem serializar WAL.
            with tempfile.TemporaryDirectory(prefix="omnidayt-backup-") as tmp:
                snapshot = Path(tmp) / "snapshot.db"
                with closing(sqlite3.connect(
                        src.resolve().as_uri() + "?mode=ro", uri=True)) as live:
                    with closing(sqlite3.connect(snapshot)) as dest:
                        live.backup(dest)
                        if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                            raise ValueError("Backup falhou integrity_check")
                fd = os.open(str(part), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as raw:
                    if format == "db":
                        with gzip.GzipFile(fileobj=raw, mode="wb") as f_out, \
                                snapshot.open("rb") as f_in:
                            shutil.copyfileobj(f_in, f_out)
                    else:
                        with gzip.GzipFile(fileobj=raw, mode="wb") as gz, \
                                io.TextIOWrapper(gz, encoding="utf-8") as f_out, \
                                closing(sqlite3.connect(snapshot)) as conn:
                            for line in conn.iterdump():
                                f_out.write(line + "\n")
                    raw.flush()
                    _sync_fd(raw.fileno())
                raw_size = snapshot.stat().st_size
                # verificação ANTES de publicar
                if not _gz_ok(part, sql=(format == "sql")):
                    raise ValueError("backup_verificacao_falhou")
                if format == "db" and _sha_stream(lambda: gzip.open(part, "rb")) \
                        != _sha_stream(lambda: snapshot.open("rb")):
                    raise ValueError("backup_verificacao_falhou")
            man = {
                "version": MANIFEST_VERSION, "file": backup_path.name,
                "format": format, "bytes": part.stat().st_size,
                "sha256": _sha_file(part), "created_utc": timestamp,
                "verified": _VERIFIED[format],
            }
            if format == "db":
                man["raw_bytes"] = raw_size
            man_path = backup_path.with_name(backup_path.name + MANIFEST_SUFFIX)
            # gz e manifesto como PAR: PairStateUnknown/DurabilityUnknown sobem
            # sem apagar payload comprometido; False = destino já existia.
            if not publish_file_with_marker(
                    part, backup_path, man_path,
                    json.dumps(man, sort_keys=True).encode()):
                raise FileExistsError("backup_destino_ja_existia")
        finally:
            try:
                part.unlink()
            except OSError:
                pass
        try:
            _prune(out_dir, keep, report, datetime.now(timezone.utc))
        except OSError:
            report["prune_failed"].append("<scan>")
    return {"path": backup_path, "recovery": report}


def export_database(
    db_path: str,
    output_dir: str,
    format: str = "db",
    keep: int = 7,
) -> Path:
    """Compatível com a API anterior: retorna o Path do backup criado."""
    res = export_database_report(db_path, output_dir, format, keep)
    print(f"Backup criado: {res['path']}")
    return res["path"]


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Retorna código de saída (0=sucesso)."""
    # Import tardio para evitar dependência circular se chamado como módulo
    from engine.config import get_settings

    settings = get_settings()

    parser = argparse.ArgumentParser(
        description="Exporta banco SQLite para backup compactado (.db.gz ou .sql.gz) com rotação."
    )
    parser.add_argument(
        "--db-path",
        default=settings.database_path,
        help=f"Caminho do banco SQLite (padrão: {settings.database_path})",
    )
    parser.add_argument(
        "--output-dir",
        default="data/backups",
        help="Pasta de destino dos backups (padrão: data/backups)",
    )
    parser.add_argument(
        "--format",
        choices=["db", "sql"],
        default="db",
        help="Formato: 'db' (binário .db.gz) ou 'sql' (dump .sql.gz) (padrão: db)",
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=7,
        help="Quantos backups mais recentes manter (padrão: 7)",
    )

    args = parser.parse_args(argv)

    try:
        export_database(args.db_path, args.output_dir, args.format, args.keep)
        return 0
    except (FileNotFoundError, ValueError) as e:
        print(f"Erro: {e}", file=sys.stderr)
        return 1
    except WriterBusy:
        print("Erro: outro escritor ativo na pasta de backup", file=sys.stderr)
        return 3
    except (PairStateUnknown, DurabilityUnknown) as e:
        print(f"Erro: estado incerto do backup ({type(e).__name__}); "
              "conferir a pasta, nao repetir as cegas", file=sys.stderr)
        return 4
    except Exception as e:
        print(f"Erro inesperado: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
