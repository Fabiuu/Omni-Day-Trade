"""Bounded encrypted-backup runner. No network: creates the encrypted blob
inside the project root (invariante do ops/backup.py), copia o par
(.enc + .manifest.json) para a pasta local sincronizada do Drive e VERIFICA
a cópia (hash + decifragem) antes de reportar.

Destino: pasta local sincronizada do Drive privado — decisão registrada FORA do repo (canal do usuário).
Este script NÃO afirma envio ao Drive: ele só prova a cópia local verificada;
a sincronização é do cliente de desktop do Drive, na conta dele, fora daqui.

Requer OMNI_BACKUP_PASS no ambiente (min 12 chars, nunca logada nem em args).
Uso: python scripts/run_backup.py --root . --drive-dir "/caminho/Drive/Omni DayT - Backups" \
       --sources engine/data/omni.db state/fontes.db
"""
import argparse, hashlib, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.ops.backup import _decrypt, _password, create_backup
from engine.ops.linkguard import is_link

COPY_CHUNK = 1_048_576


def _checked_drive_dir(raw: str) -> Path:
    """Pasta de destino: existe, é diretório, sem symlink em nenhum componente
    (mesmo critério do root do projeto: symlink em qualquer pai nega)."""
    p = Path(raw)
    current = Path(p.absolute().parts[0])
    for part in p.absolute().parts[1:]:
        current = current / part
        if is_link(current):
            raise ValueError("symlink no caminho do Drive não é aceito")
    resolved = p.resolve()
    if not resolved.is_dir():
        raise ValueError("pasta do Drive inexistente: " + str(resolved))
    return resolved


def _copy_exclusive(src: Path, dst: Path) -> str:
    """Cópia O_EXCL: se o destino aparecer depois do exists(), falha em vez
    de sobrescrever. Retorna o sha256 dos bytes gravados no destino."""
    digest = hashlib.sha256()
    fd = os.open(str(dst), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as out, src.open("rb") as inp:
            while True:
                chunk = inp.read(COPY_CHUNK)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
    except BaseException:
        dst.unlink(missing_ok=True)  # cópia parcial não fica para trás
        raise
    return digest.hexdigest()


def main(root, drive_dir, sources, work_root=None, work_dbs=(), local_only=False):
    root = Path(root).resolve()
    # valida o destino ANTES de criar qualquer coisa: destino ruim = nada feito
    dest = _checked_drive_dir(drive_dir)
    staging = root / "backups"
    # fontes relativas são relativas a --root, nunca ao cwd do chamador
    agora = int(time.time())
    fontes = [root / s for s in sources]
    # v22x37zj (decisão registrada): um sqlite por conta; o <stem>-real<sufixo>
    # irmao de cada fonte sqlite entra junto (so se existir).
    for _f in list(fontes):
        if _f.suffix in ('.sqlite', '.sqlite3', '.db') and not _f.stem.endswith('-real'):
            _r = _f.with_name(_f.stem + '-real' + _f.suffix)
            if _r.is_file() and _r not in fontes:
                fontes.append(_r)
    stage_tmp = None
    if work_root is not None:
        # v22x37u: ops/ (legado + _dias), agents-memory, pair-memory e os
        # sqlite de memoria/pesos (snapshot consistente) entram cifrados.
        from engine.ops.backup_fontes import prepara_fontes
        prep = prepara_fontes(work_root, root, work_dbs=work_dbs, agora=agora)
        fontes += prep['fontes']
        stage_tmp = prep['stage']
        if prep['excluidos']:
            print('backup: %d arquivo(s) fora do backup (nome sensivel, tipo '
                  'ou tamanho)' % len(prep['excluidos']))
    try:
        # --local-only (o dono 28/11): destination='local' pula a API do Drive e fica
        # registrado no manifesto externo; sem a flag, o default do create_backup.
        _kw = {'destination': 'local'} if local_only else {}
        manifest = create_backup(fontes, root, staging, now=agora, **_kw)
    finally:
        if stage_tmp is not None:
            # bundles e snapshots sao copias temporarias: o .enc ja os tem
            import shutil
            shutil.rmtree(stage_tmp, ignore_errors=True)
    names = (manifest["file"], manifest["file"].replace(".enc", ".manifest.json"))
    copied = []
    for name in names:
        src = staging / name
        target = dest / name
        written = _copy_exclusive(src, target)
        if written != hashlib.sha256(src.read_bytes()).hexdigest():
            target.unlink(missing_ok=True)
            raise ValueError("cópia diverge do original: " + name)
        copied.append(target)
    # prova de integridade da CÓPIA cifrada (não do envio ao Drive)
    _decrypt(copied[0], _password())
    print(f"backup: par {manifest['file']} copiado e verificado em {dest} "
          f"(cópia local; sync com o Drive é do cliente de desktop dele, "
          f"não verificado aqui)")
    return manifest


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--root', required=True)
    p.add_argument('--drive-dir', required=True,
                   help='pasta local sincronizada do Drive privado do dono')
    p.add_argument('--sources', nargs='*', default=[],
                   help='caminhos relativos ao root (.db/.csv/.json/...)')
    p.add_argument('--work-root', help='work do motor DEMO (ops, memorias)')
    p.add_argument('--work-db', nargs='*', default=[],
                   help='sqlite de memoria/pesos a copiar por snapshot')
    p.add_argument('--local-only', action='store_true',
                   help='so copia local: NAO tenta a API do Drive (destination=local)')
    a = p.parse_args()
    if not a.sources and not a.work_root:
        p.error('--sources ou --work-root e obrigatorio')
    main(a.root, a.drive_dir, a.sources, work_root=a.work_root,
         work_dbs=a.work_db, local_only=a.local_only)
