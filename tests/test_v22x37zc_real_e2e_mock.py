"""v22x37zc (decisão registrada): caminho REAL ponta a ponta com Deriv MOCKADA, sem
dinheiro e sem rede. Clique gera a ordem REAL certa (conta REAL pinada, stake
digitado, 1 frame buy); sem clique nenhuma ordem REAL e possivel."""
import json
import types
import urllib.request

import pytest

from engine.application.forex_demo_dispatch_kernel import (
    create_demo_dispatch_kernel)
from engine.application.forex_demo_stop_server import DemoStopServer
from engine.data.deriv_demo_write_boundary import StopWriteBoundary
from engine.ops import real_config as rc
from engine.ops.real_executor import RealExecutor
from engine.ops.real_guard import RealGuardBlocked
import scripts.aceite_1_live_demo as ac

from test_forex_decision_evidence import fixture, NOW
from test_forex_demo_dispatch_ledger import reserved
from test_forex_session_net_risk import risk
from test_deriv_demo_write_boundary import socket, frames

PIN_REAL = 'CR7000001'


def _args(root):
    return types.SimpleNamespace(service='svc', username='user', pin='VRTC999',
                                 work_root=str(root), synthetic_r100=False)


def _post(base, rota, corpo):
    req = urllib.request.Request(base + rota, method='POST',
                                 data=json.dumps(corpo).encode(),
                                 headers={'Content-Type': 'application/json'})
    return urllib.request.urlopen(req, timeout=5)


def _servidor(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_REAL_CONFIG_ROOT', str(tmp_path))
    return DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                          stop_file=tmp_path / 'STOP_DONO',
                          stop_timeout_s=5).start()


async def _kernel(tmp_path, preco):
    con, ctx, binding, ref = await reserved(tmp_path)
    args = fixture()
    args.pop('conn').close()
    args['entry_ms'] = NOW
    ws = socket()
    k = create_demo_dispatch_kernel(
        enabled=True, conn=con, binding=binding, context=ctx, risk=risk(),
        boundary=StopWriteBoundary(), ws=ws,
        evidence_provider=lambda *_a: args,
        session_guard=lambda account, sock: True, utc_ms=lambda: NOW,
        request_id=7, price=preco)
    return con, binding, ws, k


@pytest.mark.asyncio
async def test_clique_gera_a_ordem_real_certa(tmp_path, monkeypatch):
    rc.nova_sessao(tmp_path)
    srv = _servidor(tmp_path, monkeypatch)
    try:
        base = 'http://127.0.0.1:%d' % srv.port
        with _post(base, '/forex/real/activate', {
                'stake_usd': '3.5', 'limite_diario_usd': '20',
                'account_pin': PIN_REAL}) as r:
            assert r.status == 200
    finally:
        srv.stop()
    # o runner (com a sessao do launcher) nasce na conta REAL pinada
    a = _args(tmp_path)
    ac._real_session_factory_clique(a)
    assert a.expected_env == 'real' and a.pin == PIN_REAL
    ex = RealExecutor(root=tmp_path)
    assert ex.clique_na_sessao() is True
    params = ex.guard_compra(perda_hoje=0.0, stake_operacao=3.5,
                             conta_real_existe=True)
    assert params == {'stake': 3.5, 'account_pin': PIN_REAL}
    # ordem: UM frame buy com o preco = stake digitado, nada alem disso
    con, binding, ws, k = await _kernel(tmp_path, float(params['stake']))
    sent = await k.dispatch_once()
    assert sent['status'] == 'written_unknown_awaiting_receipt'
    fs = frames(ws)
    assert len(fs) == 1
    assert json.loads(fs[0].data) == dict(buy=binding.proposal_id,
                                          price=3.5, req_id=7)
    assert RealExecutor.marca_operacao() == 'REAL'
    con.close()


@pytest.mark.asyncio
async def test_sem_clique_nenhuma_ordem_real(tmp_path):
    rc.nova_sessao(tmp_path)
    # config valido gravado a mao (sem passar pelo clique)
    rc.ativar(3.5, 20, PIN_REAL, root=tmp_path, now=1000)
    a = _args(tmp_path)
    ac._real_session_factory_clique(a)
    assert a.expected_env == 'demo' and a.pin == 'VRTC999'
    assert rc.carregar(tmp_path)['real_ativo'] is False
    assert RealExecutor(root=tmp_path).clique_na_sessao() is False
    # e o guard bloqueia, entao nenhum kernel REAL e criado e nada e enviado
    with pytest.raises(RealGuardBlocked):
        RealExecutor(root=tmp_path).guard_compra(
            perda_hoje=0.0, stake_operacao=3.5, conta_real_existe=True)


@pytest.mark.asyncio
async def test_reinicio_do_launcher_exige_novo_clique(tmp_path, monkeypatch):
    rc.nova_sessao(tmp_path)
    srv = _servidor(tmp_path, monkeypatch)
    try:
        with _post('http://127.0.0.1:%d' % srv.port, '/forex/real/activate', {
                'stake_usd': '2', 'limite_diario_usd': '9',
                'account_pin': PIN_REAL}):
            pass
    finally:
        srv.stop()
    assert RealExecutor(root=tmp_path).clique_na_sessao() is True
    rc.nova_sessao(tmp_path)   # launcher reiniciou (update, boot, crash)
    a = _args(tmp_path)
    ac._real_session_factory_clique(a)
    assert a.expected_env == 'demo'


def test_limite_diario_e_stake_divergente_bloqueiam_sem_frame(tmp_path):
    rc.nova_sessao(tmp_path)
    rc.ativar(3.5, 20, PIN_REAL, root=tmp_path, now=1000)
    assert rc.registrar_clique(tmp_path)
    ex = RealExecutor(root=tmp_path)
    with pytest.raises(RealGuardBlocked):
        ex.guard_compra(perda_hoje=20.0, stake_operacao=3.5,
                        conta_real_existe=True)
    with pytest.raises(RealGuardBlocked):
        ex.guard_compra(perda_hoje=0.0, stake_operacao=4.0,
                        conta_real_existe=True)
    with pytest.raises(RealGuardBlocked):
        ex.guard_compra(perda_hoje=0.0, stake_operacao=3.5,
                        conta_real_existe=False)


def test_parar_tudo_desliga_o_real(tmp_path, monkeypatch):
    rc.nova_sessao(tmp_path)
    srv = _servidor(tmp_path, monkeypatch)
    try:
        base = 'http://127.0.0.1:%d' % srv.port
        with _post(base, '/forex/real/activate', {
                'stake_usd': '2', 'limite_diario_usd': '9',
                'account_pin': PIN_REAL}):
            pass
        assert RealExecutor(root=tmp_path).clique_na_sessao() is True
        with _post(base, '/forex/demo/stop', {}):
            pass
    finally:
        srv.stop()
    assert RealExecutor(root=tmp_path).clique_na_sessao() is False
    assert rc.carregar(tmp_path)['real_ativo'] is False


def test_ponto_de_compra_checa_clique_antes_do_guard():
    import inspect
    src = inspect.getsource(ac)
    i = src.index("clique_na_sessao():")
    j = src.index("_real_params = RealExecutor(root=work_root).guard_compra(")
    assert i < j
