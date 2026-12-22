# Bug 6: reabrir o app duplicava a janela do painel (backend unico,
# janela duplicada). Bug 7: setup por cima nao limpava app/painel e
# arquivo removido entre versoes reprovava o MANIFEST exato; build
# aceitava evidencia DRY de outro commit/sem zip e o motor instalado
# caia em HALT gate_evidencia.
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
TRAY = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(
    encoding='utf-8')
ISS = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(
    encoding='utf-8')
BUILD = (RAIZ / 'installer' / 'build_payload.ps1').read_text(
    encoding='utf-8')


def test_bandeja_foca_janela_existente_sem_duplicar():
    assert 'function Focar-PainelExistente' in TRAY
    assert "[OmniJanela]::Focar('Omni Day Trade')" in TRAY
    # segunda execucao (mutex) foca antes de abrir qualquer janela
    i = TRAY.index("Mutex($false,'OmniDayTradeTray')")
    bloco = TRAY[i:TRAY.index('exit 0', i)]
    assert 'Focar-PainelExistente' in bloco
    assert bloco.index('Focar-PainelExistente') < bloco.index(
        'Start-Process')
    # Abrir-Painel na raiz foca a existente e retorna sem abrir outra
    j = TRAY.index('function Abrir-Painel')
    f = TRAY[j:TRAY.index('function Parar-Tudo', j)]
    assert "if($Caminho -eq '/' -and (Focar-PainelExistente)){ return }" in f


def test_setup_por_cima_para_e_limpa_so_codigo():
    i = ISS.index('procedure CurStepChanged')
    bloco = ISS[i:ISS.index('procedure CurUninstallStepChanged', i)]
    assert 'ssInstall' in bloco
    assert 'omni-parar-processos.ps1' in bloco
    assert r"DelTree(Raiz + '\app', True, True, True)" in bloco
    assert r"DelTree(Raiz + '\painel', True, True, True)" in bloco
    # dados do usuario nunca entram na limpeza do setup: DelTree so
    # em app/painel. A copia da evidencia anterior para
    # work/arquivo-migracao (migracao segura) e leitura, nao limpeza.
    for proibido in (r"DelTree(Raiz + '\work'", r"DelTree(Raiz + '\data'",
                     r"DelTree(Raiz + '\backups'",
                     r"DelTree(Raiz + '\evidence'"):
        assert proibido not in bloco
    assert bloco.count('DelTree(') == 2
    assert 'arquivo-migracao\\evidencia-' in bloco
    assert 'Copy-Item -LiteralPath' in bloco


def test_build_recusa_evidencia_invalida_sem_switch_de_teste():
    assert '[switch]$PermitirEvidenciaTeste' in BUILD
    i = BUILD.index('if(-not $PermitirEvidenciaTeste){')
    bloco = BUILD[i:BUILD.index('if($evZipNome){', i)]
    assert 'code_hash -ne $Commit' in bloco
    assert "status -ne 'dry_ok'" in bloco
    assert 'sem zip_name' in bloco
    assert 'zip_sha256' in bloco
