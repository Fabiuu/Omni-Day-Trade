# T10: pipeline automatico do instalador - travas.
# O pipeline (build + front-novo + pacote + artefato) nao instala nada no
# runner e nao habilita REAL no CI. O painel do payload tem que ser o
# front novo (mesmo da Vercel): o build passa o commit para a versao do
# painel (senao o rodape mostra 'desconhecido') e o workflow verifica os
# marcadores do front novo no payload construido.
import re

import yaml

RAIZ = __file__.rsplit('/tests/', 1)[0]
WORKFLOW = RAIZ + '/.github/workflows/instalador.yml'
BUILD_PAYLOAD = RAIZ + '/installer/build_payload.ps1'


def _ler(caminho):
    return open(caminho, encoding='utf-8').read()


def _yaml_workflow():
    doc = yaml.safe_load(_ler(WORKFLOW))
    assert isinstance(doc, dict), 'instalador.yml nao parseia como YAML'
    return doc


def _on(doc):
    # PyYAML 1.1 le `on:` sem aspas como chave booleana True.
    on = doc.get('on') if 'on' in doc else doc.get(True)
    assert isinstance(on, dict), 'instalador.yml sem bloco on'
    return on


def test_build_payload_passa_commit_para_versao_do_painel():
    # T10: o build do painel roda num diretorio temporario fora do repo
    # (sem .git), entao `git rev-parse HEAD` do escreve-versao.mjs falha e
    # a versao vira 'desconhecido'. O build tem que passar o commit via
    # env (VERCEL_GIT_COMMIT_SHA) ANTES do `npm run build`, para o rodape
    # do painel instalado mostrar o SHA real, igual a Vercel.
    texto = _ler(BUILD_PAYLOAD)
    i_env = texto.find('VERCEL_GIT_COMMIT_SHA=$Commit')
    assert i_env != -1, (
        'build_payload.ps1 nao passa o commit para a versao do painel '
        '(VERCEL_GIT_COMMIT_SHA=$Commit ausente)')
    i_build = texto.find("Invoke-Native 'npm.cmd' @('run','build')")
    assert i_build != -1, 'build_payload.ps1 sem o npm run build'
    assert i_env < i_build, (
        'VERCEL_GIT_COMMIT_SHA tem que ser definido ANTES do npm run build')


def test_build_payload_limpa_vercel_git_commit_sha():
    # O env nao pode vazar para o resto da sessao de build: o finally tem
    # que remover VERCEL_GIT_COMMIT_SHA junto com PAINEL_EXPORT.
    texto = _ler(BUILD_PAYLOAD)
    assert ('Remove-Item Env:VERCEL_GIT_COMMIT_SHA' in texto), (
        'build_payload.ps1 nao limpa VERCEL_GIT_COMMIT_SHA no finally')
    i_painel = texto.find('Remove-Item Env:PAINEL_EXPORT')
    i_vercel = texto.find('Remove-Item Env:VERCEL_GIT_COMMIT_SHA')
    assert i_painel != -1 and i_vercel != -1
    assert i_vercel > i_painel, (
        'VERCEL_GIT_COMMIT_SHA tem que ser limpo junto com PAINEL_EXPORT')


def test_front_novo_marcadores_existem_no_web():
    # Os marcadores que o gate do workflow verifica no payload construido
    # tem que existir na fonte web: o shell do front novo (app-shell) e a
    # versao no rodape (VERSAO.rotulo = vX.Y.Z + SHA curto, bug 15;
    # o SHA curto segue no export, que e o que o gate procura). Se
    # algum sumir da fonte, o gate do instalador falha sem motivo -
    # travar aqui, nao no CI Windows.
    home = _ler(RAIZ + '/web/app/home-client.tsx')
    assert 'app-shell' in home, (
        'home-client.tsx sem app-shell (marcador do front novo sumiu)')
    painel = _ler(RAIZ + '/web/app/ForexStatusPanel.tsx')
    assert 'VERSAO.rotulo' in painel, (
        'ForexStatusPanel.tsx sem VERSAO.rotulo no rodape '
        '(versao do painel sumiu)')
    assert "import VERSAO from '../lib/versao'" in painel, (
        'ForexStatusPanel.tsx sem o import da versao')


def test_instalador_workflow_estrutura():
    # O pipeline dispara em push na main (quando os insumos mudam) e
    # manual; NAO roda em PR (o dry-windows.yml ja testa o instalador
    # nas PRs). Permissoes so leitura (o artefato sai por upload-artifact,
    # sem criar release). Tem que existir o passo do gate front-novo.
    doc = _yaml_workflow()
    on = _on(doc)
    push = on.get('push')
    assert isinstance(push, dict), 'instalador.yml sem trigger push'
    assert push.get('branches') == ['main'], (
        'instalador.yml: push nao limitado a main: '
        + str(push.get('branches')))
    assert 'workflow_dispatch' in on, 'instalador.yml sem workflow_dispatch'
    assert 'pull_request' not in on, (
        'instalador.yml nao pode rodar em PR (o dry-windows.yml ja cobre)')
    permissoes = doc.get('permissions') or {}
    assert permissoes.get('contents') == 'read', (
        'instalador.yml: permissions.contents tem que ser read '
        '(sem criar release; artefato sai por upload-artifact)')
    jobs = doc.get('jobs') or {}
    assert jobs, 'instalador.yml sem jobs'
    passos = []
    for job in jobs.values():
        passos.extend(job.get('steps') or [])
    gate = [p for p in passos
            if 'front-novo' in str(p.get('name') or '')
            and 'app-shell' in str(p.get('run') or '')]
    assert gate, (
        'instalador.yml sem o passo do gate front-novo '
        '(nome com front-novo e run com app-shell)')
    assert any('upload-artifact' in str(p.get('uses') or '')
               for p in passos), (
        'instalador.yml sem upload-artifact (artefato nao e publicado)')


def _padrao_guarda_pii():
    # O padrao e lido do script da guarda (fonte unica), nao copiado:
    # o arquivo de teste nao pode conter o padrao literal, senao a
    # propria guarda o sinaliza (mesmo truque do test_privacidade).
    script = _ler(RAIZ + '/scripts/pii_slug_guarda.sh')
    match = re.search(r"grep -rniE '([^']+)'", script)
    assert match, 'padrao da guarda nao encontrado no script'
    return re.compile(match.group(1), re.IGNORECASE)


def test_guarda_pii_exclui_instalador_so_pelos_padroes():
    # instalador.yml contem os padroes da varredura PII da evidencia DRY
    # (mesmo caso do dry-windows.yml), entao a guarda o exclui do scan.
    # A exclusao so vale se o arquivo nao tiver PII fora das linhas dos
    # padroes: remove as linhas dos padroes e verifica o resto com o
    # mesmo padrao da guarda.
    guarda = _ler(RAIZ + '/scripts/pii_slug_guarda.sh')
    assert '.github/workflows/instalador.yml' in guarda, (
        'pii_slug_guarda.sh nao exclui instalador.yml '
        '(o arquivo contem os padroes da varredura PII)')
    linhas = _ler(WORKFLOW).splitlines()
    resto = [l for l in linhas
             if '(?i)fabio' not in l and 'dono [0-9]{2}' not in l]
    padrao = _padrao_guarda_pii()
    achados = [l for l in resto
               if padrao.search(l) and 'fabiuu' not in l.lower()]
    assert not achados, (
        'instalador.yml tem PII fora das linhas dos padroes: '
        + str(achados[:3]))


def test_instalador_workflow_sem_real():
    # Fail-closed: o pipeline do instalador NAO pode habilitar REAL no CI
    # (o instalador final libera REAL so pelo clique no app).
    # Nenhuma linha de codigo (fora de comentario) pode mencionar REAL.
    linhas = []
    for linha in _ler(WORKFLOW).splitlines():
        if linha.strip().startswith('#'):
            continue
        linhas.append(linha)
    codigo = '\n'.join(linhas)
    assert not re.search(r'\bREAL\b', codigo), (
        'instalador.yml menciona REAL fora de comentario '
        '(o pipeline nao pode habilitar REAL)')
