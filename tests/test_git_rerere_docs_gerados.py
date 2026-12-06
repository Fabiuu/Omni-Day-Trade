"""T5: git rerere reaplica resolucoes ja feitas em conflitos repetidos
nos docs gerados (docs/INVENTARIO_MODULOS.md, docs/FLAGS_OPT_IN.md).
Trava estatica de que o setup liga o rerere com autoupdate=false +
prova comportamental de que o mecanismo registra e reaplica a resolucao
sem dar stage sozinho.
autoupdate=false DE PROPOSITO: o rerere vale pro repo INTEIRO, nao so
pros docs gerados; com autoupdate=true, num conflito repetido em codigo
do motor (dinheiro) ele reaplicaria uma resolucao velha e ja botaria no
stage, calado, sem revisao humana. Com false, a resolucao e reaplicada
na arvore, mas o arquivo continua unmerged ate um `git add` explicito.
O teste comportamental usa `git -c rerere.*` na linha de comando (nao
depende do arquivo de config do clone, que ambientes controlados podem
sanitizar); a trava estatica e que garante que o setup do repo liga o
rerere no clone do desenvolvedor."""
import pathlib
import subprocess

RAIZ = pathlib.Path(__file__).resolve().parents[1]

GIT_CFG = ['-c', 'rerere.enabled=true', '-c', 'rerere.autoupdate=false']
GIT_USER = ['-c', 'user.email=t@t', '-c', 'user.name=t']


def test_instala_hooks_liga_rerere_sem_autoupdate():
    script = (RAIZ / 'scripts' / 'hooks' / 'instala-hooks.sh').read_text(
        encoding='utf-8')
    assert 'rerere.enabled true' in script
    assert 'rerere.autoupdate false' in script
    assert 'rerere.autoupdate true' not in script


def test_bootstrap_dev_liga_rerere_sem_autoupdate():
    script = (RAIZ / 'scripts' / 'bootstrap_dev.sh').read_text(encoding='utf-8')
    assert 'rerere.enabled true' in script
    assert 'rerere.autoupdate false' in script
    assert 'rerere.autoupdate true' not in script


def _git(repo, *args):
    return subprocess.run(['git', *args], cwd=repo, check=True,
                          capture_output=True, text=True)


def test_rerere_reaplica_resolucao_de_doc_gerado(tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    doc = repo / 'doc.md'
    doc.write_text('modulo_a = 1\nmodulo_b = 2\nversao = 1\n', encoding='utf-8')
    _git(repo, 'add', '.')
    _git(repo, *GIT_USER, 'commit', '-qm', 'base')
    _git(repo, 'checkout', '-qb', 'lado-a')
    doc.write_text('modulo_a = 1\nmodulo_b = 2\nversao = 2\n', encoding='utf-8')
    _git(repo, *GIT_USER, 'commit', '-qam', 'lado-a')
    _git(repo, 'checkout', '-qb', 'lado-b', 'HEAD~1')
    doc.write_text('modulo_a = 1\nmodulo_b = 2\nversao = 3\n', encoding='utf-8')
    _git(repo, *GIT_USER, 'commit', '-qam', 'lado-b')
    primeiro = subprocess.run(
        ['git', *GIT_CFG, *GIT_USER, 'merge', 'lado-a'], cwd=repo,
        capture_output=True, text=True)
    assert primeiro.returncode != 0, 'primeiro merge tem de conflitar'
    assert 'CONFLICT' in (primeiro.stdout + primeiro.stderr)
    resolucao = 'modulo_a = 1\nmodulo_b = 2\nversao = 2\n'
    doc.write_text(resolucao, encoding='utf-8')
    _git(repo, 'add', 'doc.md')
    _git(repo, *GIT_CFG, *GIT_USER, 'commit', '-qm', 'merge resolve versao=2')
    _git(repo, 'reset', '-q', '--hard', 'HEAD~1')
    segundo = subprocess.run(
        ['git', *GIT_CFG, *GIT_USER, 'merge', 'lado-a'], cwd=repo,
        capture_output=True, text=True)
    assert 'using previous resolution' in (segundo.stdout + segundo.stderr), \
        'rerere nao reaplicou a resolucao registrada: %s%s' % (
            segundo.stdout, segundo.stderr)
    assert doc.read_text(encoding='utf-8') == resolucao, \
        'doc apos o segundo merge nao e a resolucao registrada'
    status = _git(repo, 'status', '--porcelain').stdout
    assert 'UU doc.md' in status, \
        'com autoupdate=false o arquivo tem de continuar unmerged: %s' % status
    assert 'M  doc.md' not in status, \
        'com autoupdate=false a resolucao nao pode ir pro stage sozinha: %s' \
        % status
    _git(repo, 'add', 'doc.md')
    status = _git(repo, 'status', '--porcelain').stdout
    assert 'M  doc.md' in status, \
        'so o `git add` explicito pode botar a resolucao no stage: %s' % status
