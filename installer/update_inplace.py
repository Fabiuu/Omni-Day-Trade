"""Update in-place do Omni Day Trade (v22x37z, decisão registrada).

Troca SO o codigo (app\\, painel\\, COMMIT, VERSION, evidence\\,
llm-labels.json), com parada limpa, backup datado, troca do app\\ INTEIRO
(arquivo removido entre versoes some de verdade), smoke e rollback.
NUNCA toca work\\, data\\, o cofre (keyring) nem a pasta de backup do
usuario. Nao mexe no gate: o MANIFEST/evidencia do payload novo e o que o
launcher valida na subida, como hoje.

Tudo que depende do Windows entra por callback injetado (parar, iniciar,
smoke), para ser testado em diretorio simulado. O que so se prova no
Windows: parada limpa real do motor/tray, rename de diretorio com arquivo
aberto, smoke com o python embed, e o keyring real.

Token do repo privado: so do cofre (keyring do Windows) via
token_do_cofre(); nunca de arquivo, nunca gravado, nunca em log.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

# Itens de CODIGO trocados. work\, data\ e o resto NUNCA entram aqui.
DIRS_CODIGO = ('app', 'painel')
ARQS_CODIGO = ('COMMIT', 'VERSION', 'llm-labels.json')
DIRS_CODIGO_EXTRA = ('evidence',)
PRESERVADOS = ('work', 'data')
SERVICO_TOKEN_REPO = 'OmniDayTrade/GitHubTokenRepo'
USUARIO_TOKEN_REPO = 'github-release'
_SHA40 = re.compile(r'^[0-9a-f]{40}$')


class UpdateError(Exception):
    """Falha esperada do update. Mensagem ASCII, sem dados sensiveis."""


def token_do_cofre(ler=None):
    """Token do repo privado SOMENTE do cofre. None se ausente ou erro."""
    try:
        if ler is None:
            from engine.application import windows_credential as cred
            ler = cred.ler_credencial
        v = ler(SERVICO_TOKEN_REPO)
    except Exception:
        return None
    return v if type(v) is str and v.strip() else None


def hash_arvore(raiz):
    """{rel: sha256} de todos os arquivos sob raiz (posix). Dir ausente = {}."""
    raiz = Path(raiz)
    out = {}
    if not raiz.is_dir():
        return out
    for dp, _d, files in os.walk(raiz):
        for nome in files:
            p = Path(dp) / nome
            out[p.relative_to(raiz).as_posix()] = hashlib.sha256(
                p.read_bytes()).hexdigest()
    return out


def confere_manifesto_staging(staging):
    """MANIFEST do app novo bate com o staging (commit + conjunto exato +
    sha256), antes de tocar a instalacao. Mesmo formato do build."""
    app = Path(staging) / 'app'
    man = app / 'MANIFEST.sha256'
    if not man.is_file():
        raise UpdateError('staging_sem_manifest')
    commit = None
    esperado = {}
    for linha in man.read_text(encoding='utf-8').splitlines():
        if linha.startswith('commit: '):
            commit = linha.split(':', 1)[1].strip()
            continue
        m = re.match(r'^([0-9a-f]{64})  \./(.+)$', linha)
        if m:
            esperado[m.group(2)] = m.group(1)
    if commit is None or _SHA40.match(commit) is None or not esperado:
        raise UpdateError('staging_manifest_invalido')
    reais = {k: v for k, v in hash_arvore(app).items()
             if k != 'MANIFEST.sha256'
             and not ({'__pycache__', '.pytest_cache'}
                      & set(k.split('/')))}
    if reais != esperado:
        raise UpdateError('staging_manifest_diverge')
    cm = Path(staging) / 'COMMIT'
    if not cm.is_file() or cm.read_text(encoding='utf-8').strip() != commit:
        raise UpdateError('staging_commit_diverge')
    if not (Path(staging) / 'evidence' / 'dry-evidence.json').is_file():
        raise UpdateError('staging_sem_evidencia')
    return commit


def _itens_codigo(raiz):
    raiz = Path(raiz)
    nomes = list(DIRS_CODIGO) + list(DIRS_CODIGO_EXTRA) + list(ARQS_CODIGO)
    return [n for n in nomes if (raiz / n).exists()]


def _copia(origem, destino):
    origem, destino = Path(origem), Path(destino)
    if origem.is_dir():
        shutil.copytree(origem, destino)
    else:
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(origem, destino)


def faz_backup(install_dir, agora=None):
    """Copia os itens de codigo para update-backups\\<UTC>\\ . Nunca copia
    work\\ nem data\\. Retorna o diretorio do backup."""
    inst = Path(install_dir)
    t = time.strftime('%Y%m%d-%H%M%S', time.gmtime(agora or time.time()))
    bk = inst / 'update-backups' / t
    n = 1
    while bk.exists():
        n += 1
        bk = inst / 'update-backups' / ('%s-%d' % (t, n))
    bk.mkdir(parents=True)
    itens = _itens_codigo(inst)
    for nome in itens:
        _copia(inst / nome, bk / nome)
    return bk, itens


def _remove(p):
    p = Path(p)
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    elif p.exists() or p.is_symlink():
        p.unlink()


def restaura_backup(install_dir, bk, itens):
    """Rollback: volta os itens de codigo do backup. Itens que o update
    novo criou e o backup nao tinha sao removidos."""
    inst = Path(install_dir)
    bk = Path(bk)
    todos = list(DIRS_CODIGO) + list(DIRS_CODIGO_EXTRA) + list(ARQS_CODIGO)
    for nome in todos:
        if nome in itens:
            _remove(inst / nome)
            _copia(bk / nome, inst / nome)
        else:
            _remove(inst / nome)


def aplica_update(install_dir, staging, *, parar, iniciar, smoke,
                  log=print, agora=None):
    """Retorna dict(status, commit_novo, backup). status: 'atualizado' ou
    'rollback'. UpdateError se nem chegou a tocar a instalacao.

    parar(install_dir): parada limpa (sem force kill); deve levantar se nao
      parou. iniciar(install_dir): sobe de novo. smoke(install_dir) -> True
      se o app novo passa (import do runner, manifesto, gate com a evidencia
      nova). Qualquer falha depois do backup = rollback + iniciar versao
      anterior."""
    inst = Path(install_dir)
    if not inst.is_dir():
        raise UpdateError('install_dir_ausente')
    for nome in PRESERVADOS:
        if (Path(staging) / nome).exists():
            raise UpdateError('staging_nao_pode_levar_%s' % nome)
    commit = confere_manifesto_staging(staging)
    try:
        parar(str(inst))
    except Exception as exc:
        # nada foi trocado: religa como estava (melhor esforco) e aborta
        try:
            iniciar(str(inst))
        except Exception as exc2:
            log('religar_falhou:%s' % exc2.__class__.__name__)
        raise UpdateError('parada_falhou:%s' % exc.__class__.__name__)
    bk, itens = faz_backup(inst, agora=agora)
    log('backup em %s' % bk.name)
    motivo = None
    try:
        for nome in DIRS_CODIGO + DIRS_CODIGO_EXTRA + ARQS_CODIGO:
            _remove(inst / nome)
            if (Path(staging) / nome).exists():
                _copia(Path(staging) / nome, inst / nome)
        if not smoke(str(inst)):
            motivo = 'smoke_falhou'
    except Exception as exc:
        motivo = 'troca_falhou:%s' % exc.__class__.__name__
    if motivo is not None:
        restaura_backup(inst, bk, itens)
        log('rollback: %s' % motivo)
        try:
            iniciar(str(inst))
        except Exception as exc:
            log('subida_pos_rollback_falhou:%s' % exc.__class__.__name__)
        return {'status': 'rollback', 'motivo': motivo, 'backup': str(bk),
                'commit_novo': commit}
    try:
        iniciar(str(inst))
    except Exception as exc:
        log('subida_falhou:%s' % exc.__class__.__name__)
    return {'status': 'atualizado', 'motivo': None, 'backup': str(bk),
            'commit_novo': commit}


# ---- zip de staging (opcao a, decisão registrada) -------------------------
NOME_ZIP_RE = re.compile(r'^omni-update-(\d+\.\d+\.\d+)-([0-9a-f]{8})\.zip$')
TOPO_PERMITIDO = frozenset(DIRS_CODIGO + DIRS_CODIGO_EXTRA + ARQS_CODIGO)
ZIP_MAX_BYTES = 1_500_000_000
ZIP_MAX_ARQS = 200_000


def monta_staging_zip(payload_dir, saida_zip):
    """Monta o zip de staging a partir do payload do build (so itens de
    codigo; nunca work\\ nem data\\). Retorna o sha256 do zip."""
    payload = Path(payload_dir)
    itens = _itens_codigo(payload)
    if 'app' not in itens or 'COMMIT' not in itens:
        raise UpdateError('payload_sem_app_ou_commit')
    with zipfile.ZipFile(saida_zip, 'w', zipfile.ZIP_DEFLATED) as z:
        for nome in itens:
            alvo = payload / nome
            if alvo.is_dir():
                for dp, _d, files in os.walk(alvo):
                    for f in sorted(files):
                        p = Path(dp) / f
                        z.write(p, p.relative_to(payload).as_posix())
            else:
                z.write(alvo, nome)
    return hashlib.sha256(Path(saida_zip).read_bytes()).hexdigest()


def extrai_zip_seguro(zip_path, destino):
    """Extrai so entradas de codigo, recusando caminho absoluto, '..',
    barra invertida, topo desconhecido (work, data, ...) e zip bomba."""
    destino = Path(destino).resolve()
    total = 0
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
        if len(infos) > ZIP_MAX_ARQS:
            raise UpdateError('zip_arquivos_demais')
        for i in infos:
            nome = i.filename
            if (nome.startswith('/') or '\\' in nome or ':' in nome
                    or '..' in nome.split('/')):
                raise UpdateError('zip_caminho_invalido')
            if nome.split('/')[0] not in TOPO_PERMITIDO:
                raise UpdateError('zip_topo_nao_permitido')
            if (i.external_attr >> 16) & 0o170000 == 0o120000:
                raise UpdateError('zip_link_simbolico')
            total += i.file_size
            if total > ZIP_MAX_BYTES:
                raise UpdateError('zip_grande_demais')
        for i in infos:
            alvo = (destino / i.filename).resolve()
            if destino not in alvo.parents and alvo != destino:
                raise UpdateError('zip_caminho_invalido')
            if i.is_dir():
                alvo.mkdir(parents=True, exist_ok=True)
                continue
            alvo.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, open(alvo, 'wb') as dst:
                shutil.copyfileobj(src, dst)
    return destino


def aplica_zip(install_dir, zip_path, sha256_esperado, *, parar, iniciar,
               smoke, log=print, agora=None):
    """Confere o sha256 do zip, extrai em staging temporario FORA do
    install e aplica com aplica_update (backup + rollback)."""
    h = hashlib.sha256(Path(zip_path).read_bytes()).hexdigest()
    if type(sha256_esperado) is not str or h != sha256_esperado.lower():
        raise UpdateError('zip_sha256_nao_confere')
    stg = Path(tempfile.mkdtemp(prefix='omni-staging-'))
    try:
        extrai_zip_seguro(zip_path, stg)
        return aplica_update(install_dir, stg, parar=parar, iniciar=iniciar,
                             smoke=smoke, log=log, agora=agora)
    finally:
        shutil.rmtree(stg, ignore_errors=True)
