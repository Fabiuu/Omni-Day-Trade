"""A stake DEMO nao sobe nem some ao reiniciar apos uma perda."""
import sqlite3
from contextlib import closing

import pytest

import test_aceite1_fixes_driver as fx
from tests import test_v22x37zo_anti_martingale_demo_run as fonte


@pytest.mark.parametrize('valor', [1.25, 3.5])
@pytest.mark.asyncio
async def test_stake_nao_sobe_apos_perda_no_restart(
        tmp_path, monkeypatch, capsys, valor):
    # Dois boots no mesmo journal para testar persistencia; cada valor tem
    # DB e work proprios. Carrega somente a flag relevante do perfil de fabrica.
    from decimal import Decimal
    from scripts.launcher_demo_continuo import _PERFIL_ENV_FIXA

    work = tmp_path / 'work'
    work.mkdir()
    fonte.zf.ac._stake_config_gravar(work, ativo=str(valor))
    monkeypatch.setenv('ODT_FOREX_STAKE_USD', str(valor))
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    nome_flag = fonte.zf.ac.streak_stake.FLAG_STREAK_STAKE
    monkeypatch.delenv(nome_flag, raising=False)
    if nome_flag in _PERFIL_ENV_FIXA:
        monkeypatch.setenv(nome_flag, _PERFIL_ENV_FIXA[nome_flag])

    primeiro = fonte.zf._Mock([('DOT_TEST', 'demo')], stake=valor)
    fonte.zf._instala(monkeypatch, primeiro)
    rc, compras, _ = await fx._boot_opcao_b(
        tmp_path, monkeypatch, capsys, 'empty', fonte.E, kill_after_buy=True)
    assert rc == 'killed' and len(compras) == 1
    precos_antigos = [Decimal(str(b['price'])) for b in primeiro.buys()]
    assert precos_antigos == [Decimal(str(valor))]

    segundo = fonte._MockPerda([('DOT_TEST', 'demo')], stake=valor)
    fonte.zf._instala(monkeypatch, segundo)
    borda = fonte.E + 1800
    rc, compras, _ = await fx._boot_opcao_b(
        tmp_path, monkeypatch, capsys, 'settled', borda,
        kill_after_buy=True, fallback_base=fonte.E, contract_base=805)
    assert rc == 'killed' and len(compras) == 1
    with closing(sqlite3.connect((tmp_path / 'a.sqlite').as_uri() + '?mode=ro',
                                 uri=True)) as db:
        perda = db.execute(
            "SELECT state, settle_profit FROM order_intents WHERE contract_id=804"
        ).fetchone()
        nova = db.execute(
            "SELECT state, ask_price FROM order_intents WHERE contract_id=805"
        ).fetchone()
    assert perda[0] == 'settled' and Decimal(perda[1]) == -precos_antigos[0]
    precos_novos = [Decimal(str(b['price'])) for b in segundo.buys()]
    assert len(precos_novos) == 1
    assert 0 < precos_novos[0] <= precos_antigos[0]
    assert precos_novos == precos_antigos  # Uma perda nao ativa a meia stake.
    assert nova[0] == 'bought_unrecorded' and Decimal(str(nova[1])) == precos_novos[0]
