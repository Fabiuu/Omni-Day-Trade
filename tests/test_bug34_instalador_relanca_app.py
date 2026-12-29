# Bug 34: o setup parava a pilha antiga para trocar o payload e
# terminava sem relancar o app; update bem-sucedido deixava o painel
# fora do ar ate abertura manual. O instalador agora relanca o app,
# espera /health 200 por ate 60s e falha sem isso.
# Bug do relaunch direto: instancia subida direto pelo instalador
# ficava sem dado e morria em silencio; a mesma pilha subida pela
# tarefa oficial OmniAppStart operava. O helper dispara a tarefa
# (schtasks /Run) quando ela existe e so cai para o lancamento direto
# logado sem a tarefa ou com /Run recusado.
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
HELPER = (RAIZ / 'ops' / 'painel' /
          'omni-reabrir-pos-instalacao.ps1').read_text(encoding='ascii')
ISS = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(
    encoding='utf-8')
DRY = (RAIZ / '.github' / 'workflows' / 'dry-windows.yml').read_text(
    encoding='utf-8')


def test_helper_sobe_bandeja_e_espera_health_60s():
    assert '[int]$TimeoutSec=60' in HELPER
    assert 'omni-tray.ps1' in HELPER
    assert 'Start-Process' in HELPER
    # destacado de verdade: redirect corta a heranca de handles do
    # setup/CI (sem isso o step espera EOF do pipe da bandeja viva)
    assert '-RedirectStandardOutput $saida' in HELPER
    assert '-RedirectStandardError $erro' in HELPER
    assert 'reabrir-tray.out.log' in HELPER
    assert "'http://127.0.0.1:{0}/health'" in HELPER
    assert '$resp.StatusCode -eq 200' in HELPER
    assert 'RELAUNCH_OK' in HELPER
    # sem painel no limite: erro (exit nonzero via throw), nunca sucesso
    assert 'painel nao respondeu /health 200 em {0}s' in HELPER


def test_helper_prefere_tarefa_oficial_omniappstart():
    # tarefa oficial e o padrao; nome validado (sem injecao de argumento)
    assert "[string]$TarefaApp='OmniAppStart'" in HELPER
    assert "$TarefaApp -notmatch '^[A-Za-z0-9_.-]+$'" in HELPER
    # ordem: consulta a tarefa, dispara /Run, e o lancamento direto da
    # bandeja so aparece depois, como fallback
    i_query = HELPER.index("Invoke-Schtasks @('/Query','/TN',$TarefaApp)")
    i_run = HELPER.index("Invoke-Schtasks @('/Run','/TN',$TarefaApp)")
    i_direto = HELPER.index("Start-Process -FilePath 'powershell.exe'")
    assert i_query < i_run < i_direto
    # fallback direto so sem tarefa ou com /Run recusado, sempre logado
    assert "if($via -ne 'tarefa'){" in HELPER
    assert 'RELAUNCH_VIA_TAREFA' in HELPER
    assert HELPER.count('RELAUNCH_FALLBACK_DIRETO') == 2
    assert 'reabrir-pos-instalacao.log' in HELPER
    # via registrada no sucesso e na falha (diagnostico sem adivinhar)
    assert 'RELAUNCH_OK via={0}' in HELPER
    assert 'RELAUNCH_FALHA via={0}' in HELPER


def test_setup_relanca_no_pos_install_e_falha_sem_painel():
    i = ISS.index('procedure CurStepChanged')
    bloco = ISS[i:ISS.index('procedure CurUninstallStepChanged', i)]
    assert 'ssPostInstall' in bloco
    assert 'omni-reabrir-pos-instalacao.ps1' in bloco
    assert '-TimeoutSec 60' in bloco
    assert 'ewWaitUntilTerminated' in bloco
    assert 'if ResultCode <> 0 then' in bloco
    assert "RaiseException('setup: painel nao respondeu em 60s" in bloco


def test_windows_dry_confere_relancamento_do_instalador():
    i = DRY.index('install into path WITH SPACES')
    bloco = DRY[i:DRY.index('tray argv proof', i)]
    assert 'omni-reabrir-pos-instalacao.ps1' in bloco
    assert "Invoke-WebRequest -Uri 'http://127.0.0.1:3100/health'" in bloco
    assert 'INSTALL_RELAUNCH_OK' in bloco
    # prova dinamica da via oficial: tarefa criada antes do install e
    # log do helper exigido com RELAUNCH_VIA_TAREFA, sem fallback
    assert "Register-ScheduledTask -TaskName 'OmniAppStart'" in bloco
    assert bloco.index('OmniAppStart') < bloco.index('INSTALL_RELAUNCH_OK')
    assert 'RELAUNCH_VIA_TAREFA' in bloco
    assert 'INSTALL_RELAUNCH_VIA_TAREFA_OK' in bloco
    assert "Unregister-ScheduledTask -TaskName 'OmniAppStart'" in bloco
    # a pilha relancada e parada antes das sondas seguintes (porta livre)
    assert 'omni-parar-processos.ps1' in bloco
    assert bloco.index('INSTALL_RELAUNCH_OK') < bloco.index(
        'omni-parar-processos.ps1')


def test_windows_dry_timeout_duro():
    # job e step com teto curto: step travado falha rapido, nao em 60min
    assert 'timeout-minutes: 20' in DRY
    assert 'timeout-minutes: 60' not in DRY
    i = DRY.index('install into path WITH SPACES')
    bloco = DRY[i:DRY.index('tray argv proof', i)]
    assert 'timeout-minutes: 6' in bloco
    assert 'WaitForExit(240000)' in bloco
    assert 'install timeout duro 240s' in bloco
