# v22x36o (decisão registrada item 1): ao reiniciar o app/PC o REAL volta
# DESLIGADO (a DEMO sobe sozinha). O boot do supervisor de producao
# chama `python -m engine.ops.real_config desativar-ao-reiniciar` ANTES
# de lancar o runner e aborta o boot se o desligamento falhar
# (fail-closed). Sem PowerShell no CI: a prova do ps1 e estrutural
# (mesmo padrao de tests/test_host_harness_contract.py) e a prova
# funcional roda o main do real_config.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.ops import real_config

SUPERVISOR = (Path(__file__).resolve().parent.parent
              / 'ops' / 'host' / 'supervisor_producao.ps1').read_text(
                  encoding='utf-8-sig')


def test_main_desativar_ao_reiniciar_desliga(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_REAL_CONFIG_ROOT', str(tmp_path))
    real_config.ativar(10.0, 50.0, 'pin-boot', root=tmp_path)
    assert real_config.ativo_e_valido(real_config.carregar(tmp_path))
    rc = real_config.main(['desativar-ao-reiniciar'])
    assert rc == 0
    cfg = real_config.carregar(tmp_path)
    assert cfg['real_ativo'] is False
    assert real_config.ativo_e_valido(cfg) is False
    # Params preservados (so desliga; religar e so por clique do dono).
    assert cfg['real_stake'] == 10.0


def test_main_sem_config_previa_e_noop_fail_closed(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_REAL_CONFIG_ROOT', str(tmp_path))
    rc = real_config.main(['desativar-ao-reiniciar'])
    assert rc == 0
    assert real_config.carregar(tmp_path)['real_ativo'] is False


def test_supervisor_boot_chama_desligamento_antes_do_runner():
    assert 'engine.ops.real_config' in SUPERVISOR
    assert 'desativar-ao-reiniciar' in SUPERVISOR
    # Ordem DENTRO do Invoke-SupervisorProducao: o desligamento vem
    # ANTES do primeiro launch (New-TrialDir abre a sessao do runner).
    corpo = SUPERVISOR[SUPERVISOR.index('function Invoke-SupervisorProducao'):]
    i_desliga = corpo.index('desativar-ao-reiniciar')
    i_launch = corpo.index('New-TrialDir')
    assert i_desliga < i_launch


def test_supervisor_boot_aborta_se_o_desligamento_falhar():
    assert '$realBootRc -ne 0' in SUPERVISOR
    assert 'boot abortado (fail-closed)' in SUPERVISOR
    i_rc = SUPERVISOR.index('$realBootRc -ne 0')
    i_ret = SUPERVISOR.index('return 1', i_rc)
    assert i_ret > i_rc
