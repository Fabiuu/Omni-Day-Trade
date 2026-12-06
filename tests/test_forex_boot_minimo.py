import json
from decimal import Decimal

import pytest

from engine.risk.forex_stake_cfg import abre_cfg_da_sessao
import scripts.aceite_1_live_demo as runner


def test_minimo_resolvido_recusa_stake_abaixo_e_emite_motivo():
    linhas = []

    with pytest.raises(ValueError) as erro:
        abre_cfg_da_sessao(
            {"ODT_FOREX_STAKE_USD": "0.40"},
            linhas.append,
            minimo=Decimal("0.50"),
            fonte_minimo="contracts_for",
        )

    assert "0.50" in str(erro.value)
    assert any(linha.startswith("forex_cfg_recusada: ") and "0.50" in linha
               for linha in linhas)


def test_minimo_resolvido_aceita_stake_no_limite_e_emite_fonte():
    linhas = []

    cfg = abre_cfg_da_sessao(
        {"ODT_FOREX_STAKE_USD": "0.50"},
        linhas.append,
        minimo=Decimal("0.50"),
        fonte_minimo="contracts_for",
    )

    assert cfg.stake_usd == Decimal("0.50")
    assert "forex_minimo_stake: fonte=contracts_for valor=0.50" in linhas


def test_sem_minimo_emite_reserva_e_aplica_minimo_deriv():
    linhas = []

    with pytest.raises(ValueError):
        abre_cfg_da_sessao({"ODT_FOREX_STAKE_USD": "0.34"}, linhas.append)

    assert "forex_minimo_stake: fonte=reserva valor=0.35" in linhas
    assert any(linha.startswith("forex_cfg_recusada: ") and "0.35" in linha
               for linha in linhas)

    linhas.clear()
    cfg = abre_cfg_da_sessao({"ODT_FOREX_STAKE_USD": "0.35"}, linhas.append)

    assert cfg.stake_usd == Decimal("0.35")
    assert "forex_minimo_stake: fonte=reserva valor=0.35" in linhas


def test_minimo_sem_fonte_e_recusado():
    with pytest.raises(ValueError):
        abre_cfg_da_sessao(
            {"ODT_FOREX_STAKE_USD": "0.50"},
            lambda _: None,
            minimo=Decimal("0.50"),
        )


def test_runner_repassa_minimo_resolvido_e_registra_recusa(monkeypatch, capsys):
    monkeypatch.setenv("ODT_FOREX_STAKE_USD", "0.40")

    with pytest.raises(ValueError):
        runner._forex_cfg_boot(
            minimo=Decimal("0.5"),
            fonte_minimo="proposal",
        )

    captura = capsys.readouterr()
    assert captura.out == ""
    linhas = [json.loads(linha) for linha in captura.err.splitlines()]
    assert any("forex_cfg_recusada" in linha.get("forex_cfg_log", "")
               for linha in linhas)
