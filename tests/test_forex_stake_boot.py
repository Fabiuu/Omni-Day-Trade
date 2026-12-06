from decimal import Decimal

import pytest

from engine.risk.forex_stake_cfg import (
    abre_cfg_da_sessao,
    DERIV_MINIMO_STAKE_USD,
)


def test_minimo_stake_deriv_e_documentado_com_valor_correto():
    assert DERIV_MINIMO_STAKE_USD == Decimal("0.35")


def test_abre_cfg_da_sessao_emite_configuracao_padrao_e_limite_desligado():
    linhas = []

    cfg = abre_cfg_da_sessao({}, linhas.append)

    assert cfg.stake_usd == Decimal("1")
    assert cfg.limite_perda_sessao_usd is None
    assert cfg.limite_perda_diaria_usd is None
    assert linhas[0] == "forex_minimo_stake: fonte=reserva valor=0.35"
    assert linhas[1:] == [
        "forex_cfg: stake=1 limite_sessao=DESLIGADO limite_diario=DESLIGADO",
        "limite de perda: DESLIGADO",
    ]


def test_abre_cfg_da_sessao_emite_aviso_para_limite_menor_que_stake():
    linhas = []

    cfg = abre_cfg_da_sessao(
        {
            "ODT_FOREX_STAKE_USD": "2.35",
            "ODT_FOREX_LIMITE_PERDA_SESSAO_USD": "2",
        },
        linhas.append,
    )

    assert cfg.avisos == ("limite de perda menor que 1 entrada",)
    assert "aviso: limite de perda menor que 1 entrada" in linhas


def test_abre_cfg_da_sessao_recusa_stake_abaixo_do_minimo_deriv():
    linhas = []

    with pytest.raises(ValueError) as erro:
        abre_cfg_da_sessao({"ODT_FOREX_STAKE_USD": "0.34"}, linhas.append)

    assert "0.35" in str(erro.value)
    assert linhas[0] == "forex_minimo_stake: fonte=reserva valor=0.35"
    assert len(linhas) == 2
    assert linhas[1].startswith("forex_cfg_recusada: ")
    assert "0.35" in linhas[1]


def test_abre_cfg_da_sessao_aceita_stake_no_minimo_deriv():
    linhas = []

    cfg = abre_cfg_da_sessao({"ODT_FOREX_STAKE_USD": "0.35"}, linhas.append)

    assert cfg.stake_usd == Decimal("0.35")
    assert linhas[0] == "forex_minimo_stake: fonte=reserva valor=0.35"
    assert linhas[1] == (
        "forex_cfg: stake=0.35 limite_sessao=DESLIGADO "
        "limite_diario=DESLIGADO"
    )


@pytest.mark.parametrize("stake", ["2.355", "0", "-1", "abc"])
def test_abre_cfg_da_sessao_recusa_stake_invalida_e_emite_motivo(stake):
    linhas = []

    with pytest.raises(ValueError):
        abre_cfg_da_sessao({"ODT_FOREX_STAKE_USD": stake}, linhas.append)

    assert linhas[0] == "forex_minimo_stake: fonte=reserva valor=0.35"
    assert len(linhas) == 2
    assert linhas[1].startswith("forex_cfg_recusada: ")
