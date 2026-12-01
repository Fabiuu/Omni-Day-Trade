import pytest

from engine.ops import real_config, real_executor, real_guard


def _executor(tmp_path):
    return real_executor.RealExecutor(root=tmp_path)


def test_ativo_fail_closed_sem_config(tmp_path):
    assert _executor(tmp_path).ativo() is False


def test_ativo_true_so_quando_ativado_e_valido(tmp_path):
    real_config.ativar(10.0, 50.0, "CR123", root=tmp_path)
    assert _executor(tmp_path).ativo() is True
    real_config.desativar(tmp_path)
    assert _executor(tmp_path).ativo() is False


def test_ativo_false_apos_reiniciar(tmp_path):
    real_config.ativar(10.0, 50.0, "CR123", root=tmp_path)
    real_config.desativar_ao_reiniciar(tmp_path)
    assert _executor(tmp_path).ativo() is False


def test_guard_compra_bloqueia_inativo(tmp_path):
    with pytest.raises(real_guard.RealGuardBlocked):
        _executor(tmp_path).guard_compra(
            perda_hoje=0.0, stake_operacao=10.0, conta_real_existe=True)


def test_guard_compra_bloqueia_limite_atingido(tmp_path):
    real_config.ativar(10.0, 50.0, "CR123", root=tmp_path)
    with pytest.raises(real_guard.RealGuardBlocked):
        _executor(tmp_path).guard_compra(
            perda_hoje=50.0, stake_operacao=10.0, conta_real_existe=True)


def test_guard_compra_bloqueia_stake_divergente(tmp_path):
    real_config.ativar(10.0, 50.0, "CR123", root=tmp_path)
    with pytest.raises(real_guard.RealGuardBlocked):
        _executor(tmp_path).guard_compra(
            perda_hoje=0.0, stake_operacao=9.0, conta_real_existe=True)


def test_guard_compra_bloqueia_conta_ausente(tmp_path):
    real_config.ativar(10.0, 50.0, "CR123", root=tmp_path)
    with pytest.raises(real_guard.RealGuardBlocked):
        _executor(tmp_path).guard_compra(
            perda_hoje=0.0, stake_operacao=10.0, conta_real_existe=False)


def test_guard_compra_libera_valido(tmp_path):
    real_config.ativar(10.0, 50.0, "CR123", root=tmp_path)
    out = _executor(tmp_path).guard_compra(
        perda_hoje=0.0, stake_operacao=10.0, conta_real_existe=True)
    assert out == {"stake": 10.0, "account_pin": "CR123"}


def test_marca_operacao_e_real():
    assert real_executor.RealExecutor.marca_operacao() == "REAL"
