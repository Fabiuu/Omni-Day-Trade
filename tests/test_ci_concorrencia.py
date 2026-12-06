"""T2 ci/concorrencia (checklist v5, secao "Testes e CI"): todo workflow de CI
precisa de um bloco `concurrency` que (1) corta runs duplicados push+PR,
(2) cancela so o run antigo substituido por push, nunca na main, e
(3) deixa CIs simultaneos em PRs diferentes, cada um com seu B.

Regra (uma so, igual nos 11 workflows de CI):
  group: ${{ github.workflow }}-${{ github.ref == 'refs/heads/main' && github.run_id || (github.head_ref || github.ref_name) }}
  cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}
- `github.workflow` separa workflows (suite e guardas correm em paralelo).
- Na main (push direto e workflow_run, onde head_ref e vazio e ref_name e
  main), o grupo e `github.run_id`: cada run vira grupo unico, sem fila nem
  descarte. Sem isso, `cancel-in-progress: false` NAO bastaria: o GitHub
  mantem so 1 run PENDENTE por grupo e cancela o pendente mais antigo quando
  chega outro, mesmo com cancel false. Com o grupo fixo 'suite-completa-main',
  3 merges seguidos descartariam a suite do merge do meio, e no
  suite-nodeid-gate (compara via workflow_run) uma checagem de regressao de
  nodeid poderia sumir em silencio.
- Fora da main, `head_ref || ref_name` unifica push e PR da mesma branch (o
  push de uma branch com PR aberto e o synchronize do PR caem no mesmo grupo,
  e o segundo cancela o primeiro) e separa branches diferentes (PRs
  diferentes correm em paralelo).
- `cancel-in-progress` e falso em refs/heads/main (main nunca e cancelada)
  e verdadeiro fora dela (run substituido e cancelado).

Fora do escopo, de proposito (sem concurrency): auto-merge (automacao de
merge, nao CI), nightly/release-please/release-instalador/prova-caminho-espaco
(schedule/dispatch/release, sem run por PR para cancelar).

Sem PyYAML o teste FALHA ALTO (sem skip, sem importorskip)."""
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
PASTA = RAIZ / '.github' / 'workflows'

GRUPO = ("${{ github.workflow }}-${{ github.ref == 'refs/heads/main' "
         "&& github.run_id || (github.head_ref || github.ref_name) }}")
CANCELA = "${{ github.ref != 'refs/heads/main' }}"

# Workflows de CI (rodam em push/PR e produzem check por PR): com concurrency.
COM_CONCORRENCIA = [
    'suite-completa.yml',
    'tests.yml',
    'guardas.yml',
    'ruff.yml',
    'web-tests.yml',
    'dry-windows.yml',
    'codeql.yml',
    'pre-pr.yml',
    'suite-nodeid-gate.yml',
    'precisa-ok-gate.yml',
    'constraints-windows.yml',
]

# Fora do escopo (automacao/release/schedule/dispatch): sem concurrency.
SEM_CONCORRENCIA = [
    'auto-merge.yml',
    'nightly.yml',
    'release-please.yml',
    'release-instalador.yml',
    'prova-caminho-espaco.yml',
]


def _ler(nome):
    import yaml  # ImportError = falha alta, de proposito
    return yaml.safe_load((PASTA / nome).read_text(encoding='utf-8'))


def _concorrencia(doc):
    conc = doc.get('concurrency')
    assert isinstance(conc, dict), 'sem bloco concurrency'
    return conc


def test_ci_tem_concorrencia_com_grupo_e_cancelamento_certos():
    faltando = []
    errados = []
    for nome in COM_CONCORRENCIA:
        try:
            conc = _concorrencia(_ler(nome))
        except AssertionError:
            faltando.append(nome)
            continue
        if conc.get('group') != GRUPO or conc.get('cancel-in-progress') != CANCELA:
            errados.append(nome)
    assert not faltando, 'workflow de CI sem concurrency: ' + ', '.join(faltando)
    assert not errados, 'concurrency diferente da regra T2: ' + ', '.join(errados)


def test_grupo_unifica_push_e_pr_e_separa_workflows_e_branches():
    # A regra e uma string so; estas assercoes travam cada parte dela, para
    # ninguem trocar um pedaco sem perceber o que quebra.
    assert 'github.workflow' in GRUPO, 'grupo sem github.workflow (workflows se cancelariam)'
    assert 'github.head_ref' in GRUPO, 'grupo sem head_ref (push+PR nao unificam)'
    assert 'github.ref_name' in GRUPO, 'grupo sem ref_name (push sem PR nao entra no grupo)'
    assert '||' in GRUPO, 'grupo sem fallback head_ref || ref_name'
    assert "refs/heads/main" in CANCELA, 'cancel-in-progress sem a excecao da main'
    assert '!=' in CANCELA, 'cancel-in-progress sem a comparacao != (main seria cancelada)'


def test_grupo_usa_run_id_na_main_e_cobre_workflow_run():
    # Na main (push direto e workflow_run, onde head_ref e vazio e ref_name
    # e main), o grupo tem que ser o run_id: cada run vira grupo unico, sem
    # fila nem descarte. Sem isso, cancel-in-progress: false NAO bastaria
    # (o GitHub mantem so 1 run PENDENTE por grupo e cancela o pendente mais
    # antigo quando chega outro). Estas assercoes travam cada parte do ramo
    # da main, para ninguem trocar um pedaco sem perceber o que quebra.
    assert "github.ref == 'refs/heads/main'" in GRUPO, (
        'grupo sem a condicao ref == refs/heads/main (main cairia no grupo fixo)')
    assert 'github.run_id' in GRUPO, (
        'grupo sem github.run_id (runs da main se descartariam na fila)')
    assert '&&' in GRUPO, (
        'grupo sem && ligando a condicao da main ao run_id')
    # O ramo do run_id vem ANTES do ||: na main ele vence o fallback
    # (head_ref || ref_name) e o grupo e o run_id, nao a branch.
    assert GRUPO.index('github.run_id') < GRUPO.index('||'), (
        'run_id depois do || (na main o fallback venceria e o grupo seria fixo)')
    assert GRUPO.index("github.ref == 'refs/heads/main'") < GRUPO.index('github.run_id'), (
        'condicao da main depois do run_id (o run_id valeria fora da main)')


def test_fora_do_escopo_sem_concorrencia():
    com = [nome for nome in SEM_CONCORRENCIA if _ler(nome).get('concurrency') is not None]
    assert not com, 'workflow fora do escopo T2 ganhou concurrency: ' + ', '.join(com)


def test_cheque_detecta_falta_e_valor_errado(tmp_path):
    import yaml
    bom = {'concurrency': {'group': GRUPO, 'cancel-in-progress': CANCELA}}
    sem = {'jobs': {}}
    errado = {'concurrency': {'group': 'qualquer-coisa', 'cancel-in-progress': True}}
    assert _concorrencia(bom)['group'] == GRUPO
    for doc in (sem, errado):
        try:
            conc = _concorrencia(doc)
            ok = conc.get('group') == GRUPO and conc.get('cancel-in-progress') == CANCELA
        except AssertionError:
            ok = False
        assert not ok, 'cheque deixou passar doc invalido: ' + str(doc)
    # o parse real tambem precisa aceitar o ${{ }} como string (nao como dict)
    (tmp_path / 'w.yml').write_text(
        'concurrency:\n  group: ${{ github.workflow }}-x\n  cancel-in-progress: true\n',
        encoding='utf-8')
    assert yaml.safe_load((tmp_path / 'w.yml').read_text(encoding='utf-8'))['concurrency']['group'] == '${{ github.workflow }}-x'
