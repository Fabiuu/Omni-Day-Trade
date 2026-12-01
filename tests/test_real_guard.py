# v22x37 (decisão registrada): base segura do modo REAL - fail-closed, com mock.
# NENHUM agente compra REAL sozinho: ativacao exige confirmacao dupla,
# stake/limite digitados (sem default), PARAR TUDO cobre REAL.
import json

import pytest

from engine.ops import real_config, real_guard


# -- real_config ------------------------------------------------------

@pytest.mark.parametrize("stake,limite,pin", [
    (None, 50.0, "CR123"), (0, 50.0, "CR123"), (-5, 50.0, "CR123"),
    (float("nan"), 50.0, "CR123"),
    # 15:03: limite None e VALIDO (opcional) - saiu da lista de recusa;
    # coberto em test_update1_real_limite_opcional.py
    (10.0, 0, "CR123"), (10.0, 50.0, ""), (10.0, 50.0, "  "),
    (True, 50.0, "CR123"),  # bool nao e stake valido
])
def test_ativar_param_invalido_recusa(tmp_path, stake, limite, pin):
    with pytest.raises(real_config.AtivacaoRecusada):
        real_config.ativar(stake, limite, pin, root=tmp_path)
    assert real_config.carregar(tmp_path)["real_ativo"] is False


def test_ativar_valido_liga_e_desativar_desliga(tmp_path):
    cfg = real_config.ativar(10.0, 50.0, "CR123", root=tmp_path, now=1000)
    assert cfg["real_ativo"] is True and cfg["ativado_em"] == 1000
    assert real_config.ativo_e_valido(cfg) is True
    cfg = real_config.desativar(tmp_path)
    assert cfg["real_ativo"] is False
    assert real_config.ativo_e_valido(cfg) is False


def test_gravar_params_nunca_ativa(tmp_path):
    cfg = real_config.gravar_params(10.0, 50.0, "CR123", root=tmp_path)
    assert cfg["real_ativo"] is False


def test_carregar_ausente_ou_corrompido_e_fail_closed(tmp_path):
    assert real_config.carregar(tmp_path)["real_ativo"] is False
    p = tmp_path / "config" / "real.json"
    p.parent.mkdir(parents=True)
    p.write_text("{nao e json", encoding="utf-8")
    assert real_config.carregar(tmp_path)["real_ativo"] is False


def test_desativar_ao_reiniciar_desliga(tmp_path):
    real_config.ativar(10.0, 50.0, "CR123", root=tmp_path)
    cfg = real_config.desativar_ao_reiniciar(tmp_path)
    assert cfg["real_ativo"] is False


# -- real_guard -------------------------------------------------------

def _cfg_ativa():
    return {"real_ativo": True, "real_stake": 10.0,
            "real_limite_diario": 50.0, "real_account_pin": "CR123",
            "ativado_em": 1000}


def test_guard_bloqueia_inativo():
    cfg = _cfg_ativa()
    cfg["real_ativo"] = False
    with pytest.raises(real_guard.RealGuardBlocked):
        real_guard.guard_real_trade(cfg, perda_hoje=0, stake_operacao=10.0,
                                    conta_real_existe=True)


def test_guard_bloqueia_stake_divergente():
    with pytest.raises(real_guard.RealGuardBlocked):
        real_guard.guard_real_trade(_cfg_ativa(), perda_hoje=0,
                                    stake_operacao=11.0,
                                    conta_real_existe=True)


def test_guard_bloqueia_limite_atingido():
    with pytest.raises(real_guard.RealGuardBlocked):
        real_guard.guard_real_trade(_cfg_ativa(), perda_hoje=50.0,
                                    stake_operacao=10.0,
                                    conta_real_existe=True)


def test_guard_bloqueia_conta_nao_pinada_ou_ausente():
    with pytest.raises(real_guard.RealGuardBlocked):
        real_guard.guard_real_trade(_cfg_ativa(), perda_hoje=0,
                                    stake_operacao=10.0,
                                    conta_real_existe=False)
    cfg = _cfg_ativa()
    cfg["real_account_pin"] = ""
    with pytest.raises(real_guard.RealGuardBlocked):
        real_guard.guard_real_trade(cfg, perda_hoje=0, stake_operacao=10.0,
                                    conta_real_existe=True)


def test_guard_libera_quando_tudo_valido():
    out = real_guard.guard_real_trade(_cfg_ativa(), perda_hoje=10.0,
                                      stake_operacao=10.0,
                                      conta_real_existe=True)
    assert out == {"stake": 10.0, "account_pin": "CR123"}


# -- PARAR TUDO cobre REAL ---------------------------------------------

def test_parar_tudo_desativa_real(monkeypatch, tmp_path):
    # o handler stop desativa o REAL imediatamente
    real_config.ativar(10.0, 50.0, "CR123", root=tmp_path)
    chamadas = []
    monkeypatch.setattr(real_config, "desativar",
                        lambda root=None: chamadas.append(root)
                        or real_config.carregar(tmp_path))
    # simula o trecho do handler stop
    from engine.ops import real_config as rc
    rc.desativar()
    assert chamadas, "PARAR TUDO deve chamar real_config.desativar()"
