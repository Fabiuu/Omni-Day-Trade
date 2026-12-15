"""T2 ci/concorrencia (checklist v5, secao "Testes e CI"): todo workflow de CI
precisa de um bloco `concurrency` que (1) nao deixa nascer run duplicado
push+PR (push so na main nos workflows que tambem rodam em pull_request),
(2) cancela so o run antigo substituido, nunca na main, e
(3) deixa CIs simultaneos em PRs diferentes, cada um com seu B.

Regra para push/PR; dispatch da suite tem grupo proprio sem cancelar run ativo:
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
- Fora da main, `head_ref || ref_name` unifica os runs da mesma PR (o
  synchronize de um push novo cancela o run anterior da mesma PR) e separa
  branches diferentes (PRs diferentes correm em paralelo).
- O push so dispara na main nos workflows com push E pull_request: quando
  uma PR abre/atualiza, o GitHub dispara push (na branch da PR) E
  pull_request, e os dois disparavam os mesmos workflows. Com o grupo de
  concorrencia, o run do PR cancelava o run do push, e o ruleset main-gate
  contava o check cancelado com o mesmo nome do required — resultado: '5
  cancelled', sem botao de merge (trava TODA PR). Limitando o push a main,
  nao nasce run duplicado na branch da PR e nada e cancelado. O corte de
  duplicado continua pelo synchronize do PR.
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
GRUPO_SUITE = ("${{ github.workflow }}-${{ github.event_name == 'workflow_dispatch' "
               "&& 'manual:baseline' || (github.ref == 'refs/heads/main' "
               "&& github.run_id || (github.head_ref || github.ref_name)) }}")
CANCELA_SUITE = ("${{ github.event_name != 'workflow_dispatch' "
                 "&& github.ref != 'refs/heads/main' }}")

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
    'instalador.yml',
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
        grupo, cancela = (GRUPO_SUITE, CANCELA_SUITE) if nome == 'suite-completa.yml' else (GRUPO, CANCELA)
        if conc.get('group') != grupo or conc.get('cancel-in-progress') != cancela:
            errados.append(nome)
    assert not faltando, 'workflow de CI sem concurrency: ' + ', '.join(faltando)
    assert not errados, 'concurrency diferente da regra T2: ' + ', '.join(errados)
    suite = _ler('suite-completa.yml')
    nodeid_gate = _ler('suite-nodeid-gate.yml')
    assert 'workflow_dispatch' in _on(suite)
    assert _on(nodeid_gate)['workflow_run']['branches'] == ['main']
    assert 'pull_request' in _on(nodeid_gate)
    verify_ref = suite['jobs']['verify-ref']
    assert verify_ref['if'] == "github.event_name == 'workflow_dispatch'"
    assert 'refs/heads/ci-baseline/*' in verify_ref['steps'][0]['run']
    for job in ('collect', 'shard'):
        assert suite['jobs'][job]['needs'] == ['verify-ref', 'so-docs'], (
            f"{job}: needs deve exigir verify-ref E so-docs"
        )
        if_cond = suite['jobs'][job]['if']
        assert "needs.so-docs.outputs.docs_only != 'true'" in if_cond, (
            f"{job}: if deve rodar suite pesada apenas quando docs_only != true"
        )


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


def _on(doc):
    # PyYAML 1.1 le `on:` sem aspas como chave booleana True; com aspas
    # ("on":) a chave e a string 'on'. Os dois formatos existem no repo.
    on = doc.get('on') if 'on' in doc else doc.get(True)
    assert isinstance(on, dict), 'sem bloco on'
    return on


def test_push_so_na_main_nos_workflows_com_push_e_pr():
    # Todo workflow de CI que dispara em push E pull_request tem que limitar
    # o push a main. Sem isso, quando uma PR abre/atualiza o GitHub dispara
    # push (na branch da PR) E pull_request, os dois disparam o mesmo
    # workflow, o run do PR cancela o run do push (mesmo grupo, cancel true
    # fora da main) e o ruleset main-gate conta o check cancelado com o
    # mesmo nome do required — '5 cancelled', sem botao de merge. Com o
    # push so na main, nao nasce run duplicado na branch da PR e nada e
    # cancelado. Workflows com push ja limitado a main, sem push, ou so em
    # pull_request/workflow_run nao entram no criterio (o `if` abaixo os
    # pula); o teste deriva a lista do formato do gatilho, nao de nomes.
    for nome in COM_CONCORRENCIA:
        on = _on(_ler(nome))
        if 'push' not in on or 'pull_request' not in on:
            continue
        push = on.get('push')
        assert isinstance(push, dict), (
            f'{nome}: push sem branches (dispara em toda branch)')
        assert push.get('branches') == ['main'], (
            f'{nome}: push nao limitado a main: {push.get("branches")}')
    # web-tests mantem o paths: no push (so roda quando web/ muda).
    push_web = _on(_ler('web-tests.yml')).get('push')
    assert push_web.get('paths') == [
        'web/**', '.github/workflows/web-tests.yml'], (
        'web-tests perdeu o paths: no push: ' + str(push_web.get('paths')))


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
