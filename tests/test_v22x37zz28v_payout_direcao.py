"""v22x37zz28v (decisão registrada, P0+P1'): payout por direcao. Com
ODT_PAYOUT_DIRECAO=1 o candidato usa o MENOR entre CALL e PUT; falta um
lado ou lado velho = payout None; log completo sem corte de 240. Sem a
flag, comportamento legado."""
import os
import sys
from decimal import Decimal
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import scripts.aceite_1_live_demo as m  # noqa
from engine.data.payout_rodizio import Rodizio  # noqa

AGORA = 1000000.0


def _feed(call=None, put=None, ts_c=None, ts_p=None):
    f = SimpleNamespace()
    if call is not None:
        f._odt_gross_payout = call
    if put is not None:
        f._odt_gross_payout_put = put
    if ts_c is not None:
        f._odt_payout_ts = ts_c
    if ts_p is not None:
        f._odt_payout_ts_put = ts_p
    f.snapshot = lambda u, mo: object()
    return f


def _cands(monkeypatch, feeds, flag):
    monkeypatch.setattr(m, '_snapshot_available', lambda v: True)
    if flag:
        monkeypatch.setenv('ODT_PAYOUT_DIRECAO', '1')
    else:
        monkeypatch.delenv('ODT_PAYOUT_DIRECAO', raising=False)
    monkeypatch.delenv('ODT_SONDA_PAYOUT_ROD', raising=False)
    return m._candidatos_universo(list(feeds), feeds,
                                  utc=lambda: AGORA, monotonic=lambda: 0.0)


def test_minimo_call_put(monkeypatch):
    feeds = {'frxAUDCAD': _feed(1.86, 1.70, AGORA - 100, AGORA - 90)}
    c = _cands(monkeypatch, feeds, True)[0]
    assert c['payout_call'] == Decimal('1.86')
    assert c['payout_put'] == Decimal('1.70')
    assert c['payout'] == Decimal('1.70')
    assert c['idade_call_s'] == 100.0 and c['idade_put_s'] == 90.0


def test_sem_put_ou_put_velho_payout_none(monkeypatch):
    feeds = {'A': _feed(1.86, None, AGORA - 10),
             'B': _feed(1.86, 1.80, AGORA - 10, AGORA - 700)}
    cs = {c['symbol']: c for c in _cands(monkeypatch, feeds, True)}
    assert cs['A']['payout'] is None
    assert cs['B']['payout'] is None and cs['B'].get('payout_velho')


def test_flag_off_e_legado(monkeypatch):
    feeds = {'frxAUDCAD': _feed(1.86, 1.70, AGORA - 100, AGORA - 90)}
    c = _cands(monkeypatch, feeds, False)[0]
    assert c['payout'] == Decimal('1.86')
    assert 'payout_put' not in c and 'payout_call' not in c


def test_troca_usa_o_minimo_regressao_audcad(monkeypatch):
    # 17:15: AUDCHF CALL 1,89 mas PUT 1,60 => nao serve como troca
    # (piso 1,75); AUDJPY min 1,78 serve.
    feeds = {'frxAUDCAD': _feed(1.86, 1.70, AGORA - 5, AGORA - 5),
             'frxAUDCHF': _feed(1.89, 1.60, AGORA - 5, AGORA - 5),
             'frxAUDJPY': _feed(1.81, 1.78, AGORA - 5, AGORA - 5)}
    cs = _cands(monkeypatch, feeds, True)
    assert m._escolhe_par_troca(cs, 'frxAUDCAD', 1.75) == 'frxAUDJPY'
    cs0 = _cands(monkeypatch, feeds, False)
    assert m._escolhe_par_troca(cs0, 'frxAUDCAD', 1.75) == 'frxAUDCHF'


def test_log_sem_corte_de_240(monkeypatch):
    syms = ['frx%03d' % i for i in range(40)]
    feeds = {s: _feed(1.80, 1.78, AGORA - 5, AGORA - 5) for s in syms}
    monkeypatch.setattr(m, '_snapshot_available', lambda v: True)
    monkeypatch.setenv('ODT_PAYOUT_DIRECAO', '1')
    args = SimpleNamespace(perfil_demo_96=False)
    _, _, txt = m._payout_override_diag(
        args, syms, feeds, utc=lambda: AGORA, monotonic=lambda: 0.0)
    assert len(txt) > 240 and 'frx039' in txt and '(c1.8/p1.78)' in txt
    monkeypatch.delenv('ODT_PAYOUT_DIRECAO')
    _, _, txt0 = m._payout_override_diag(
        args, syms, feeds, utc=lambda: AGORA, monotonic=lambda: 0.0)
    assert len(txt0) <= 240


def test_ranking_payout_dir_top():
    cands = [dict(symbol='A', payout=Decimal('1.7'),
                  payout_call=Decimal('1.8'), payout_put=Decimal('1.7'),
                  idade_call_s=3.0, idade_put_s=4.0)]
    out = m._ranking_payout_dir(cands, [dict(symbol='A'),
                                        dict(symbol='Z')])
    top = out['payout_dir_top']
    assert top[0] == dict(symbol='A', call=1.8, put=1.7, minimo=1.7,
                          idade_call_s=3.0, idade_put_s=4.0)
    assert top[1]['minimo'] is None
    assert 'payout_dir_top' in open(m.__file__, encoding='utf-8').read()


def test_rodizio_conta_envio_no_teto():
    r = Rodizio(['A', 'B'], teto_por_min=4)
    t = 0.0
    r.proximo_par(t)
    r.conta_envio(t)
    r._proxima = 0.0
    r.proximo_par(t + 1)
    r.conta_envio(t + 1)
    r._proxima = 0.0
    assert r.devido(t + 2) is False      # 4 envios no minuto = teto
    assert r.devido(t + 61.5) is True


def test_launcher_liga_a_flag_por_padrao():
    import scripts.launcher_demo_continuo as L
    assert "ODT_PAYOUT_DIRECAO'] = '1'" in open(
        L.__file__, encoding='utf-8').read()


# --- laco do rodizio: sonda PUT junto da CALL --------------------------
sys.path.insert(0, os.path.dirname(__file__))
from test_v22x37zz28_rodizio_laco import _Feed, _Sess, _roda  # noqa


class _SessDir(_Sess):
    async def proposal(self, *, symbol, direction):
        self.calls.append((symbol, direction))
        pay = '1.86' if direction == 'CALL' else '1.70'
        return {'payout': pay, 'ask_price': '1.00'}


def test_laco_com_flag_sonda_call_e_put(monkeypatch):
    monkeypatch.setenv('ODT_PAYOUT_DIRECAO', '1')
    feeds = {'A': _Feed(), 'B': _Feed()}
    s = _SessDir()
    _roda(s, feeds, 900 * 100 + 200, [30])
    dirs = {c[1] for c in s.calls}
    assert dirs == {'CALL', 'PUT'}
    assert feeds['A']._odt_gross_payout == 1.86
    assert feeds['A']._odt_gross_payout_put == 1.70
    assert feeds['A']._odt_payout_ts_put > 0


def test_laco_sem_flag_so_call(monkeypatch):
    monkeypatch.delenv('ODT_PAYOUT_DIRECAO', raising=False)
    feeds = {'A': _Feed()}
    s = _SessDir()
    _roda(s, feeds, 900 * 100 + 200, [30])
    assert s.calls and all(c[1] == 'CALL' for c in s.calls)
    assert not hasattr(feeds['A'], '_odt_gross_payout_put')
