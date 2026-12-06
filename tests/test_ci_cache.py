"""T3 ci/cache (checklist v5, secao "Testes e CI"): cache de ambiente
(~2 min para ~30 s/job). Todo job de CI que roda `pip install` tem que
ter o cache do pip ligado (actions/setup-python com `cache: 'pip'` e
`cache-dependency-path` cobrindo os arquivos instalados), e todo job que
roda `npm ci` tem que ter o cache do npm ligado (setup-node com
`cache: 'npm'`).

Por que: sem cache, cada job baixa todos os wheels do PyPI de novo
(setup frio ~2 min no pior caso; requirements-dev.txt puxa numpy/pandas/
numba, centenas de MB). Com o cache quente, o setup cai para ~20-30 s/job
no ubuntu. O cache so afeta o download: o pip continua instalando as
versoes exatas pedidas (pins inline no comando, como no nightly, nao
precisam estar no cache-dependency-path; um cache defasado so custa um
re-download, nunca uma versao errada). O cache-dependency-path tem que
cobrir os arquivos `-r` e `--constraint` do comando, para o cache
invalidar quando o que e instalado muda.

Excecao documentada (allowlist, so ruff.yml): o ruff instala um pacote
unico (`pip install 'ruff==0.17.6'`, ~1 s) e nao ha arquivo de
requirements para chavear o cache; o restore do cache custaria mais que
o proprio install. Qualquer outro `pip install` sem cache reprova.

Jobs sem `pip install`/`npm ci` (ex.: o `full` da suite-completa, o
`compara` do suite-nodeid-gate, o installer-dry do dry-windows) nao
precisam de cache: nao ha nada para cachear. O build do payload do
instalador (build_payload.ps1) baixa o Python embed dentro do script:
e payload do instalador, nao ambiente de CI, e fica fora deste item
(territorio do T10).

Sem PyYAML o teste FALHA ALTO (sem skip, sem importorskip)."""
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]
PASTA = RAIZ / '.github' / 'workflows'

# Unico `pip install` sem cache, com motivo escrito: pacote unico (~1 s),
# sem arquivo de requirements para chavear o cache. O teste trava que a
# allowlist tem so esta entrada e que o install dela nao usa -r/--constraint.
ALLOWLIST_SEM_CACHE = {
    'ruff.yml': 'pip install de pacote unico (~1 s), sem requirements para chavear o cache',
}

_RE_R = re.compile(r'(?:^|\s)-r\s+(\S+)')
_RE_CONSTRAINT = re.compile(r'(?:^|\s)--constraint\s+(\S+)')


def _ler(nome):
    import yaml  # ImportError = falha alta, de proposito
    return yaml.safe_load((PASTA / nome).read_text(encoding='utf-8'))


def _todos_workflows():
    return sorted(p.name for p in PASTA.glob('*.yml'))


def _jobs(doc):
    jobs = doc.get('jobs')
    assert isinstance(jobs, dict), 'sem bloco jobs'
    return jobs


def _passos(job):
    passos = job.get('steps')
    assert isinstance(passos, list), 'job sem steps'
    return passos


def _setup(passo, acao):
    usa = passo.get('uses') or ''
    return isinstance(usa, str) and usa.startswith(acao)


def _cache_de(passo):
    com = passo.get('with') or {}
    return com.get('cache'), com.get('cache-dependency-path')


def _arquivos_no_path(valor):
    # cache-dependency-path aceita string (uma ou varias linhas) ou lista.
    if valor is None:
        return set()
    if isinstance(valor, (list, tuple)):
        partes = list(valor)
    else:
        partes = str(valor).replace(',', ' ').split()
    return {p.strip() for p in partes if p.strip()}


def _arquivos_instalados(comando):
    return set(_RE_R.findall(comando)) | set(_RE_CONSTRAINT.findall(comando))


def _checa_job(nome, job):
    """Retorna a lista de problemas de cache do job (vazia = ok)."""
    problemas = []
    passos = _passos(job)
    tem_pip = [p for p in passos
               if isinstance(p.get('run'), str) and 'pip install' in p['run']]
    tem_npm = [p for p in passos
               if isinstance(p.get('run'), str) and 'npm ci' in p['run']]
    if not tem_pip and not tem_npm:
        return problemas
    setups_py = [p for p in passos if _setup(p, 'actions/setup-python@')]
    setups_node = [p for p in passos if _setup(p, 'actions/setup-node@')]
    if tem_pip and nome not in ALLOWLIST_SEM_CACHE:
        ok = False
        for s in setups_py:
            cache, path = _cache_de(s)
            if cache != 'pip' or not _arquivos_no_path(path):
                continue
            arquivos = set()
            for p in tem_pip:
                arquivos |= _arquivos_instalados(p['run'])
            if arquivos <= _arquivos_no_path(path):
                ok = True
        if not ok:
            problemas.append(
                f'{nome}: job com pip install sem cache pip '
                f'(ou cache-dependency-path sem os arquivos -r/--constraint)')
    if tem_npm:
        ok = False
        for s in setups_node:
            cache, path = _cache_de(s)
            if cache == 'npm' and any(
                    p.endswith('package-lock.json')
                    for p in _arquivos_no_path(path)):
                ok = True
        if not ok:
            problemas.append(
                f'{nome}: job com npm ci sem cache npm '
                f'(ou cache-dependency-path sem package-lock.json)')
    return problemas


def test_todo_pip_install_tem_cache_pip():
    problemas = []
    for nome in _todos_workflows():
        for job_nome, job in _jobs(_ler(nome)).items():
            for p in _checa_job(nome, job):
                if 'pip install' in p:
                    problemas.append(f'{job_nome}: {p}')
    assert not problemas, 'cache pip faltando:\n' + '\n'.join(problemas)


def test_todo_npm_ci_tem_cache_npm():
    problemas = []
    for nome in _todos_workflows():
        for job_nome, job in _jobs(_ler(nome)).items():
            for p in _checa_job(nome, job):
                if 'npm ci' in p:
                    problemas.append(f'{job_nome}: {p}')
    assert not problemas, 'cache npm faltando:\n' + '\n'.join(problemas)


def test_cache_dependency_path_cobre_os_arquivos_instalados():
    # O cache tem que invalidar quando o que e instalado muda: cada
    # arquivo -r/--constraint do comando tem que estar no path do cache.
    # (constraints-windows instala 2 requirements + 1 constraints.)
    for nome in _todos_workflows():
        for job_nome, job in _jobs(_ler(nome)).items():
            if nome in ALLOWLIST_SEM_CACHE:
                continue
            passos = _passos(job)
            comandos = [p['run'] for p in passos
                        if isinstance(p.get('run'), str) and 'pip install' in p['run']]
            if not comandos:
                continue
            instalados = set()
            for c in comandos:
                instalados |= _arquivos_instalados(c)
            paths = set()
            for s in passos:
                if _setup(s, 'actions/setup-python@'):
                    paths |= _arquivos_no_path(_cache_de(s)[1])
            faltando = instalados - paths
            assert not faltando, (
                f'{nome}/{job_nome}: cache-dependency-path sem {sorted(faltando)}')


def test_allowlist_so_ruff_e_com_motivo():
    assert set(ALLOWLIST_SEM_CACHE) == {'ruff.yml'}, (
        'allowlist sem cache cresceu: ' + ', '.join(sorted(ALLOWLIST_SEM_CACHE)))
    assert ALLOWLIST_SEM_CACHE['ruff.yml'], 'allowlist sem motivo escrito'
    # O install da allowlist nao pode usar -r/--constraint: se usasse, um
    # arquivo de requirements estaria sem cache por tras da excecao.
    for job in _jobs(_ler('ruff.yml')).values():
        for p in _passos(job):
            run = p.get('run')
            if isinstance(run, str) and 'pip install' in run:
                assert not _arquivos_instalados(run), (
                    'ruff.yml instalando de arquivo e sem cache: ' + run)


def test_cheque_detecta_falta_e_valor_errado():
    sem_cache = {'steps': [
        {'uses': 'actions/setup-python@v5', 'with': {'python-version': '3.13'}},
        {'run': 'python -m pip install -r requirements-dev.txt'},
    ]}
    assert _checa_job('x.yml', sem_cache), 'cheque deixou passar pip install sem cache'
    path_errado = {'steps': [
        {'uses': 'actions/setup-python@v5',
         'with': {'python-version': '3.13', 'cache': 'pip',
                  'cache-dependency-path': 'requirements.txt'}},
        {'run': 'python -m pip install -r requirements-dev.txt'},
    ]}
    assert _checa_job('x.yml', path_errado), (
        'cheque deixou passar cache com path que nao cobre o -r')
    com_cache = {'steps': [
        {'uses': 'actions/setup-python@v5',
         'with': {'python-version': '3.13', 'cache': 'pip',
                  'cache-dependency-path': 'requirements-dev.txt'}},
        {'run': 'python -m pip install -r requirements-dev.txt'},
    ]}
    assert not _checa_job('x.yml', com_cache), 'cheque reprovou job com cache certo'
    sem_install = {'steps': [
        {'uses': 'actions/setup-python@v5', 'with': {'python-version': '3.13'}},
        {'run': 'python -m pytest tests/ -q'},
    ]}
    assert not _checa_job('x.yml', sem_install), (
        'cheque exigiu cache em job sem pip install')
