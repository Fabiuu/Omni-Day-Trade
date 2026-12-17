"""Updater do Omni Day Trade via GitHub Releases (privado ou publico).

decisão registrada: instalador Inno + updater via GitHub
Releases + icone, setup no Drive. ADITIVO: este modulo nao e importado
por nada do motor; roda como script no PC instalado.

Fluxo (somente DEMO, sem segredos no codigo):
1. GET https://api.github.com/repos/<repo>/releases/latest
2. Compara tag_name (vX.Y.Z) com o VERSION instalado.
3. Se mais novo: baixa o asset .exe do setup + o SHA256SUMS, confere o
   sha256 do setup contra o SHA256SUMS e so entao executa o setup em
   modo silencioso (/VERYSILENT /NORESTART /CLOSEAPPLICATIONS).
4. Token (repo privado) vem SOMENTE da env OMNIDAYT_GH_TOKEN; sem ela
   tenta anonimo (repo publico). Nunca grava o token em disco.

Funcoes puras (sem IO/rede) sao cobertas por tests/test_installer_updater.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

API_BASE = 'https://api.github.com'
USER_AGENT = 'omni-dayt-updater'
TIMEOUT_S = 30

_TAG_RE = re.compile(r'^v?(\d+)\.(\d+)\.(\d+)$')


class UpdaterError(Exception):
    """Falha esperada do updater (rede, formato, hash). Mensagem ASCII."""


def version_tuple(texto):
    """'v1.2.3' ou '1.2.3' -> (1, 2, 3). ValueError se formato invalido."""
    m = _TAG_RE.match((texto or '').strip())
    if not m:
        raise ValueError('versao invalida: %r' % (texto,))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def is_newer(tag_remota, versao_local):
    """True se tag_remota (vX.Y.Z) e estritamente mais nova que versao_local."""
    return version_tuple(tag_remota) > version_tuple(versao_local)


def parse_sha256sums(texto, nome_arquivo):
    """Retorna o sha256 hex do arquivo `nome_arquivo` num texto formato
    '<hash>  <nome>' (sha256sum GNU). None se o arquivo nao consta."""
    alvo = nome_arquivo.replace('\\', '/').split('/')[-1]
    for linha in (texto or '').splitlines():
        linha = linha.strip()
        if not linha or linha.startswith('#'):
            continue
        partes = linha.split()
        if len(partes) != 2:
            continue
        digest, nome = partes
        nome = nome.lstrip('*').replace('\\', '/').split('/')[-1]
        if nome == alvo:
            return digest.lower()
    return None


def verify_sha256(caminho, esperado_hex):
    """True se o sha256 do arquivo confere com esperado_hex (case-insensitive)."""
    h = hashlib.sha256()
    with open(caminho, 'rb') as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b''):
            h.update(bloco)
    return h.hexdigest().lower() == (esperado_hex or '').lower()


def pick_assets(release):
    """Do JSON do release, retorna (setup_url, setup_nome, sums_url).
    UpdaterError se faltar o .exe do setup ou o SHA256SUMS."""
    setup = None
    sums = None
    for asset in release.get('assets') or []:
        nome = asset.get('name') or ''
        url = asset.get('browser_download_url') or ''
        if not url:
            continue
        if nome.lower() == 'sha256sums.txt' or nome.lower() == 'sha256sums':
            sums = url
        elif nome.lower().endswith('.exe') and 'setup' in nome.lower():
            setup = (url, nome)
    if setup is None:
        raise UpdaterError('release sem asset de setup .exe')
    if sums is None:
        raise UpdaterError('release sem SHA256SUMS')
    return setup[0], setup[1], sums


def _http_get(url, token=None, aceito_json=False):
    req = urllib.request.Request(url)
    req.add_header('User-Agent', USER_AGENT)
    if aceito_json:
        req.add_header('Accept', 'application/vnd.github+json')
    if token:
        req.add_header('Authorization', 'Bearer %s' % token)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return resp.read()
    except OSError as exc:
        raise UpdaterError('falha de rede no updater: %s' % exc.__class__.__name__)


def fetch_latest_release(repo, token=None):
    dados = _http_get('%s/repos/%s/releases/latest' % (API_BASE, repo),
                      token=token, aceito_json=True)
    try:
        return json.loads(dados.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise UpdaterError('resposta da API do GitHub nao e JSON')


def check_and_update(repo, install_dir, *, token=None, log=print):
    """Retorna 0 sem atualizacao ou apos lancar o setup; 1 em falha."""
    versao_path = os.path.join(install_dir, 'VERSION')
    try:
        with open(versao_path, 'r', encoding='utf-8') as f:
            versao_local = f.read().strip()
    except OSError:
        raise UpdaterError('VERSION ausente em %s' % install_dir)
    release = fetch_latest_release(repo, token=token)
    tag = release.get('tag_name') or ''
    if not is_newer(tag, versao_local):
        log('sem atualizacao: instalado %s, remoto %s' % (versao_local, tag))
        return 0
    log('atualizacao disponivel: %s -> %s' % (versao_local, tag))
    setup_url, setup_nome, sums_url = pick_assets(release)
    tmp = tempfile.mkdtemp(prefix='omni-update-')
    setup_path = os.path.join(tmp, setup_nome)
    with open(setup_path, 'wb') as f:
        f.write(_http_get(setup_url, token=token))
    sums_txt = _http_get(sums_url, token=token).decode('utf-8', 'replace')
    esperado = parse_sha256sums(sums_txt, setup_nome)
    if esperado is None:
        raise UpdaterError('SHA256SUMS sem entrada para %s' % setup_nome)
    if not verify_sha256(setup_path, esperado):
        raise UpdaterError('sha256 do setup NAO confere; abortado')
    log('sha256 ok; executando setup silencioso')
    subprocess.Popen([setup_path, '/VERYSILENT', '/NORESTART',
                      '/CLOSEAPPLICATIONS'])
    return 0


ARQ_DISPONIVEL = 'update-disponivel.json'


def checar_disponivel(repo, install_dir, *, token=None, agora=None,
                      fetch=None):
    """Checagem SOMENTE LEITURA (pacote 7): consulta a ultima release e
    grava work\\update-disponivel.json {status, versao, atual, ts} quando ha
    versao mais nova; sem versao nova remove o arquivo. NAO baixa asset,
    NAO executa setup, NAO toca em update-status.json. Retorna o dict
    gravado ou None. Erro de rede/formato levanta UpdaterError (o chamador
    nao mexe no arquivo anterior)."""
    import time as _time
    versao_path = os.path.join(install_dir, 'VERSION')
    try:
        with open(versao_path, 'r', encoding='utf-8') as f:
            atual = f.read().strip()
    except OSError:
        raise UpdaterError('VERSION ausente em %s' % install_dir)
    release = (fetch or fetch_latest_release)(repo, token=token)
    tag = (release or {}).get('tag_name') or ''
    try:
        nova = is_newer(tag, atual)
    except ValueError:
        raise UpdaterError('tag de release invalida')
    work = os.path.join(install_dir, 'work')
    alvo = os.path.join(work, ARQ_DISPONIVEL)
    if not nova:
        if os.path.exists(alvo):
            os.remove(alvo)
        return None
    dados = {'status': 'disponivel', 'versao': tag.lstrip('v'),
             'atual': atual,
             'ts': int(agora if agora is not None else _time.time())}
    os.makedirs(work, exist_ok=True)
    tmp = alvo + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(json.dumps(dados))
    os.replace(tmp, alvo)
    return dados


def pick_zip_assets(release):
    """(zip_url, zip_nome, sums_url) do release com o zip de staging
    omni-update-X.Y.Z-<sha8>.zip + SHA256SUMS. UpdaterError se faltar."""
    zip_a = sums = None
    for a in release.get('assets') or []:
        nome = a.get('name') or ''
        if re.match(r'^omni-update-\d+\.\d+\.\d+-[0-9a-f]{8}\.zip$', nome):
            zip_a = a
        elif nome.upper().startswith('SHA256SUMS'):
            sums = a
    if zip_a is None or sums is None:
        raise UpdaterError('release sem zip de staging ou SHA256SUMS')
    return (zip_a.get('url') or zip_a.get('browser_download_url'),
            zip_a['name'],
            sums.get('url') or sums.get('browser_download_url'))


def check_and_update_zip(repo, install_dir, *, token, hooks, log=print):
    """Update in-place via zip de staging (installer\\update_inplace.py).
    token: do COFRE (update_inplace.token_do_cofre), nunca de arquivo.
    hooks: dict com parar/iniciar/smoke reais (sem eles = falha fechada)."""
    import update_inplace as ui
    for k in ('parar', 'iniciar', 'smoke'):
        if not callable((hooks or {}).get(k)):
            raise UpdaterError('hook_%s_ausente (falha fechada)' % k)
    versao_path = os.path.join(install_dir, 'VERSION')
    try:
        with open(versao_path, 'r', encoding='utf-8') as f:
            versao_local = f.read().strip()
    except OSError:
        raise UpdaterError('VERSION ausente em %s' % install_dir)
    release = fetch_latest_release(repo, token=token)
    tag = release.get('tag_name') or ''
    if not is_newer(tag, versao_local):
        log('sem atualizacao: instalado %s, remoto %s' % (versao_local, tag))
        return 0
    zip_url, zip_nome, sums_url = pick_zip_assets(release)
    tmp = tempfile.mkdtemp(prefix='omni-update-')
    zip_path = os.path.join(tmp, zip_nome)
    with open(zip_path, 'wb') as f:
        f.write(_http_get(zip_url, token=token))
    sums = _http_get(sums_url, token=token).decode('utf-8', 'replace')
    esperado = parse_sha256sums(sums, zip_nome)
    if esperado is None:
        raise UpdaterError('SHA256SUMS sem entrada para %s' % zip_nome)
    try:
        r = ui.aplica_zip(install_dir, zip_path, esperado,
                          parar=hooks['parar'], iniciar=hooks['iniciar'],
                          smoke=hooks['smoke'], log=log)
    except ui.UpdateError as exc:
        raise UpdaterError('update recusado: %s' % exc)
    log('update: %s (commit %s)' % (r['status'], r['commit_novo'][:8]))
    obj = (hooks or {}).get('objeto')
    if r['status'] == 'atualizado' and obj is not None:
        obj.registra_atualizado(
            open(os.path.join(install_dir, 'VERSION'), encoding='utf-8')
            .read().strip(), r['commit_novo'])
    return 0 if r['status'] == 'atualizado' else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description='Updater Omni Day Trade (GitHub Releases)')
    # Canal oficial de release publico (documentado); usuario pode
    # apontar para outro repo via --repo ou ODT_UPDATER_REPO.
    ap.add_argument('--repo', default=os.getenv(
        'ODT_UPDATER_REPO', 'Fabiuu/Omni-Day-Trade'))
    ap.add_argument('--install-dir', required=True)
    ap.add_argument('--modo', choices=('setup', 'zip'), default='setup',
                    help='setup = Inno silencioso (padrao, inalterado); '
                         'zip = update in-place com backup e rollback')
    ap.add_argument('--checar', action='store_true',
                    help='so verifica se ha versao nova e grava '
                         'work\\update-disponivel.json; nao baixa nem instala')
    args = ap.parse_args(argv)
    if args.checar:
        return _main_checar(args)
    if args.modo == 'zip':
        return _main_zip(args)
    token = os.environ.get('OMNIDAYT_GH_TOKEN') or None
    try:
        return check_and_update(args.repo, args.install_dir, token=token)
    except UpdaterError as exc:
        print('updater: %s' % exc)
        return 1


def _main_checar(args):
    """Token SO do cofre do Windows (mesmo caminho do modo zip)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for extra in (here, os.path.join(args.install_dir, 'app')):
        if extra not in sys.path:
            sys.path.insert(0, extra)
    import update_inplace as ui
    try:
        r = checar_disponivel(args.repo, args.install_dir,
                              token=ui.token_do_cofre())
    except UpdaterError as exc:
        print('updater: %s' % exc)
        return 1
    print('atualizacao disponivel: %s' % r['versao'] if r
          else 'sem atualizacao')
    return 0


def _main_zip(args):
    """Token SO do cofre do Windows (nunca env/arquivo)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for extra in (here, os.path.join(args.install_dir, 'app')):
        if extra not in sys.path:
            sys.path.insert(0, extra)
    import update_hooks as uh
    import update_inplace as ui
    token = ui.token_do_cofre()
    hooks = uh.cria_hooks(args.install_dir)
    try:
        return check_and_update_zip(args.repo, args.install_dir, token=token,
                                    hooks=hooks)
    except UpdaterError as exc:
        print('updater: %s' % exc)
        return 1


if __name__ == '__main__':
    sys.exit(main())
