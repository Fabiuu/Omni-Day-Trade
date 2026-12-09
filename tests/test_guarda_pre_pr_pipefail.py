"""Guarda #272: pre_pr.sh roda inteiro com pipefail; falha de guarda no
meio de um pipeline propaga ate o rc final (nao vira verde falso).

Contexto: na PR #271 a pii_slug_guarda FALHOU na 1a passada do pre_pr
(padrao proibido 'dono DD/MM' em comentario novo), mas a verificacao
manual fora do pre_pr reportou rc=0 falso: o rc lido era o do `tail`
no fim do pipeline (`bash guarda.sh 2>&1 | tail -3; echo rc=$?`),
sem pipefail. Com pipefail no pre_pr.sh, qualquer guarda que falhar
no meio de um pipeline derruba o gate.

Regra:
- scripts/pre_pr.sh contem `set -uo pipefail` antes de qualquer
  pipeline (travado aqui);
- a guarda rejeita arquivo com padrao proibido (rc=1) e aceita arquivo
  limpo (rc=0);
- o padrao do incidente (`guarda | tail`) propaga a falha com pipefail
  (rc=1) e a engole sem pipefail (rc=0) — o teste prova que distingue
  os dois casos, senao ele proprio seria falso verde.
"""
import shlex
import shutil
import subprocess

import pytest

from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
GUARDA = RAIZ / 'scripts' / 'pii_slug_guarda.sh'
PRE_PR = RAIZ / 'scripts' / 'pre_pr.sh'

# Pedacos do padrao proibido, montados em runtime: o literal com digitos
# nao pode aparecer neste arquivo, senao a propria guarda o sinalizaria
# na varredura do repo.
_PADRAO_PROIBIDO = 'dono ' + '09/12'


def _e_gnu_bash(exe):
    """True se `exe --version` responde como GNU bash.

    No Windows o `bash` do PATH pode ser o stub do WSL (System32), que
    responde 'Windows Subsystem for Linux has no installed
    distributions.' e sai com rc=1 — o que viraria falso positivo aqui
    (o stub falha ate para arquivo limpo).
    """
    try:
        r = subprocess.run([exe, '--version'], capture_output=True,
                           text=True, errors='replace', timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    return 'GNU bash' in (r.stdout + r.stderr)


def _bash_exe():
    """Caminho de um bash GNU real, ou skip.

    Ordem: `bash` do PATH (se for GNU bash); senao, no Windows, o Git
    Bash nos locais padrao. Sem bash GNU, o teste pula em vez de
    falhar com o stub do WSL.
    """
    exe = shutil.which('bash')
    if exe and _e_gnu_bash(exe):
        return exe
    for cand in ('C:/Program Files/Git/bin/bash.exe',
                 'C:/Program Files/Git/usr/bin/bash.exe'):
        if Path(cand).is_file() and _e_gnu_bash(cand):
            return cand
    pytest.skip('sem bash GNU (Git Bash ausente)')


def _arquivo(tmp_path, nome, conteudo):
    alvo = tmp_path / nome
    alvo.write_text(conteudo, encoding='utf-8')
    return alvo


def test_pre_pr_tem_set_pipefail_no_topo():
    linhas = PRE_PR.read_text(encoding='utf-8').splitlines()
    pos = [i for i, ln in enumerate(linhas)
           if ln.strip() == 'set -uo pipefail']
    assert pos, 'pre_pr.sh sem `set -uo pipefail` (#272)'
    assert pos[0] < 30, 'pipefail fora do topo do pre_pr.sh (#272)'


def test_guarda_rejeita_arquivo_com_padrao_proibido(tmp_path):
    exe = _bash_exe()
    sujo = _arquivo(tmp_path, 'nota.txt',
                    'decisao do ' + _PADRAO_PROIBIDO + '\n')
    r = subprocess.run([exe, GUARDA.as_posix(), sujo.as_posix()],
                       cwd=RAIZ, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1, 'guarda nao rejeitou padrao proibido: %s' % r.stdout
    limpo = _arquivo(tmp_path, 'ok.txt', 'decisao registrada sem data\n')
    r = subprocess.run([exe, GUARDA.as_posix(), limpo.as_posix()],
                       cwd=RAIZ, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, 'guarda rejeitou arquivo limpo: %s' % r.stdout


def test_pipefail_propaga_falha_da_guarda_pelo_pipeline(tmp_path):
    exe = _bash_exe()
    sujo = _arquivo(tmp_path, 'nota.txt',
                    'decisao do ' + _PADRAO_PROIBIDO + '\n')
    # Padrao exato do incidente: guarda canalizada para tail, rc lido no fim.
    # O bash interno e o mesmo exe resolvido (no Windows o `bash` do PATH
    # pode ser o stub do WSL; o exe aqui ja foi validado como GNU bash).
    pipeline = (shlex.quote(exe) + ' ' + shlex.quote(GUARDA.as_posix()) + ' '
                + shlex.quote(sujo.as_posix()) + ' 2>&1 | tail -3; echo rc=$?')
    com = subprocess.run([exe, '-o', 'pipefail', '-c', pipeline],
                         cwd=RAIZ, capture_output=True, text=True, timeout=60)
    assert com.stdout.strip().splitlines()[-1] == 'rc=1', (
        'com pipefail a falha da guarda nao propagou: %s' % com.stdout)
    sem = subprocess.run([exe, '+o', 'pipefail', '-c', pipeline],
                         cwd=RAIZ, capture_output=True, text=True, timeout=60)
    assert sem.stdout.strip().splitlines()[-1] == 'rc=0', (
        'sem pipefail o pipeline nao engoliu a falha (teste sem poder '
        'discriminador): %s' % sem.stdout)
