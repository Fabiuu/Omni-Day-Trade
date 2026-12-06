import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner


def test_forex_cfg_boot_le_env_e_loga(monkeypatch, capsys):
    monkeypatch.setenv('ODT_FOREX_STAKE_USD', '2.35')
    monkeypatch.setenv('ODT_FOREX_LIMITE_PERDA_SESSAO_USD', '2')

    cfg = runner._forex_cfg_boot()

    assert cfg.stake_usd == Decimal('2.35')
    captura = capsys.readouterr()
    assert captura.out == ""
    linhas = [json.loads(linha) for linha in captura.err.splitlines()]
    logs = [linha['forex_cfg_log'] for linha in linhas
            if 'forex_cfg_log' in linha]
    assert any('stake=2.35' in linha for linha in logs)
    assert any('aviso: limite de perda menor que 1 entrada' in linha
               for linha in logs)


def test_forex_cfg_boot_default_sem_limite(monkeypatch, capsys):
    for nome in ('ODT_FOREX_STAKE_USD', 'ODT_FOREX_LIMITE_PERDA_SESSAO_USD',
                 'ODT_FOREX_LIMITE_PERDA_DIA_USD'):
        monkeypatch.delenv(nome, raising=False)

    cfg = runner._forex_cfg_boot()

    assert cfg.stake_usd == Decimal('1')
    assert cfg.limite_perda_sessao_usd is None
    assert cfg.limite_perda_diaria_usd is None
    captura = capsys.readouterr()
    assert captura.out == ""
    linhas = [json.loads(linha) for linha in captura.err.splitlines()]
    assert any('limite de perda: DESLIGADO' in linha.get('forex_cfg_log', '')
               for linha in linhas)


def test_forex_cfg_boot_recusa_abaixo_do_minimo(monkeypatch, capsys):
    monkeypatch.setenv('ODT_FOREX_STAKE_USD', '0.34')

    with pytest.raises(ValueError):
        runner._forex_cfg_boot()

    captura = capsys.readouterr()
    assert captura.out == ""
    linhas = [json.loads(linha) for linha in captura.err.splitlines()]
    assert any('forex_cfg_recusada' in linha.get('forex_cfg_log', '')
               for linha in linhas)


def test_runner_injeta_cfg_nos_dois_sitios():
    fonte = (Path(__file__).parents[1] / 'scripts' /
             'aceite_1_live_demo.py').read_text(encoding='utf-8')
    ocorrencias = list(re.finditer(r'RiskManager\(RiskLimits\(', fonte))

    assert len(ocorrencias) == 2
    for ocorrencia in ocorrencias:
        assert 'forex_cfg=_forex_cfg_boot()' in fonte[
            ocorrencia.start():ocorrencia.start() + 200]
