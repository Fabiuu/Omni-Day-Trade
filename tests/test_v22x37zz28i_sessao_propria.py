"""v22x37zz28i: sessao dedicada da sonda, reabre sozinha (fakes)."""
import asyncio
import os
import sys
import types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import scripts.aceite_1_live_demo as m
from tests.test_v22x37zz28_rodizio_laco import _Feed, _Sess


class _Dedic:
    instancias = []

    def __init__(self, falha_conn=False, fecha_apos=None, erro_prop=False):
        self.falha_conn = falha_conn
        self.fecha_apos = fecha_apos
        self.erro_prop = erro_prop
        self.calls = []
        self.fechada = False
        self.aberta = False
        _Dedic.instancias.append(self)

    async def connect_and_verify(self):
        if self.falha_conn:
            raise RuntimeError('x')
        self.aberta = True

    def socket_aberto(self):
        if self.fecha_apos is not None and len(self.calls) >= self.fecha_apos:
            self.aberta = False
        return self.aberta

    async def proposal(self, *, symbol, direction):
        self.calls.append(symbol)
        if self.erro_prop:
            raise RuntimeError('x')
        return {'payout': '1.82', 'ask_price': '1.00'}

    async def close(self):
        self.fechada = True


def _roda(main, feeds, fab, passos, epoch0=900 * 100 + 20,
          comprando=lambda: False):
    t = {'now': epoch0}
    stop = {'stop': False}
    logs = []
    n = [passos]

    async def sleep(s):
        t['now'] += s
        n[0] -= 1
        if n[0] <= 0:
            stop['stop'] = True
        await asyncio.sleep(0)

    asyncio.run(m._rodizio_payout_loop(
        main, feeds, list(feeds), stop, utc=lambda: t['now'],
        monotonic=lambda: t['now'], sleep=sleep, comprando=comprando,
        work_root='/nonexistent', log_cycle=lambda **k: logs.append(k),
        espera_inicial_s=0.0, sonda_factory=fab))
    return logs


def test_usa_sessao_propria_e_nao_toca_a_principal():
    _Dedic.instancias.clear()
    main = _Sess()
    logs = _roda(main, {'A': _Feed()}, lambda: _Dedic(), 60)
    assert main.calls == []
    assert _Dedic.instancias[0].calls
    g = [l.get('gate_reason') for l in logs]
    assert 'sonda_sessao_abriu' in g
    assert _Dedic.instancias[0].fechada is True


def test_socket_fechado_reabre_e_loga_motivo():
    _Dedic.instancias.clear()
    main = _Sess()
    fab = lambda: _Dedic(fecha_apos=2)
    logs = _roda(main, {'A': _Feed()}, fab, 400)
    assert len(_Dedic.instancias) >= 2
    f = [l for l in logs if l.get('gate_reason') == 'sonda_sessao_fechou']
    assert f and f[0]['motivo_fecho'] == 'socket_fechado'
    assert f[0]['sessao_idade_s'] is not None
    assert 'pipeline_comprando' in f[0]
    assert main.calls == []


def test_falha_ao_abrir_tem_backoff_crescente():
    _Dedic.instancias.clear()
    main = _Sess()
    logs = _roda(main, {'A': _Feed()}, lambda: _Dedic(falha_conn=True), 300)
    e = [l for l in logs if l.get('gate_reason') == 'sonda_sessao_abre_erro']
    assert 1 <= len(e) <= 5
    assert [x['backoff_s'] for x in e][:2] == [30.0, 60.0]
    assert main.calls == []


def test_erro_de_proposal_fecha_sessao_propria_e_conta_erro():
    _Dedic.instancias.clear()
    main = _Sess()
    logs = _roda(main, {'A': _Feed()}, lambda: _Dedic(erro_prop=True), 200)
    g = [l.get('gate_reason') for l in logs]
    assert 'sonda_rodizio_erro' in g
    f = [l for l in logs if l.get('gate_reason') == 'sonda_sessao_fechou']
    assert f and f[0]['motivo_fecho'] == 'erro_proposal'
    assert main.calls == []


def test_nao_reabre_dentro_da_janela_de_borda():
    _Dedic.instancias.clear()
    main = _Sess()
    _roda(main, {'A': _Feed()}, lambda: _Dedic(), 40, epoch0=900 * 100 + 790)
    assert _Dedic.instancias == []


def test_sem_fabrica_usa_principal():
    main = _Sess()
    _roda(main, {'A': _Feed()}, None, 40)
    assert main.calls


def test_fabrica_so_demo():
    args = types.SimpleNamespace(expected_env='real', universo_forex_25=True)
    assert m._sonda_session_factory_demo(args) is None
    args = types.SimpleNamespace(expected_env='demo', universo_forex_25=False)
    assert m._sonda_session_factory_demo(args) is None
    args = types.SimpleNamespace(expected_env='demo', universo_forex_25=True,
                                 service='s', username='u', pin='p1',
                                 work_root='/nonexistent')
    assert callable(m._sonda_session_factory_demo(args))
