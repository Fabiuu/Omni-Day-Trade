"""Fontes de aprendizado e historico para o backup cifrado (v22x37u).

Junta, em bundles ndjson, tudo que o motor DEMO aprendeu e registrou no
work_root: ops/ (legado plano + _dias, recursivo), agents-memory/ e
pair-memory/. Os bancos sqlite (memoria e pesos dos agentes) sao copiados por
snapshot consistente (API de backup online do sqlite, leitura somente) para o
staging. O create_backup cifra o resultado como qualquer outra fonte (.enc).
Nao entra segredo: nomes com marcadores sensiveis sao recusados e listados.

Restauracao: restaura_fontes() decifra com verify_restore e reexpande os
bundles no layout original, conferindo o sha256 de cada arquivo.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import zlib
from pathlib import Path

from engine.ops.backup import (ALLOWED_SUFFIXES, SECRET_MARKERS, ONLINE_SUFFIX,
                               verify_restore)
from engine.ops.linkguard import is_link

GRUPOS = ('ops', 'agents-memory', 'pair-memory', 'legado')
BUNDLE_MAX_BYTES = 48_000_000
ARQ_MAX_BYTES = 8_000_000
VOTES_MAX_BYTES = 150_000_000
SUBDIR = 'backups-fontes'


def _sensivel(nome):
    baixo = nome.lower()
    return baixo.startswith('.env') or any(m in baixo for m in SECRET_MARKERS)


def _votes(work_root, excluidos):
    """votes-*.jsonl na raiz do work: historico de decisoes (aprendizado)."""
    base = Path(work_root)
    if not base.is_dir():
        return
    for p in sorted(base.glob('votes-*.jsonl')):
        rel = p.relative_to(work_root).as_posix()
        if is_link(p) or not p.is_file():
            excluidos.append(dict(rel=rel, motivo='nao_regular'))
        elif p.stat().st_size > VOTES_MAX_BYTES:
            excluidos.append(dict(rel=rel, motivo='acima_do_limite'))
        else:
            yield rel, p


LOGS_SUFFIXES = frozenset({'.log', '.jsonl', '.txt'})
LOGS_JANELA_S = 24 * 3600
LOGS_MAX_BYTES = 8_000_000


def _logs_do_dia(work_root, excluidos, agora):
    """Logs do dia (o dono 28/11): *.log/.jsonl/.txt na raiz do work e em
    logs/, alterados nas ultimas 24 h. Mesmas recusas: symlink, nome
    sensivel, tamanho. votes-*.jsonl ja tem grupo proprio (nao duplica)."""
    base = Path(work_root)
    pastas = [base]
    if (base / 'logs').is_dir() and not is_link(base / 'logs'):
        pastas.append(base / 'logs')
    for pasta in pastas:
        for p in sorted(pasta.iterdir()):
            rel = p.relative_to(work_root).as_posix()
            if (p.suffix not in LOGS_SUFFIXES or p.name.startswith('votes-')
                    or p.is_dir()):
                continue
            if is_link(p) or not p.is_file():
                excluidos.append(dict(rel=rel, motivo='nao_regular'))
            elif _sensivel(p.name):
                excluidos.append(dict(rel=rel, motivo='nome_sensivel'))
            elif p.stat().st_size > LOGS_MAX_BYTES:
                excluidos.append(dict(rel=rel, motivo='acima_do_limite'))
            elif agora - p.stat().st_mtime <= LOGS_JANELA_S:
                yield rel, p


def _arquivos(work_root, grupo, excluidos):
    base = Path(work_root) / grupo
    if not base.is_dir() or is_link(base):
        return
    for atual, dirs, nomes in os.walk(base, followlinks=False):
        dirs[:] = sorted(d for d in dirs
                         if not is_link(Path(atual) / d))
        for nome in sorted(nomes):
            p = Path(atual) / nome
            rel = p.relative_to(work_root).as_posix()
            if is_link(p) or not p.is_file():
                excluidos.append(dict(rel=rel, motivo='nao_regular'))
            elif _sensivel(nome):
                excluidos.append(dict(rel=rel, motivo='nome_sensivel'))
            elif p.suffix not in ALLOWED_SUFFIXES:
                excluidos.append(dict(rel=rel, motivo='tipo_fora_da_allowlist'))
            elif p.stat().st_size > ARQ_MAX_BYTES:
                excluidos.append(dict(rel=rel, motivo='acima_do_limite'))
            else:
                yield rel, p


def snapshot_sqlite(db_path, destino):
    """Copia consistente de um sqlite vivo (leitura somente)."""
    src = sqlite3.connect(Path(db_path).resolve().as_uri() + '?mode=ro',
                          uri=True)
    dst = sqlite3.connect(str(destino))
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    return Path(destino)


def prepara_fontes(work_root, project_root, *, work_dbs=(), agora=0):
    """Retorna dict(fontes=[Path...], excluidos=[...], arquivos=N).
    As fontes ficam em <project_root>/backups-fontes/<agora>/ (dentro do
    root, como o create_backup exige)."""
    work_root = Path(work_root)
    stage = Path(project_root) / SUBDIR / str(int(agora))
    stage.mkdir(parents=True, exist_ok=False)
    excluidos, fontes, total = [], [], 0
    # logs do dia: opt-in ODT_BACKUP_LOGS=1 (ligado no ambiente da task de
    # backup; padrao OFF mantem o comportamento e as contagens anteriores)
    grupos = GRUPOS + ('votes',)
    if os.environ.get('ODT_BACKUP_LOGS') == '1':
        grupos += ('logs',)
    for grupo in grupos:
        seq, atual, tam, fh = 0, None, 0, None
        if grupo == 'votes':
            fonte = _votes(work_root, excluidos)
        elif grupo == 'logs':
            fonte = _logs_do_dia(work_root, excluidos, agora)
        else:
            fonte = _arquivos(work_root, grupo, excluidos)
        try:
            for rel, p in fonte:
                data = p.read_bytes()
                # compressao zlib dentro do bundle; sha256 do ORIGINAL
                linha = json.dumps(dict(
                    rel=rel, sha256=hashlib.sha256(data).hexdigest(),
                    z=1, b64=base64.b64encode(
                        zlib.compress(data, 6)).decode('ascii')),
                    sort_keys=True) + '\n'
                if fh is None or tam + len(linha) > BUNDLE_MAX_BYTES:
                    if fh is not None:
                        fh.close()
                    seq += 1
                    atual = stage / ('bundle-%s-%04d.ndjson' % (grupo, seq))
                    fh = atual.open('w', encoding='ascii')
                    fontes.append(atual)
                    tam = 0
                fh.write(linha)
                tam += len(linha)
                total += 1
        finally:
            if fh is not None:
                fh.close()
    for db in work_dbs:
        db = Path(db)
        if not db.is_file():
            excluidos.append(dict(rel=db.name, motivo='db_ausente'))
            continue
        snap = stage / ('snap-%s' % db.name)
        snapshot_sqlite(db, snap)
        fontes.append(snap)
    return dict(fontes=fontes, excluidos=excluidos, arquivos=total,
                stage=stage)


def restaura_fontes(enc_path, project_root, dest_dir, work_destino):
    """Restaura o .enc em dest_dir (vazio) e reexpande os bundles em
    work_destino (vazio ou inexistente), no layout original do work_root."""
    out = verify_restore(enc_path, project_root, dest_dir)
    work_destino = Path(work_destino)
    if work_destino.exists() and any(work_destino.iterdir()):
        raise ValueError('work_destino nao vazio: restore nunca sobrescreve')
    work_destino.mkdir(parents=True, exist_ok=True)
    escritos, dbs = 0, []
    for rel in out['restored']:
        p = Path(dest_dir) / rel
        if p.name.startswith('bundle-') and p.suffix == '.ndjson':
            for linha in p.read_text(encoding='ascii').splitlines():
                item = json.loads(linha)
                data = base64.b64decode(item['b64'])
                if item.get('z'):
                    data = zlib.decompress(data)
                if hashlib.sha256(data).hexdigest() != item['sha256']:
                    raise ValueError('bundle corrompido: sha256 diverge')
                alvo = (work_destino / item['rel']).resolve()
                if work_destino.resolve() not in alvo.parents:
                    raise ValueError('caminho fora do destino')
                if alvo.exists():
                    raise ValueError('overwrite recusado no restore')
                alvo.parent.mkdir(parents=True, exist_ok=True)
                alvo.write_bytes(data)
                escritos += 1
        elif p.name.startswith('snap-'):
            dbs.append(p)
    return dict(arquivos=escritos, dbs=dbs, restored=out['restored'])
