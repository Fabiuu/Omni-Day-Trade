"""v22x37zz28: laco do rodizio de payout (fakes, sem rede)."""
import asyncio
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import scripts.aceite_1_live_demo as m


class _Feed:
    pass


class _Sess:
    def __init__(self, falha=False):
        self.calls = []
        self.falha = falha

    async def proposal(self, *, symbol, direction):
        self.calls.append((symbol, direction))
        if self.falha:
            raise RuntimeError('x')
        return {'payout': '1.82', 'ask_price': '1.00'}


def _roda(sess, feeds, epoch0, passos, comprando=lambda: False):
    t = {'now': epoch0}
    stop = {'stop': False}
    logs = []

    async def sleep(s):
        t['now'] += s
        passos[0] -= 1
        if passos[0] <= 0:
            stop['stop'] = True
        await asyncio.sleep(0)

    asyncio.run(m._rodizio_payout_loop(
        sess, feeds, list(feeds), stop, utc=lambda: t['now'],
        monotonic=lambda: t['now'], sleep=sleep, comprando=comprando,
        work_root='/nonexistent', log_cycle=lambda **k: logs.append(k),
        espera_inicial_s=0.0))
    return logs


def test_sonda_so_proposal_call_e_carimba(tmp_path):
    feeds = {'A': _Feed(), 'B': _Feed()}
    s = _Sess()
    _roda(s, feeds, 900 * 100 + 200, [30])
    assert s.calls and all(c[1] == 'CALL' for c in s.calls)
    assert feeds['A']._odt_gross_payout == 1.82
    assert feeds['A']._odt_payout_ts > 0


def test_pausa_de_borda_e_compra_nao_sondam():
    feeds = {'A': _Feed()}
    s = _Sess()
    _roda(s, feeds, 900 * 100 + 790, [40])
    assert s.calls == []
    _roda(s, feeds, 900 * 100 + 200, [40], comprando=lambda: True)
    assert s.calls == []


def test_dois_erros_pausam_e_logam():
    feeds = {'A': _Feed()}
    s = _Sess(falha=True)
    logs = _roda(s, feeds, 900 * 100 + 20, [400])
    assert len(s.calls) == 2
    assert [l['gate_reason'] for l in logs].count('sonda_rodizio_erro') == 2


def test_idade_max_filtra_payout_velho(monkeypatch):
    monkeypatch.setenv('ODT_SONDA_PAYOUT_ROD', '1')
    f = _Feed(); f._odt_gross_payout = 1.8; f._odt_payout_ts = 0.0
    c = m._candidatos_universo(['A'], {'A': f}, utc=lambda: 700.0,
                               monotonic=lambda: 0.0)
    assert c[0]['payout'] is None
    f._odt_payout_ts = 400.0
    c = m._candidatos_universo(['A'], {'A': f}, utc=lambda: 700.0,
                               monotonic=lambda: 0.0)
    assert c[0]['payout'] is not None or c[0]['feed_ok'] is False


def test_erro_da_sonda_grava_causa_mascarada():
    from engine.data.deriv_demo_readonly import DemoReadOnlyError

    class _S2:
        async def proposal(self, *, symbol, direction):
            raise DemoReadOnlyError(codigo='RateLimit', classe='ErroApi',
                                    ws_close=1006, req_id=7)
    logs = _roda(_S2(), {'A': _Feed()}, 900 * 100 + 20, [10])
    e = [l for l in logs if l['gate_reason'] == 'sonda_rodizio_erro'][0]
    assert e['probe_codigo'] == 'RateLimit' and e['probe_ws_close'] == 1006
    assert e['probe_req_id'] == 7 and e['sonda_t_borda_s'] >= 20
    assert 'sonda_lat_s' in e
