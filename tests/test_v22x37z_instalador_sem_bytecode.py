"""v22x37z: nada grava bytecode em app\\ (ensaio g). Testes estaticos de
string dos .ps1; o efeito real so se prova no Windows (hash de app\\)."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
TRAY = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(encoding='utf-8')
BUILD = (RAIZ / 'installer' / 'build_payload.ps1').read_text(encoding='utf-8')


def test_tray_define_pythondontwritebytecode_antes_de_subir_filhos():
    marca = "$env:PYTHONDONTWRITEBYTECODE='1'"
    assert TRAY.count(marca) == 1
    i = TRAY.index(marca)
    assert i < TRAY.index('Start-Process')
    assert i < TRAY.index('omni_app_bootstrap')


def test_build_sem_bytecode_no_smoke_e_limpa_pycache_do_payload():
    marca = "$env:PYTHONDONTWRITEBYTECODE='1'"
    assert BUILD.count(marca) == 1
    assert BUILD.index(marca) < BUILD.index("print('EMBED_OK')")
    assert "-Filter '__pycache__'" in BUILD
    assert BUILD.index("-Filter '__pycache__'") > BUILD.index("print('RUNNER_IMPORT_OK')")
    assert BUILD.index("-Filter '__pycache__'") < BUILD.index('# 4. Raiz do payload')


def test_limpeza_de_pycache_vem_depois_do_manifesto_sem_quebrar_o_conjunto():
    # o manifesto ja ignora __pycache__ (regex do passo 1b e _confere_manifesto)
    assert "__pycache__|\\.pytest_cache" in BUILD
