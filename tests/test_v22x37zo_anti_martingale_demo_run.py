"""v22x37zo (item 3, prova comportamental DEMO): run completo, o contrato
anterior liquida em PERDA (drain no restart) e a compra DEMO seguinte sai
com o MESMO stake do config (nunca maior)."""
import json
import sqlite3

import pytest

import test_aceite1_fixes_driver as fx
import test_v22x37zf_real_run_completo as zf

E = zf.E


class _MockPerda(zf._Mock):
    """Broker mock que liquida em PERDA: sell_price 0 (resto igual ao
    ajusta_stake do harness, que acompanha o stake pedido)."""

    def ajusta_stake(self, ws):
        from websockets.server import ServerProtocol
        from websockets.protocol import OPEN
        stake = self.stake
        orig = ws.data_received

        def troca(o):
            if isinstance(o, dict):
                for k, v in list(o.items()):
                    if k in ('ask_price', 'buy_price'):
                        o[k] = stake
                    elif k == 'payout':
                        o[k] = round(stake * 1.9, 2)
                    elif k == 'sell_price':
                        o[k] = 0
                    else:
                        troca(v)
            elif isinstance(o, list):
                for v in o:
                    troca(v)

        def data_received(chunk):
            b = bytes(chunk)
            if len(b) >= 2 and b[0] == 0x81 and not b[1] & 0x80:
                n, off = b[1], 2
                if n == 126:
                    n, off = int.from_bytes(b[2:4], 'big'), 4
                if len(b) == off + n:
                    try:
                        o = json.loads(b[off:].decode())
                    except ValueError:
                        return orig(chunk)
                    troca(o)
                    sp = ServerProtocol(state=OPEN)
                    sp.send_text(json.dumps(o).encode())
                    for c in sp.data_to_send():
                        orig(c)
                    return None
            return orig(chunk)
        ws.data_received = data_received


@pytest.mark.asyncio
async def test_demo_apos_perda_o_proximo_buy_mantem_o_stake(
        tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    work.mkdir()
    zf.ac._stake_config_gravar(work, ativo='3.5')
    # o stake da DEMO vem da engrenagem (forex_cfg), nao do odt-config
    monkeypatch.setenv('ODT_FOREX_STAKE_USD', '3.5')
    mock1 = zf._Mock([('DOT_TEST', 'demo')], stake=3.5)
    zf._instala(monkeypatch, mock1)
    code1, buy1, _ = await fx._boot_opcao_b(tmp_path, monkeypatch, capsys,
                                            'empty', E, kill_after_buy=True)
    assert code1 == 'killed' and len(buy1) == 1
    mock2 = _MockPerda([('DOT_TEST', 'demo')], stake=3.5)
    zf._instala(monkeypatch, mock2)
    feeds = {s: fx._BatchFeed([E + 900 - 120], last_rx=E + 900 - 33)
             for s in fx.runner.PAIRS}
    B = E + 900
    code2, buy2, out2 = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=(B - 33, B - 3, B + 2, B + 32)
        + tuple(range(B + 62, B + 933, 30)),
        profit_mode='settled', clock_start=B - 30, fallback_base=E,
        bar_schedule=tuple((b + 62, b) for b in range(B + 60, B + 841, 60)),
        contract_base=805)
    capsys.readouterr()
    assert out2['startup_drain'] == [dict(contract_id=804, result='settled')]
    assert out2['orders_sent'] == 1, out2
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    st = con.execute("SELECT state,settle_profit FROM order_intents"
                     " WHERE contract_id=804").fetchall()
    con.close()
    # o contrato anterior fechou em PERDA (-stake) ...
    assert st == [('settled', '-3.5')], st
    # ... e a compra seguinte saiu com o mesmo stake do config, nunca maior
    precos = [b['price'] for b in mock2.buys()]
    assert precos == [3.5], precos


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
