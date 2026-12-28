"""T5: pre_pr incremental (so arquivos tocados) + hook.
Travas estaticas do modo --incremental (estilo dos demais testes de
pre_pr: le o script e trava o conteudo) e prova comportamental de que a
varredura de PII aceita escopo por arquivo."""
import pathlib
import shutil
import subprocess

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _texto_pre_pr():
    return (RAIZ / 'scripts' / 'pre_pr.sh').read_text(encoding='utf-8')


def test_pre_pr_tem_modo_incremental():
    script = _texto_pre_pr()
    assert '--incremental' in script
    assert 'if [ "$INCREMENTAL" -eq 1 ]; then' in script
    assert 'pre_pr: incremental: OK' in script


def test_incremental_retorna_antes_das_listas_pesadas():
    script = _texto_pre_pr()
    ini = script.index('if [ "$INCREMENTAL" -eq 1 ]; then')
    fim_full = script.index('# 1) base atualizada')
    assert ini < fim_full, 'bloco incremental tem de vir antes do caminho completo'
    bloco = script[ini:fim_full]
    assert 'exit 0' in bloco, 'incremental tem saida propria antes do completo'
    for proibido in ('TESTES_DOCS', 'GUARDAS_ESTATICAS', 'run_web_tests',
                     'inventario_modulos.py'):
        assert proibido not in bloco, \
            'incremental nao pode rodar: %s' % proibido


def test_incremental_usa_ruff_e_pii_so_nos_tocados():
    script = _texto_pre_pr()
    ini = script.index('if [ "$INCREMENTAL" -eq 1 ]; then')
    fim_full = script.index('# 1) base atualizada')
    bloco = script[ini:fim_full]
    assert 'ruff check --select F821,F401' in bloco
    assert 'PYS_INC' in bloco, 'ruff incremental usa a lista de .py tocados'
    assert 'pii_slug_guarda.sh "${TOCADOS[@]}"' in bloco, \
        'PII incremental usa a lista de arquivos tocados'
    assert 'checa_flags_tabela.sh' in bloco, \
        'incremental mantem a checagem da tabela de flags (job do hook)'


def test_completo_continua_gate_uma_vez_por_commit():
    script = _texto_pre_pr()
    assert '1x por commit' in script, 'cabecalho documenta o completo como gate'
    assert 'TESTES_DOCS=(' in script
    assert 'GUARDAS_ESTATICAS=(' in script


def test_hook_pre_commit_roda_pre_pr_incremental():
    hook = (RAIZ / 'scripts' / 'hooks' / 'pre-commit').read_text(encoding='utf-8')
    assert 'omni-hooks v2' in hook
    assert 'pre_pr.sh' in hook
    assert '--incremental' in hook


def test_pii_slug_guarda_aceita_lista_de_arquivos():
    script = (RAIZ / 'scripts' / 'pii_slug_guarda.sh').read_text(encoding='utf-8')
    assert '"$@"' in script, 'guarda aceita arquivos como args (escopo incremental)'
    assert 'pii_slug_guarda.py' in script, \
        'wrapper delega pra implementacao unica em python'


def _git(repo, *args):
    return subprocess.run(['git', *args], cwd=repo, check=True,
                          capture_output=True, text=True)


def test_pii_slug_guarda_so_varre_arquivos_dados(tmp_path):
    repo = tmp_path / 'repo'
    (repo / 'scripts').mkdir(parents=True)
    for nome in ('pii_slug_guarda.sh', 'pii_slug_guarda.py'):
        shutil.copy(RAIZ / 'scripts' / nome, repo / 'scripts' / nome)
    _git(repo, 'init', '-q')
    (repo / 'limpo.txt').write_text('nada aqui\n', encoding='utf-8')
    # string sensivel montada em pedacos em runtime, para este arquivo
    # nao tripar a propria guarda de PII.
    alvo = '-' + 'fab' + 'io'
    (repo / 'ruim.txt').write_text('# %s\n' % alvo, encoding='utf-8')
    _git(repo, 'add', '.')
    _git(repo, '-c', 'user.email=t@t', '-c', 'user.name=t',
         'commit', '-qm', 'base')
    script = str(repo / 'scripts' / 'pii_slug_guarda.sh')
    so_limpo = subprocess.run(['bash', script, 'limpo.txt'], cwd=repo,
                              capture_output=True, text=True)
    assert so_limpo.returncode == 0, \
        'escopo so com arquivo limpo passa mesmo havendo outro sujo no repo'
    so_ruim = subprocess.run(['bash', script, 'ruim.txt'], cwd=repo,
                             capture_output=True, text=True)
    assert so_ruim.returncode == 1, 'escopo com arquivo sujo falha'
    cheio = subprocess.run(['bash', script], cwd=repo,
                           capture_output=True, text=True)
    assert cheio.returncode == 1, 'sem args, o scan completo acha o arquivo sujo'


def test_pre_pr_dispara_bom_ascii_nos_dois_modos(tmp_path):
    # Repositorio descartavel: roda o pre_pr real com Git real, mas simula
    # Python para observar a chamada e seu retorno sem executar outras suites.
    repo = tmp_path / 'repo'
    scripts = repo / 'scripts'
    scripts.mkdir(parents=True)
    (repo / 'docs').mkdir()
    (repo / 'docs/INVENTARIO_MODULOS.md').write_text('', encoding='utf-8')
    shutil.copyfile(RAIZ / 'scripts/pre_pr.sh', scripts / 'pre_pr.sh')
    for nome in ('pii_slug_guarda.sh', 'checa_flags_tabela.sh'):
        (scripts / nome).write_text('exit 0\n', encoding='utf-8')
    (repo / '.gitignore').write_text('.venv/\n', encoding='utf-8')
    fake = repo / '.venv/bin/python'
    fake.parent.mkdir(parents=True)
    fake.write_text('''#!/usr/bin/env bash
case "$*" in
  *::test_ps1_bom_ou_ascii) echo 'BOM_ASCII_CHAMADO'; exit "${RETORNO_PS1:-0}" ;;
  *inventario_modulos.py*) touch "$3" ;;
esac
exit 0
''', encoding='utf-8')
    fake.chmod(0o755)
    _git(repo, 'init', '-q')
    _git(repo, 'config', 'user.name', 'test')
    _git(repo, 'config', 'user.email', 'test@example.invalid')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-qm', 'base')
    base = _git(repo, 'rev-parse', 'HEAD').stdout.strip()

    def pre_pr(*args, erro=False):
        cmd = ['bash', 'scripts/pre_pr.sh', *args]
        if erro:
            cmd = ['env', 'RETORNO_PS1=1', *cmd]
        return subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=60)

    def confere(resultado, *, chamadas, rc):
        assert resultado.returncode == rc, resultado.stdout + resultado.stderr
        assert resultado.stdout.count('BOM_ASCII_CHAMADO') == chamadas, resultado.stdout

    (repo / 'nota.txt').write_text('nota\n', encoding='utf-8')
    confere(pre_pr('--incremental'), chamadas=0, rc=0)
    _git(repo, 'add', 'nota.txt')
    _git(repo, 'commit', '-qm', 'nota')
    confere(pre_pr(base), chamadas=0, rc=0)
    script = repo / 'script de teste.ps1'
    script.write_text('# teste\n', encoding='utf-8')
    confere(pre_pr('--incremental'), chamadas=1, rc=0)
    _git(repo, 'add', script.name)
    confere(pre_pr('--incremental', erro=True), chamadas=1, rc=1)
    _git(repo, 'commit', '-qm', 'powershell')
    confere(pre_pr(base), chamadas=1, rc=0)
    confere(pre_pr(base, erro=True), chamadas=1, rc=1)
    script.unlink()
    confere(pre_pr('--incremental', erro=True), chamadas=1, rc=1)

    _git(repo, 'restore', script.name)
    antes_do_move = _git(repo, 'rev-parse', 'HEAD').stdout.strip()
    movido = repo / 'nova pasta' / 'script movido.ps1'
    movido.parent.mkdir()
    _git(repo, 'mv', script.name, movido.relative_to(repo).as_posix())
    assert _git(repo, 'diff', '--cached', '--name-status', '-M').stdout.startswith('R100\t')
    confere(pre_pr('--incremental'), chamadas=1, rc=0)
    _git(repo, 'commit', '-qm', 'move sem mudar bytes')
    confere(pre_pr(antes_do_move), chamadas=1, rc=0)
    confere(pre_pr(antes_do_move, erro=True), chamadas=1, rc=1)
