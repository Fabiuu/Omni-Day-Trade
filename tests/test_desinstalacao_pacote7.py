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
    assert "{param:KEEPDATA|0}" in c and 'not UninstallSilent' in c
    assert 'MB_YESNO' in c and 'usPostUninstall' in c
    for pasta in ('app', 'python', 'evidence'):
        linha = [x for x in c.splitlines() if "'\\%s'" % pasta in x][0]
        assert linha.strip().startswith('DelTree(Raiz')
    i = c.index('if not ManterDados then')
    bloco = c[i:c.index('end;', i)]
    assert "'\\work'" in bloco and "'\\data'" in bloco
    assert 'RemoveDir(Raiz)' in c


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
