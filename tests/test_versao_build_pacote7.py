import json
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]
ISS = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(encoding='utf-8')
BUILD = (RAIZ / 'installer' / 'build_payload.ps1').read_text(encoding='utf-8')


def test_versao_x_y_z_e_hash_so_na_exibicao():
    # Bug 43: instalador e manifest da release nunca divergem. Numa
    # PR de release os dois sobem juntos via extra-files; fora dela
    # os dois apontam a ultima release publicada.
    manifest = json.loads(
        (RAIZ / '.release-please-manifest.json').read_text(encoding='utf-8'))
    assert f'#define MyAppVersion "{manifest["."]}"' in ISS
    assert 'x-release-please-version' in ISS
    assert '#ifndef MyAppBuild' in ISS and '#define MyAppBuild "local"' in ISS
    assert 'AppVersion={#MyAppVersion}+{#MyAppBuild}' in ISS
    assert ('OutputBaseFilename=OmniDayTrade-Setup-{#MyAppVersion}+'
            '{#MyAppBuild}') in ISS
    # o payload\VERSION continua sendo so X.Y.Z (o updater compara isso)
    assert re.search(r'#define MyAppVersion "\d+\.\d+\.\d+"', ISS)
    assert "'#define MyAppVersion \"([^\"]+)\"'" in BUILD


def test_release_please_usa_so_manifest_e_config():
    # Bug 43: inputs legados de release unica (release-type,
    # bump-files, extra-json-updates) faziam a action ignorar o
    # extra-files do config e o .iss ficava atrasado.
    wf = (RAIZ / '.github' / 'workflows' / 'release-please.yml').read_text(
        encoding='utf-8')
    assert 'manifest-file: .release-please-manifest.json' in wf
    assert 'config-file: release-please-config.json' in wf
    for legado in ('release-type:', 'bump-files:', 'extra-json-updates:',
                   'package-name:', 'changelog-title:'):
        assert legado not in wf
    cfg = json.loads(
        (RAIZ / 'release-please-config.json').read_text(encoding='utf-8'))
    extra = cfg['packages']['.']['extra-files']
    assert {'type': 'generic', 'path': 'installer/omni_day_trade.iss'} in extra


def test_guia_do_dono_tem_smartscreen_e_tasks_sem_aspas():
    md = (RAIZ / 'installer' / 'LEIA-ME-INSTALADOR.md').read_text(
        encoding='utf-8')
    assert 'Mais informacoes' in md and 'Executar assim mesmo' in md
    assert '/TASKS=backupdiario,backuphorario' in md
    assert '/KEEPDATA=1' in md
    # regra dura da empresa segue intacta
    assert 'NAO contornar' in md
