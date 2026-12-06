from decimal import Decimal
import inspect

import pytest

from scripts import launcher_demo_continuo as L
from scripts.launcher_demo_continuo import ConfigContinuo, argv_runner


def _config(stake_usd):
    return ConfigContinuo(
        runner_root='/runner',
        runner_commit='a' * 40,
        work_root='/work',
        db_path='/work/db.sqlite',
        evidence_path='/work/evidence.json',
        pin='DUMMY0000',
        stake_usd=stake_usd,
    )


def test_launcher_sem_stake_fixo_proprio():
    assert not hasattr(L, 'STAKE_USD_FIXO')


def test_launcher_importa_modulo_novo():
    assert 'engine.risk.forex_stake_cfg' in inspect.getsource(L)


def test_config_continuo_aceita_stake_decimal_configurada():
    argv_runner(_config(Decimal('2.35')))


@pytest.mark.parametrize('stake', [0, Decimal('-1'), '2.35'])
def test_config_continuo_recusa_stake_invalida(stake):
    with pytest.raises(ValueError):
        argv_runner(_config(stake))


def test_stake_default_vem_do_env_via_modulo_novo(monkeypatch):
    args_validos = {
        'runner_root': '/runner',
        'runner_commit': 'a' * 40,
        'work_root': '/work',
        'db_path': '/work/db.sqlite',
        'evidence_path': '/work/evidence.json',
        'pin': 'DUMMY0000',
    }

    monkeypatch.setenv('ODT_FOREX_STAKE_USD', '2.35')
    assert ConfigContinuo(**args_validos).stake_usd == Decimal('2.35')

    monkeypatch.delenv('ODT_FOREX_STAKE_USD', raising=False)
    assert ConfigContinuo(**args_validos).stake_usd == Decimal('1')


def test_launcher_sem_literal_de_stake():
    from pathlib import Path

    source = Path(L.__file__).read_text()
    assert 'Decimal("1")' not in source
    assert "Decimal('1')" not in source
    assert 'cfg_do_env' in source
