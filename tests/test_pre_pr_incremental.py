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
    assert '[ -n "$ARQUIVOS" ] || exit 0' in script, \
        'lista vazia apos exclusoes = limpo, sem ler stdin'


def _git(repo, *args):
    return subprocess.run(['git', *args], cwd=repo, check=True,
                          capture_output=True, text=True)


def test_pii_slug_guarda_so_varre_arquivos_dados(tmp_path):
    repo = tmp_path / 'repo'
    (repo / 'scripts').mkdir(parents=True)
    shutil.copy(RAIZ / 'scripts' / 'pii_slug_guarda.sh',
                repo / 'scripts' / 'pii_slug_guarda.sh')
    _git(repo, 'init', '-q')
    (repo / 'limpo.txt').write_text('nada aqui\n', encoding='utf-8')
    # string sensivel montada em pedacos em runtime, para este arquivo
    # nao tripar a propria guarda de PII.
    alvo = '-' + 'fabio'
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
