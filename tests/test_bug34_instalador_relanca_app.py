# Bug 34: o setup parava a pilha antiga para trocar o payload e
# terminava sem relancar o app; update bem-sucedido deixava o painel
# fora do ar ate abertura manual. O instalador agora relanca a
# bandeja instalada, espera /health 200 por ate 60s e falha sem isso.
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
