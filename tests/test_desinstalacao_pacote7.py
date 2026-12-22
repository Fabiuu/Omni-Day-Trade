import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
ISS = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(encoding='utf-8')
PARAR = (RAIZ / 'ops' / 'painel' / 'omni-parar-processos.ps1').read_text(
    encoding='utf-8')
TRAY = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(encoding='utf-8')


def _secao(nome):
    i = ISS.index('[' + nome + ']')
    j = ISS.find('\n[', i + 1)
    return ISS[i:j if j > 0 else len(ISS)]


def test_desinstalacao_apaga_app_python_e_so_poupa_dados_se_escolhido():
    assert '[UninstallDelete]' not in ISS      # teste antigo segue valendo
    c = _secao('Code')
    # dica (b) do dono (09/12): o desinstalador NUNCA apaga work\ e data\
    # do usuario — /KEEPDATA=1 virou no-op de compatibilidade.
    assert 'usPostUninstall' in c
    for pasta in ('app', 'python', 'evidence'):
        # a copia de migracao (setup) cita '\evidence' antes do
        # DelTree da desinstalacao: ancora na linha do DelTree.
        linhas = [x.strip() for x in c.splitlines()
                  if x.strip().startswith('DelTree(Raiz')
                  and "'\\%s'" % pasta in x]
        assert linhas, pasta
    assert "DelTree(RaizGlobal + '\\work'" not in c
    assert "DelTree(RaizGlobal + '\\data'" not in c
    assert 'ManterDados' not in c
    # dica (a) do dono (09/12): RemoveDir falha so em log (nunca dialog de
    # erro) e a mensagem final diz ONDE ficaram os dados preservados.
    assert 'if not RemoveDir(RaizGlobal) then' in c
    assert 'Log(' in c
    # dica (a) 03:37: caminho dos dados preservados gravado em
    # work\desinstalacao.log em QUALQUER modo (silencioso incluso).
    assert "SaveStringToFile(RaizGlobal + '\\work\\desinstalacao.log'" in c
    assert 'DeinitializeUninstall' in c
    assert "RaizGlobal + '\\work'" in c and "RaizGlobal + '\\data'" in c
    assert 'mbInformation' in c and 'not UninstallSilent' in c


def test_desinstalacao_log_append_e_cria_work_se_preciso():
    # ordem 03:46 do dono: o desinstalacao.log e APPEND (nao sobrescreve)
    # e work\ e criado se nao existir — um teste cobrindo os dois.
    c = _secao('Code')
    i_cria = c.index("CreateDir(RaizGlobal + '\\work')")
    i_save = c.index("SaveStringToFile(RaizGlobal + '\\work\\desinstalacao.log'")
    assert i_cria < i_save          # cria work\ antes de gravar
    # o ';' de fechamento nao serve de ancora (a mensagem PT tem ';')
    assert "RaizGlobal + '\\data' + #13#10, True);" in c  # True = append


def test_processos_da_instalacao_sao_encerrados_antes_de_apagar():
    r = _secao('UninstallRun').splitlines()
    r = [x for x in r if x.startswith('Filename:')]
    assert 'omni-parar-processos.ps1' in r[0]
    assert '-Remover' in r[1]          # a lista de tarefas ainda existe
    assert "$_.Name -notlike 'unins*'" in PARAR
    assert '$_.ProcessId -ne $PID' in PARAR
    assert '$prefixo=$alvo' in PARAR     # so processos dentro da pasta


def test_tray_grava_erro_completo_em_work():
    assert 'function Log-TrayErro' in TRAY
    assert 'tray-erro.log' in TRAY
    assert 'InvocationInfo.ScriptLineNumber' in TRAY
    assert 'Log-TrayErro \'Abrir-Painel\' $_' in TRAY
    assert '-ErrorAction Stop' in TRAY


def test_remover_tarefas_achata_json_do_ps51_e_tem_rede_de_seguranca():
    bt = (RAIZ / 'ops' / 'painel' / 'omni-backup-task.ps1').read_text(
        encoding='utf-8')
    assert 'foreach($g in @($bruto)){ foreach($x in @($g)){ $itens+=$x } }' in bt
    assert "-like ('*-' + $idInst)" in bt
    assert 'Get-ScheduledTask -TaskPath $pasta' in bt
