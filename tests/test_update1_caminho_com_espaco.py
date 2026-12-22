"""update1: pasta de instalacao COM espaco (causa provada do
ERR_CONNECTION_REFUSED no PC do dono, ordem).

Prova ESTATICA no Linux: o Start-Process -ArgumentList junta string[] com
espaco SEM aspas, entao todo caminho com espaco que o tray passava aos
filhos chegava quebrado. A prova DINAMICA (Windows) e o workflow
.github/workflows/prova-caminho-espaco.yml: instala em pasta com espaco e
verifica que o caminho chega ao processo filho como 1 argumento.

O --user-data-dir do iniciar-painel.ps1 NAO foi tocado: duas guardas
antigas pinam a linha atual (test_v22n_otimizacao_ram,
test_v22n_painel_launcher), o tray nao passa -PerfilDir e a correcao do
Start-OmniFilho ja cobre a chamada do iniciar-painel.ps1. Excecao para
aspas extras nessa linha ficou pendente de decisao do dono.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
TRAY = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(encoding='utf-8')
PAINEL = (RAIZ / 'ops' / 'painel' / 'iniciar-painel.ps1').read_text(encoding='utf-8')
CI = (RAIZ / '.github' / 'workflows' / 'prova-caminho-espaco.yml').read_text(encoding='utf-8')


def test_conversor_definido_com_aspas_e_escape():
    assert 'function ConvertTo-OmniArgLine' in TRAY
    # barra do fim dobrada e aspa interna escapada (contrato do CommandLineToArgvW)
    assert r"-replace '(\\+)$','$1$1'" in TRAY
    assert r"""-replace '(\\*)"','$1$1\"'""" in TRAY


def test_start_omnifilho_usa_a_linha_convertida():
    assert '-ArgumentList (ConvertTo-OmniArgLine $Argumentos)' in TRAY


def test_bootstrap_recebe_install_dir_pela_linha_convertida():
    alvo = ("-ArgumentList (ConvertTo-OmniArgLine @('-m',"
            "'engine.application.omni_app_bootstrap','--install-dir',$InstallDir))")
    assert alvo in TRAY
    # o padrao antigo (array cru) nao pode sobrar em nenhum Start-Process:
    # bootstrap (Get-OmniPlano) + updater (clique 'zip' e timer '--checar')
    # + gerador de evidencia forcado pelo watchdog (bug 17, via
    # Start-MigracaoEvidencia -> Start-OmniFilho, mesma linha convertida)
    assert '-ArgumentList @(' not in TRAY
    assert TRAY.count("'--install-dir',$InstallDir") == 4
    assert TRAY.count('-ArgumentList (ConvertTo-OmniArgLine @(') == 3


def test_tray_nao_passa_perfil_dir_ao_iniciar_painel():
    # por isso a linha pinada do --user-data-dir ficou fora do escopo
    assert '-PerfilDir' not in TRAY


def test_ci_instala_em_pasta_com_espaco_e_prova_argv():
    assert 'name: prova-caminho-com-espaco' in CI
    assert "'C:\\Omni Teste Com Espaco'" in CI
    assert 'ARGV_OK' in CI
    assert 'BOOTSTRAP_OK' in CI
    assert 'SEM_SOBRAS' in CI
