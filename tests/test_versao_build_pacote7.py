import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]
ISS = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(encoding='utf-8')
BUILD = (RAIZ / 'installer' / 'build_payload.ps1').read_text(encoding='utf-8')


def test_versao_x_y_z_e_hash_so_na_exibicao():
    # versao DECIDIDA pelo dono (09/12): 1.1.0, update por cima do 1.0.0
    assert '#define MyAppVersion "1.1.0"' in ISS
    assert '#ifndef MyAppBuild' in ISS and '#define MyAppBuild "local"' in ISS
    assert 'AppVersion={#MyAppVersion}+{#MyAppBuild}' in ISS
    assert ('OutputBaseFilename=OmniDayTrade-Setup-{#MyAppVersion}+'
            '{#MyAppBuild}') in ISS
    # o payload\VERSION continua sendo so X.Y.Z (o updater compara isso)
    assert re.search(r'#define MyAppVersion "\d+\.\d+\.\d+"', ISS)
    assert "'#define MyAppVersion \"([^\"]+)\"'" in BUILD


def test_guia_do_dono_tem_smartscreen_e_tasks_sem_aspas():
    md = (RAIZ / 'installer' / 'LEIA-ME-INSTALADOR.md').read_text(
        encoding='utf-8')
    assert 'Mais informacoes' in md and 'Executar assim mesmo' in md
    assert '/TASKS=backupdiario,backuphorario' in md
    assert '/KEEPDATA=1' in md
    # regra dura da empresa segue intacta
    assert 'NAO contornar' in md
