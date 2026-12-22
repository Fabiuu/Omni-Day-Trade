"""v22x37z: setup Inno por cima preserva work\\, data\\, cofre e config.

Prova ESTATICA do .iss e do build_payload.ps1 + simulacao local da semantica
do Inno (sobrescreve o que o payload traz, nunca apaga o resto). Nao e prova
do Inno real: isso so se prova instalando v0 e v1 no Windows.
"""
import re
import shutil
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ISS = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(encoding='utf-8')
BUILD = (RAIZ / 'installer' / 'build_payload.ps1').read_text(encoding='utf-8')
TRAY = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(encoding='utf-8')


def _secao(nome):
    m = re.search(r'^\[%s\]\n(.*?)(?=^\[|\Z)' % nome, ISS, re.S | re.M)
    return m.group(1) if m else ''


def test_files_so_traz_payload_e_icone():
    linhas = [l for l in _secao('Files').splitlines()
              if l.strip() and not l.lstrip().startswith(';')]
    assert len(linhas) == 4
    assert 'Source: "payload\\*"' in linhas[0]
    assert 'DestDir: "{app}"' in linhas[0]
    # bug 20: evidence\ fora da sobrescrita (reuso no update)
    assert 'Excludes: "evidence\\*"' in linhas[0]
    assert 'Source: "payload\\evidence\\*"' in linhas[1]
    assert 'onlyifdoesntexist' in linhas[1]
    assert 'Source: "omni.ico"' in linhas[2]
    # icone versionado fura o cache de icones do Windows no update
    assert 'DestName: "omni-{#MyAppVersion}.ico"' in linhas[3]
    for l in linhas:
        assert 'deleteafterinstall' not in l.lower()


def test_sem_secoes_que_apagam():
    for sec in ('InstallDelete', 'UninstallDelete'):
        assert not re.search(r'^\[%s\]' % sec, ISS, re.M)


def test_appid_fixo_e_diretorio_do_usuario():
    assert '#define MyAppId "{{CFD3CE67-81A8-4DC1-9042-0186C17C20F5}"' in ISS
    assert 'DefaultDirName={userdocs}\\OmniDayTrade' in ISS
    assert 'PrivilegesRequired=lowest' in ISS


def test_build_nao_poe_arquivos_em_data_nem_work():
    # data\ e work\ nascem como diretorios vazios no payload
    assert BUILD.count("New-Item -ItemType Directory -Path (Join-Path $payload 'data')") == 1
    assert BUILD.count("New-Item -ItemType Directory -Path (Join-Path $payload 'work')") == 1
    for alvo in ("$payload 'data'", "$payload 'work'"):
        for l in BUILD.splitlines():
            if alvo in l:
                assert 'New-Item -ItemType Directory' in l, l
    assert "'work\\" not in BUILD.replace("(Join-Path $payload 'work')", '')


def test_segredo_e_config_fora_do_payload():
    # token DEMO/LLM no cofre do Windows; config-local.json fica em work\
    assert 'config-local' not in BUILD and 'DerivToken' not in BUILD
    assert 'OMNIDAYT_FOREX_ROOT' not in BUILD


def test_simulacao_setup_por_cima_preserva_estado(tmp_path):
    inst = tmp_path / 'inst'
    (inst / 'app').mkdir(parents=True)
    (inst / 'app' / 'velho.py').write_text('v0')
    (inst / 'work' / 'agents-memory').mkdir(parents=True)
    (inst / 'work' / 'agents-memory' / 'm.sqlite').write_bytes(b'mem')
    (inst / 'work' / 'config-local.json').write_text('{"retencao_dias": 30}')
    (inst / 'data').mkdir()
    (inst / 'data' / 'omni.db').write_bytes(b'db')
    pay = tmp_path / 'payload'
    (pay / 'app').mkdir(parents=True)
    (pay / 'app' / 'novo.py').write_text('v1')
    (pay / 'data').mkdir()
    (pay / 'work').mkdir()
    # Inno: copia payload\* por cima, sem apagar o que ja existe
    shutil.copytree(pay, inst, dirs_exist_ok=True)
    assert (inst / 'work' / 'agents-memory' / 'm.sqlite').read_bytes() == b'mem'
    assert (inst / 'work' / 'config-local.json').read_text() == (
        '{"retencao_dias": 30}')
    assert (inst / 'data' / 'omni.db').read_bytes() == b'db'
    assert (inst / 'app' / 'novo.py').exists()
    # e o problema conhecido: o Inno nao apaga arquivo removido de app\
    assert (inst / 'app' / 'velho.py').exists()


def test_atalhos_do_updater_zip_e_setup():
    assert '--modo zip"' in ISS and '--modo setup"' in ISS
    assert 'Verificar atualizacoes' in ISS
    assert 'Reinstalar setup (updater mudou)' in ISS


def test_tray_avisa_atualizado_uma_vez():
    assert "work\\update-status.json" in TRAY
    assert "'Atualizado para v'" in TRAY
    assert "-not $ud.avisado" in TRAY
    assert TRAY.index('Atualizado para v') < TRAY.index(
        '[System.Windows.Forms.Application]::Run()')
