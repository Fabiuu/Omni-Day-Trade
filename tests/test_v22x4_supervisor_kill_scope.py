# -*- coding: utf-8 -*-
# Teste DEV v22x4 hotfix 9b (decisão registrada; incidente Driver 03:18):
# kill do supervisor SOMENTE por PID/arvore que ele mesmo criou,
# gravados em arquivo por exec (supervisor-pids-exec<N>.jsonl); NUNCA
# por nome/identidade de processo alheio (NewsRuntime 8740 e os
# legados 4116/13872 foram mortos no encerramento das 03:17). Adocao
# de filho mais velho que o pai registrado = estranho sob PID
# reutilizado, recusada. Pin estatico do ps1 vivo (ops/host).
import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent


def _src():
    return (REPO / 'ops' / 'host' / 'supvervisao_ensaio5.ps1') \
        .read_text(encoding='utf-8-sig')


def test_arquivo_de_escopo_por_exec_existe_e_e_alimentado():
    src = _src()
    assert 'function Register-ExecPid' in src
    assert 'supervisor-pids-exec' in src
    # arranque define o arquivo do exec ANTES do Start-Process
    pre = src.split('$p = Start-Process', 1)[0]
    assert '$script:PidsFile = Join-Path' in pre
    # raiz e filhos adotados sao registrados
    assert "Register-ExecPid $RootPid $ri.CreationDate" in src
    assert "Register-ExecPid $pr.ProcessId $pr.CreationDate" in src


def test_adocao_recusa_filho_mais_velho_que_o_pai():
    src = _src()
    assert '$pr.CreationDate -lt $parentRec.Created' in src
    assert 'adocao recusada' in src


def test_kills_conferem_registro_no_arquivo_do_exec():
    src = _src()
    assert 'function Test-PidRegistrado' in src
    # v22x37h (decisão registrada): contrato mudou em aeb4d6b6 (ordem
    # 21:32, sem force kill): os 2 sites de kill foram REMOVIDOS. Agora
    # o supervisor nunca mata nada: so sinal STOP no work do exec e,
    # se sobrar processo da arvore, INCIDENTE (sem kill).
    import re
    assert not re.search(r'Stop-Process|\.Kill\(|Stop-Computer', src)
    assert 'kill conferido: pid=' not in src
    assert "Join-Path $WorkRootExec 'STOP'" in src
    assert 'INCIDENTE: sobreviventes do ensaio SEM kill' in src
    # nunca mira processo fora da arvore do runner: sobrevivente so da
    # arvore registrada; PID reutilizado nunca expande
    assert 'PID reutilizado: NUNCA expande nem mata' in src
    # fail-closed: arquivo ausente/ilegivel = nao mata
    assert 'Test-Path $script:PidsFile)) { return $false }' in src
    # NENHUM kill por nome/taskkill foi introduzido
    assert 'Stop-Process -Name' not in src
    assert 'taskkill' not in src.lower().replace(
        'taskkill /t /f fora', '')  # comentario legado que PROIBE taskkill


def _src_prod():
    return (REPO / 'ops' / 'host' / 'supervisor_producao.ps1') \
        .read_text(encoding='utf-8-sig')


def test_launcher_caminho_absoluto_versionado_e_pidsfile():
    src = _src_prod()
    # caminho absoluto (PSScriptRoot) para o supervisor NOVO
    assert "Join-Path $PSScriptRoot 'supvervisao_ensaio5.ps1'" in src
    # marcador de versao exigido ANTES da extracao (fail-closed)
    pre = src.split('Invoke-Expression', 1)[0]
    assert "SupervisaoVersao = 'v22x4-9b'" in pre
    assert 'throw "supervisor sem marcador de versao' in pre
    # PidsFile proprio: sem ele os kills do bloco extraido ficam
    # TODOS bloqueados (Test-PidRegistrado fail-closed)
    pos = src.split('Invoke-Expression', 1)[1]
    assert "$script:PidsFile = Join-Path $OutDir 'supervisor-producao-pids.jsonl'" in pos


def test_marcador_de_versao_no_supervisor():
    src = _src()
    assert "$SupervisaoVersao = 'v22x4-9b'" in src


def test_copia_antiga_movida_e_sem_referencias():
    # decisão registrada: copia velha vai para ops/_old (MOVIDA, nao
    # apagada) depois de conferir que nada a referencia.
    assert (REPO / 'ops' / '_old' / 'supvervisao_ensaio5.ps1').is_file()
    assert not (REPO / 'ops' / 'supvervisao_ensaio5.ps1').exists()
    for p in REPO.rglob('*'):
        if (not p.is_file() or '.git' in p.parts
                or 'node_modules' in p.parts or '__pycache__' in p.parts
                or p.name == 'test_v22x4_supervisor_kill_scope.py'):
            continue
        try:
            t = p.read_text(encoding='utf-8', errors='strict')
        except (UnicodeDecodeError, ValueError):
            continue
        assert 'ops/supvervisao_ensaio5' not in t, str(p)
        assert 'ops\\supvervisao_ensaio5' not in t, str(p)
