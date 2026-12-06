"""T4 ci/config (checklist v5, secao "Testes e CI"): config de CI.

Quatro pecas, travadas aqui:

1) Vercel ignoreCommand (web/scripts/ignore-build.mjs, ligado por
   web/vercel.json): a Vercel so cria preview se web/ mudar E o PR nao
   for rascunho; producao sempre constroi. Exit 0 = pula o build,
   exit 1 = constroi (convencao da Vercel). Fail-safe: qualquer duvida
   ou erro -> CONSTROI. Pular um preview necessario e o erro grave;
   construir a toa so custa um build. O draft so existe na API do
   GitHub (a Vercel expoe so VERCEL_GIT_PULL_REQUEST_ID); o repo e
   publico, entao a consulta e sem token, com rate limit de 60/h por
   IP — se a API falhar, constroi. O cheque de web/ (git diff local,
   sem rede) e o que faz o grosso da economia.

2) Dependabot agrupado semanal (.github/dependabot.yml, ja existia
   desde #34): schedule weekly e um grupo minor+patch por ecossistema
   (pip, github-actions, npm). Sem o grupo, cada dependencia vira um
   PR separado por semana.

3) Template de PR (.github/pull_request_template.md, ja existia
   desde #34): a linha de PII estava truncada ("Verificado com" sem
   nada depois) e faltava o B=0 lido no junit, que e o gate de merge.

4) git.deploymentEnabled (web/vercel.json, limite de 100 deploys/dia,
   2026-12-06): objeto branch -> bool, sintaxe minimatch, nao
   especificado = true. As branches que nunca precisam de preview
   (wip/**, release-please--**, motor/**, analysis/**, stake-*,
   fix/**, ci/**, tests/**) nem criam o deployment — diferente do
   ignoreCommand, que cria e cancela o build (o cancelado ainda conta
   no limite). So regras false: uma branch que case com uma regra true
   deploya (doc oficial). Main e web/**, ui/** seguem com o default
   true.

Os testes de comportamento do ignore-build rodam o script Node de
verdade (subprocess) num repo git temporario e, para o cheque de
draft, contra um stub HTTP local (IGNORE_BUILD_GITHUB_API_BASE):
nada aqui depende de rede externa. Sem node ou sem git o teste FALHA
ALTO (sem skip)."""
import contextlib
import http.server
import json
import os
import pathlib
import shutil
import subprocess
import threading

RAIZ = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / 'web' / 'scripts' / 'ignore-build.mjs'


def _ler_dependabot():
    import yaml  # ImportError = falha alta, de proposito
    return yaml.safe_load(
        (RAIZ / '.github' / 'dependabot.yml').read_text(encoding='utf-8'))


def test_vercel_json_tem_ignore_command():
    import json as _json
    doc = _json.loads((RAIZ / 'web' / 'vercel.json').read_text(encoding='utf-8'))
    assert doc.get('ignoreCommand') == 'node scripts/ignore-build.mjs', (
        'vercel.json sem ignoreCommand para o script do T4: '
        + repr(doc.get('ignoreCommand')))


# --- git.deploymentEnabled (limite de 100 deploys/dia, 2026-12-06) ---
# O ignoreCommand cria o deployment e cancela o build; o deployment
# cancelado ainda conta no limite de deployments created. O
# git.deploymentEnabled (doc oficial: vercel.json, objeto branch ->
# bool, sintaxe minimatch, nao especificado = true) impede a CRIACAO
# do deployment nas branches que nunca precisam de preview. So regras
# false: uma branch que case com uma regra true deploya (doc oficial),
# entao nenhuma regra true pode existir aqui.

_DEPLOYMENT_DESLIGADO = {
    'wip/**': 'wip/stake-1c',
    'release-please--**': 'release-please--branches--main',
    'motor/**': 'motor/calibracao-confianca-12',
    'analysis/**': 'analysis/prova29-harness',
    'stake-*': 'stake-1c',
    'fix/**': 'fix/flake-golden-194',
    'ci/**': 'ci/alguma-coisa',
    'tests/**': 'tests/alguma-coisa',
}
_DEPLOYMENT_LIGADO = ('main', 'web/painel-novo', 'ui/painel-novo',
                      'web/ignore-build-fallback')


def _deployment_enabled():
    import json as _json
    doc = _json.loads((RAIZ / 'web' / 'vercel.json').read_text(
        encoding='utf-8'))
    mapa = (doc.get('git') or {}).get('deploymentEnabled')
    assert isinstance(mapa, dict), (
        'vercel.json sem git.deploymentEnabled (objeto branch -> bool): '
        + repr(mapa))
    return mapa


def test_vercel_deployment_enabled_lista_exata():
    # Trava: exatamente estes 8 padroes, todos false. Remover um padrao
    # da lista faz o teste falhar (mutante); acrescentar um true tambem
    # (uma branch que case com uma regra true deploya, doc oficial).
    mapa = _deployment_enabled()
    assert mapa == {p: False for p in _DEPLOYMENT_DESLIGADO}, (
        'git.deploymentEnabled diferente do esperado: ' + repr(mapa))


def test_vercel_deployment_enabled_cobre_e_nao_cobre():
    # Cada padrao desliga pelo menos a sua branch representativa, e
    # nenhuma delas desliga main nem as branches de web/ui (que seguem
    # com o default true). fnmatch e usado aqui como aproximacao do
    # minimatch da Vercel: o `*` do fnmatch casa `/` (mais permissivo
    # que o minimatch), entao um "nao casa" no fnmatch tambem nao casa
    # no minimatch; os "casa" usam branches sem `/` apos o prefixo,
    # onde os dois concordam.
    import fnmatch as _fn
    mapa = _deployment_enabled()
    for padrao, branch in _DEPLOYMENT_DESLIGADO.items():
        assert _fn.fnmatch(branch, padrao), (
            f'padrao {padrao} nao casa a branch {branch}')
    for branch in _DEPLOYMENT_LIGADO:
        for padrao in mapa:
            assert not _fn.fnmatch(branch, padrao), (
                f'branch {branch} (tem que deployar) casa o padrao '
                f'desligado {padrao}')


def test_ignore_build_script_existe():
    assert SCRIPT.is_file(), 'web/scripts/ignore-build.mjs nao existe'
    assert SCRIPT.stat().st_size > 0, 'ignore-build.mjs vazio'


def test_dependabot_agrupado_semanal():
    doc = _ler_dependabot()
    updates = doc.get('updates')
    assert isinstance(updates, list) and updates, 'dependabot.yml sem updates'
    por_eco = {u.get('package-ecosystem'): u for u in updates}
    for eco in ('pip', 'github-actions', 'npm'):
        assert eco in por_eco, f'dependabot sem ecossistema {eco}'
        upd = por_eco[eco]
        assert (upd.get('schedule') or {}).get('interval') == 'weekly', (
            f'dependabot {eco} sem schedule weekly')
        grupos = upd.get('groups') or {}
        assert isinstance(grupos, dict) and grupos, (
            f'dependabot {eco} sem groups (vira um PR por dependencia)')
        for nome, grupo in grupos.items():
            tipos = set((grupo or {}).get('update-types') or [])
            assert {'minor', 'patch'} <= tipos, (
                f'dependabot {eco}/{nome} sem minor+patch: {sorted(tipos)}')


def test_pr_template_tem_b0_e_pii_completo():
    texto = (RAIZ / '.github' / 'pull_request_template.md').read_text(
        encoding='utf-8')
    assert 'B=0' in texto and 'junit' in texto, (
        'template de PR sem o checkbox B=0 lido no junit')
    assert 'Verificado com \n' not in texto and not texto.rstrip().endswith(
        'Verificado com'), 'template de PR com a linha de PII truncada'
    assert 'pii-slug-guarda' in texto, (
        'template de PR sem a referencia ao job pii-slug-guarda')


# --- comportamento do ignore-build (script Node de verdade) ---

def _node():
    node = shutil.which('node')
    assert node, 'node nao encontrado (fail-loud: o ignore-build e Node)'
    return node


def _git(repo, *args):
    subprocess.run(['git', *args], cwd=repo, check=True,
                   capture_output=True, text=True)


def _repo(tmp_path, web_mudou):
    """Repo git temporario com web/; retorna (repo, prev, sha)."""
    repo = tmp_path / 'repo'
    (repo / 'web').mkdir(parents=True)
    _git(repo, 'init', '-q')
    _git(repo, 'config', 'user.email', 'teste@example.com')
    _git(repo, 'config', 'user.name', 'Teste')
    (repo / 'web' / 'app.txt').write_text('v1', encoding='utf-8')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-qm', 'base')
    prev = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo,
                          check=True, capture_output=True,
                          text=True).stdout.strip()
    if web_mudou:
        (repo / 'web' / 'app.txt').write_text('v2', encoding='utf-8')
    else:
        (repo / 'outros.txt').write_text('x', encoding='utf-8')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-qm', 'mudanca')
    sha = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo,
                         check=True, capture_output=True,
                         text=True).stdout.strip()
    return repo, prev, sha


@contextlib.contextmanager
def _stub_github(status, payload):
    """Stub local da API do GitHub: GET /repos/*/pulls/* -> (status, payload)."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_address[1]}'
    finally:
        server.shutdown()
        server.server_close()


def _roda(repo_web, env_extra):
    env = dict(os.environ)
    env.update(env_extra)
    return subprocess.run([_node(), str(SCRIPT)], cwd=str(repo_web), env=env,
                          capture_output=True, text=True, timeout=60)


def _env_base(prev, sha, pr_id='', api_base=''):
    env = {
        'VERCEL_ENV': 'preview',
        'VERCEL_GIT_COMMIT_SHA': sha,
        'VERCEL_GIT_PREVIOUS_SHA': prev,
        'VERCEL_GIT_PULL_REQUEST_ID': pr_id,
        'VERCEL_GIT_REPO_OWNER': 'octo',
        'VERCEL_GIT_REPO_SLUG': 'repo',
    }
    if api_base:
        env['IGNORE_BUILD_GITHUB_API_BASE'] = api_base
    return env


def test_production_sempre_constroi(tmp_path):
    repo, prev, sha = _repo(tmp_path, web_mudou=True)
    env = _env_base(prev, sha, pr_id='7')
    env['VERCEL_ENV'] = 'production'
    r = _roda(repo / 'web', env)
    assert r.returncode == 1, f'production pulou o build: {r.stdout} {r.stderr}'


def test_web_sem_mudanca_pula(tmp_path):
    repo, prev, sha = _repo(tmp_path, web_mudou=False)
    r = _roda(repo / 'web', _env_base(prev, sha, pr_id='7'))
    assert r.returncode == 0, f'web/ sem mudanca constroi: {r.stdout} {r.stderr}'


def test_web_mudou_sem_pr_constroi(tmp_path):
    repo, prev, sha = _repo(tmp_path, web_mudou=True)
    r = _roda(repo / 'web', _env_base(prev, sha))
    assert r.returncode == 1, f'web/ mudou sem PR e nao constroi: {r.stdout} {r.stderr}'


def test_web_mudou_pr_rascunho_pula(tmp_path):
    repo, prev, sha = _repo(tmp_path, web_mudou=True)
    with _stub_github(200, {'draft': True}) as base:
        r = _roda(repo / 'web', _env_base(prev, sha, pr_id='7', api_base=base))
    assert r.returncode == 0, f'PR rascunho constroi: {r.stdout} {r.stderr}'


def test_web_mudou_pr_pronto_constroi(tmp_path):
    repo, prev, sha = _repo(tmp_path, web_mudou=True)
    with _stub_github(200, {'draft': False}) as base:
        r = _roda(repo / 'web', _env_base(prev, sha, pr_id='7', api_base=base))
    assert r.returncode == 1, f'PR pronto nao constroi: {r.stdout} {r.stderr}'


def test_api_fora_do_ar_constroi(tmp_path):
    # 403 = rate limit sem token: fail-safe, constroi.
    repo, prev, sha = _repo(tmp_path, web_mudou=True)
    with _stub_github(403, {'message': 'rate limited'}) as base:
        r = _roda(repo / 'web', _env_base(prev, sha, pr_id='7', api_base=base))
    assert r.returncode == 1, f'API 403 nao constroi: {r.stdout} {r.stderr}'


def test_sem_sha_constroi(tmp_path):
    repo, prev, sha = _repo(tmp_path, web_mudou=True)
    env = _env_base('', sha, pr_id='7')
    r = _roda(repo / 'web', env)
    assert r.returncode == 1, f'sem SHA anterior nao constroi: {r.stdout} {r.stderr}'


def test_sha_desconhecido_constroi(tmp_path):
    repo, prev, sha = _repo(tmp_path, web_mudou=True)
    env = _env_base('0' * 40, sha, pr_id='7')
    r = _roda(repo / 'web', env)
    assert r.returncode == 1, f'SHA desconhecido nao constroi: {r.stdout} {r.stderr}'


def test_sem_sha_anterior_web_sem_mudanca_pula(tmp_path):
    # Fix do limite de 100 deploys/dia (2026-12-06): 1o deploy de uma
    # branch vem com VERCEL_GIT_PREVIOUS_SHA vazio e o script construi
    # a toa (fail-safe). Com o fallback HEAD^..HEAD, web/ sem mudanca
    # no ultimo commit pula o build.
    repo, prev, sha = _repo(tmp_path, web_mudou=False)
    env = _env_base('', sha, pr_id='7')
    r = _roda(repo / 'web', env)
    assert r.returncode == 0, (
        f'sem SHA anterior e web/ sem mudanca constroi: {r.stdout} {r.stderr}')


def test_sha_anterior_inacessivel_web_sem_mudanca_pula(tmp_path):
    # Fix do limite de 100 deploys/dia (2026-12-06): branch com
    # force-push (release-please) deixa o SHA anterior orfao, fora do
    # clone, e o git diff falha (status 128). Com o fallback HEAD^..HEAD,
    # web/ sem mudanca no ultimo commit pula o build.
    repo, prev, sha = _repo(tmp_path, web_mudou=False)
    env = _env_base('0' * 40, sha, pr_id='7')
    r = _roda(repo / 'web', env)
    assert r.returncode == 0, (
        f'SHA anterior inacessivel e web/ sem mudanca constroi: '
        f'{r.stdout} {r.stderr}')


def test_fora_do_repo_constroi(tmp_path):
    # git rev-parse falha fora de um repo: fail-safe, constroi.
    (tmp_path / 'solto').mkdir()
    env = _env_base('a' * 40, 'b' * 40, pr_id='7')
    r = _roda(tmp_path / 'solto', env)
    assert r.returncode == 1, f'fora do repo nao constroi: {r.stdout} {r.stderr}'


def test_cheque_detecta_config_errada():
    # Controle negativo: o cheque de vercel.json reprova outro comando.
    import json as _json
    doc = {'ignoreCommand': 'git diff --quiet HEAD^ HEAD ./'}
    assert doc.get('ignoreCommand') != 'node scripts/ignore-build.mjs'
    assert _json.loads((RAIZ / 'web' / 'vercel.json').read_text(
        encoding='utf-8')).get('ignoreCommand') == (
            'node scripts/ignore-build.mjs')
