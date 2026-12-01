"""v22x37zz28g: pausa curta com backoff da sonda de payout (fakes)."""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from engine.data.payout_rodizio import Rodizio
from tests.test_v22x37zz28_rodizio_laco import _roda, _Feed, _Sess
import scripts.aceite_1_live_demo as m


def test_pausa_curta_backoff_e_teto():
    r = Rodizio(['A'], pausa_curta=True)
    r.erro(0.0, 800)
    assert not r.pausado(1.0)
    r.erro(100.0, 800)
    assert r.pausa_s == 120.0 and r.pausado(219.0) and not r.pausado(221.0)
    r.erro(300.0, 800)
    assert r.pausa_s == 240.0
    r.erro(600.0, 800)
    assert r.pausa_s == 480.0
    r.erro(1200.0, 800)
    assert r.pausa_s == 600.0
    r.ok(2000.0)
    r.erro(2100.0, 800)
    r.erro(2200.0, 800)
    assert r.pausa_s == 120.0


def test_legado_pausa_ate_a_borda():
    r = Rodizio(['A'])
    r.erro(0.0, 800)
    r.erro(100.0, 800)
    assert r.pausa_s == 800.0 and r.pausado(850.0)


def test_laco_loga_pausa_inicio_fim_e_retoma(monkeypatch):
    monkeypatch.setenv('ODT_SONDA_PAUSA_CURTA', '1')
    feeds = {'A': _Feed()}
    s = _Sess(falha=True)
    logs = _roda(s, feeds, 900 * 100 + 20, [150])
    g = [l.get('gate_reason') for l in logs]
    assert 'sonda_rodizio_pausa_inicio' in g
    ini = [l for l in logs if l.get('gate_reason') == 'sonda_rodizio_pausa_inicio'][0]
    assert ini['pausa_s'] == 120.0 and ini['erro_seq'] == 2
    s2 = _Sess(falha=False)
    logs = _roda(s2, feeds, 900 * 100 + 20, [200])
    assert not any(l.get('gate_reason') == 'sonda_rodizio_pausa_inicio'
                   for l in logs)


def test_retoma_apos_pausa_curta(monkeypatch):
    monkeypatch.setenv('ODT_SONDA_PAUSA_CURTA', '1')
    feeds = {'A': _Feed()}

    class S(_Sess):
        async def proposal(self, *, symbol, direction):
            self.calls.append(1)
            if len(self.calls) <= 2:
                raise RuntimeError('x')
            return {'payout': '1.82', 'ask_price': '1.00'}
    s = S()
    logs = _roda(s, feeds, 900 * 100 + 20, [500])
    g = [l.get('gate_reason') for l in logs]
    assert 'sonda_rodizio_pausa_inicio' in g
    assert 'sonda_rodizio_pausa_fim' in g
    assert 'sonda_rodizio_retoma_ok' in g
    assert g.index('sonda_rodizio_pausa_fim') < g.index('sonda_rodizio_retoma_ok')
