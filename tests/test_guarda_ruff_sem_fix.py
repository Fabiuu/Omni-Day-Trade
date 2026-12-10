"""Guarda #278: pre_pr.sh e CI rodam SOMENTE `ruff check` (nunca --fix).

Contexto: um `ruff check --fix` sem --select aplicou 98 fixes fora do
escopo (revertido antes do push, sem dano). O --fix sem selecao e
perigoso num repo com regra de testes/codigo antigos byte-identicos.

Regra:
- nenhuma linha executada de scripts/pre_pr.sh ou
  .github/workflows/*.yml pode invocar ruff com --fix;
- a unica excecao e a SUGESTAO impressa pelo pre_pr.sh (echo/printf):
  o comando exato com --select, sem aplicar;
- o fix manual, quando necessario, usa --select explicito
  (ex.: --select F821,F401) e confere `git diff --stat` antes do commit.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ESCOPO = [RAIZ / 'scripts' / 'pre_pr.sh'] + sorted(
    (RAIZ / '.github' / 'workflows').glob('*.yml'))


def _violacoes(texto):
    """Linhas que EXECUTAM ruff com --fix (nao comentarios, nao sugestoes).

    Uma linha e violacao quando contem `ruff` e `--fix` e nao e comentario
    (#) nem sugestao impressa (echo/printf antes do `ruff`).
    """
    ruins = []
    for numero, linha in enumerate(texto.splitlines(), 1):
        s = linha.strip()
        if not s or s.startswith('#'):
            continue
        if 'ruff' not in s or '--fix' not in s:
            continue
        antes = s.split('ruff', 1)[0]
        if 'echo' in antes or 'printf' in antes:
            continue
        ruins.append(numero)
    return ruins


def test_pre_pr_e_ci_sem_ruff_fix_executado():
    assert ESCOPO, 'escopo da guarda vazio'
    assert (RAIZ / '.github' / 'workflows').glob('*.yml')
    achados = {}
    for arq in ESCOPO:
        ruins = _violacoes(arq.read_text(encoding='utf-8'))
        if ruins:
            achados[arq.relative_to(RAIZ).as_posix()] = ruins
    assert not achados, 'ruff --fix executado em: %s' % achados


def test_ruff_check_com_select_pino():
    pre_pr = (RAIZ / 'scripts' / 'pre_pr.sh').read_text(encoding='utf-8')
    assert 'ruff check --select F821,F401' in pre_pr
    ruff_yml = (RAIZ / '.github' / 'workflows' / 'ruff.yml').read_text(
        encoding='utf-8')
    assert 'ruff check --select F821,F401' in ruff_yml


def test_sugestao_de_fix_tem_select_e_diff_stat():
    pre_pr = (RAIZ / 'scripts' / 'pre_pr.sh').read_text(encoding='utf-8')
    sugestoes = [ln for ln in pre_pr.splitlines()
                 if 'ruff' in ln and '--fix' in ln
                 and ln.strip().startswith('echo')]
    assert sugestoes, 'pre_pr.sh sem sugestao de fix com --select'
    for ln in sugestoes:
        assert '--select' in ln, ln
        assert 'git diff --stat' in ln, ln


def test_guarda_detecta_fix_e_ignora_sugestao_e_comentario():
    executado = '"$PY" -m ruff check --fix --select F821,F401 x.py\n'
    assert _violacoes(executado) == [1]
    yaml_run = '      - run: ruff check --fix engine\n'
    assert _violacoes(yaml_run) == [1]
    sugestao = ('echo "sugestao: $PY -m ruff check --fix --select F821,F401 '
                'x.py; confira git diff --stat"\n')
    assert _violacoes(sugestao) == []
    comentario = '# nunca ruff --fix aqui\n'
    assert _violacoes(comentario) == []
    check_ok = '"$PY" -m ruff check --select F821,F401 x.py\n'
    assert _violacoes(check_ok) == []
