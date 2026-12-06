from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from engine.risk.forex_stake_cfg import (
    ForexCfg,
    cfg_do_env,
    parse_limite_usd,
    parse_stake_usd,
    avisos_limites,
)


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("1", Decimal("1")),
        ("2.35", Decimal("2.35")),
        ("10000", Decimal("10000")),
        ("0.35", Decimal("0.35")),
    ],
)
def test_parse_stake_usd_aceita_valores_validos_e_sem_teto(valor, esperado):
    resultado = parse_stake_usd(valor)

    assert resultado == esperado
    assert isinstance(resultado, Decimal)


def test_parse_stake_usd_aceita_minimo_deriv_inclusivamente():
    assert parse_stake_usd("0.35", minimo=Decimal("0.35")) == Decimal("0.35")


def test_parse_stake_usd_recusa_valor_abaixo_do_minimo_com_motivo():
    with pytest.raises(ValueError, match="invalid_stake_usd") as erro:
        parse_stake_usd("0.34", minimo=Decimal("0.35"))

    assert "minimo" in str(erro.value).lower() or "mínimo" in str(erro.value).lower()


@pytest.mark.parametrize(
    "valor",
    ["0", "-1", "abc", "", "1.234", "nan", "inf", None],
)
def test_parse_stake_usd_recusa_valores_invalidos(valor):
    with pytest.raises(ValueError, match="invalid_stake_usd"):
        parse_stake_usd(valor)


def test_parse_stake_usd_recusa_tres_casas_decimais_mesmo_com_zero_final():
    with pytest.raises(ValueError, match="invalid_stake_usd"):
        parse_stake_usd("2.350")


@pytest.mark.parametrize("valor", [None, "", "   "])
def test_parse_limite_usd_vazio_desliga_limite(valor):
    assert parse_limite_usd(valor) is None


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [("10", Decimal("10")), ("2.35", Decimal("2.35"))],
)
def test_parse_limite_usd_aceita_valores_validos(valor, esperado):
    assert parse_limite_usd(valor) == esperado


@pytest.mark.parametrize("valor", ["0", "-5", "abc", "1.234", "nan"])
def test_parse_limite_usd_recusa_valores_invalidos(valor):
    with pytest.raises(ValueError, match="invalid_limite_usd"):
        parse_limite_usd(valor)


def test_cfg_do_env_define_stake_padrao_e_limites_desligados():
    cfg = cfg_do_env({})

    assert isinstance(cfg, ForexCfg)
    assert cfg.stake_usd == Decimal("1")
    assert cfg.limite_perda_sessao_usd is None
    assert cfg.limite_perda_diaria_usd is None


def test_cfg_do_env_le_stake_manual():
    cfg = cfg_do_env({"ODT_FOREX_STAKE_USD": "2.35"})

    assert cfg.stake_usd == Decimal("2.35")


def test_cfg_do_env_le_stake_e_limites_de_perda():
    cfg = cfg_do_env(
        {
            "ODT_FOREX_STAKE_USD": "2.35",
            "ODT_FOREX_LIMITE_PERDA_SESSAO_USD": "10",
            "ODT_FOREX_LIMITE_PERDA_DIARIA_USD": "50",
        }
    )

    assert cfg.stake_usd == Decimal("2.35")
    assert cfg.limite_perda_sessao_usd == Decimal("10")
    assert cfg.limite_perda_diaria_usd == Decimal("50")


def test_cfg_do_env_nao_substitui_stake_invalida_pelo_padrao():
    with pytest.raises(ValueError, match="invalid_stake_usd"):
        cfg_do_env({"ODT_FOREX_STAKE_USD": "abc"})


def test_cfg_do_env_recusa_limite_invalido():
    with pytest.raises(ValueError, match="invalid_limite_usd"):
        cfg_do_env({"ODT_FOREX_LIMITE_PERDA_SESSAO_USD": "0"})


def test_forex_cfg_e_congelado():
    cfg = ForexCfg(
        stake_usd=Decimal("1"),
        limite_perda_sessao_usd=None,
        limite_perda_diaria_usd=None,
    )

    with pytest.raises(FrozenInstanceError):
        cfg.stake_usd = Decimal("2")


def test_avisos_limites_avisa_limite_de_sessao_menor_que_stake():
    assert avisos_limites(Decimal("2"), Decimal("1"), None) == (
        "limite de perda menor que 1 entrada",
    )


@pytest.mark.parametrize("limite", [Decimal("2"), Decimal("3"), None])
def test_avisos_limites_sem_aviso_quando_igual_maior_ou_desligado(limite):
    assert avisos_limites(Decimal("2"), limite, None) == ()


def test_avisos_limites_avisa_limite_diario_menor_que_stake():
    assert avisos_limites(Decimal("2"), None, Decimal("1")) == (
        "limite de perda menor que 1 entrada",
    )


def test_avisos_limites_avisa_os_dois_quando_ambos_menores():
    assert avisos_limites(Decimal("2"), Decimal("1"), Decimal("1")) == (
        "limite de perda menor que 1 entrada",
        "limite de perda menor que 1 entrada",
    )


def test_cfg_do_env_com_limite_menor_que_stake_roda_com_aviso():
    cfg = cfg_do_env(
        {
            "ODT_FOREX_STAKE_USD": "2.35",
            "ODT_FOREX_LIMITE_PERDA_SESSAO_USD": "1",
        }
    )

    assert cfg.avisos == ("limite de perda menor que 1 entrada",)
