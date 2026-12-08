"""v22x37zm (parent 11:25): apos o swap REAL->DEMO a persistencia de
candles passa a apontar ao db DEMO (regressao da opcao 1)."""
import pytest

import test_aceite1_fixes_driver as fx
import test_v22x37zf_real_run_completo as zf

E = zf.E


@pytest.mark.asyncio
async def test_candles_reiniciam_no_db_demo_apos_swap(tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    zf._prepara(work, 'pc', '3.5', '3.50', '3.5')
    mock1 = zf._Mock([(zf.PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=3.5)
    zf._instala(monkeypatch, mock1)
    code1, buy1, _ = await fx._boot_opcao_b(tmp_path, monkeypatch, capsys,
                                            'empty', E, kill_after_buy=True)
    assert code1 == 'killed'
    zf.rc.nova_sessao(work)
    mock2 = zf._Mock([(zf.PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=3.5)
    zf._instala(monkeypatch, mock2)
    chamadas = []
    orig = zf.ac._candles_persiste_loop

    async def espia(feeds, conn, stop_flag, **kw):
        chamadas.append(str(kw.get('db_path')))
        return await orig(feeds, conn, stop_flag, **kw)

    monkeypatch.setattr(zf.ac, '_candles_persiste_loop', espia)
    code2, buy2, out2 = await fx._boot_opcao_b(
        tmp_path, monkeypatch, capsys, 'settled', E + 900, fallback_base=E,
        extra_rx=tuple(range(E + 962, E + 1833, 30)),
        bar_schedule=tuple((b + 62, b) for b in range(E + 960, E + 1741, 60)),
        contract_base=805)
    assert out2['orders_sent'] == 1, out2
    assert len(chamadas) == 2, chamadas
    assert chamadas[0].endswith('a-real.sqlite'), chamadas
    assert chamadas[1].endswith('a.sqlite'), chamadas


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
