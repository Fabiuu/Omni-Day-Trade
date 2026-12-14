"""v22x37zf (decisão registrada): run() COMPLETO do runner com votos aprovados e
Deriv MOCKADA (sem rede, sem dinheiro), cobrindo os DOIS caminhos de clique
(PC = rota HTTP local; site = comando assinado do relay) no mesmo harness.

Com clique: o run compra UMA vez, na conta REAL pinada, no socket /real,
com price = stake digitado. Sem clique: zero frame buy REAL (e, com a
mock oferecendo so a conta REAL, zero frame algum)."""
import json
import sqlite3
import urllib.request
from decimal import Decimal  # noqa: F401

import pytest

import scripts.aceite_1_live_demo as ac
from engine.application import forex_demo_relay as relay
from engine.application.forex_demo_stop_server import DemoStopServer
from engine.data.deriv_demo_readonly import DemoReadOnlySession
from engine.ops import real_config as rc

import test_aceite1_fixes_driver as fx

dry = fx.dry
PIN_REAL = 'CR7000001'
E = 1000800


class _Mock:
    """Deriv mock: contas oferecidas, sockets e frames capturados."""

    def __init__(self, contas, stake=None):
        self.contas = contas
        self.stake = stake  # valor que o broker mock cobra (None = 1)
        self.sockets = []
        self.urls = []

    def http_factory(self):
        mock = self

        class Http(dry.FakeHttp):
            def stream(self, method, url, headers):
                if method == 'GET':
                    body = json.dumps({'data': [
                        dict(account_id=a, account_type=t, currency='USD',
                             status='active') for a, t in mock.contas]})
                else:
                    aid = url.rstrip('/').split('/')[-2]
                    tipo = dict(mock.contas).get(aid, 'demo')
                    body = json.dumps({'data': {'url':
                        'wss://api.derivws.com/trading/v1/options/ws/'
                        + tipo + '?otp=fixture-otp'}})
                data = body.encode()

                class Res:
                    status_code = 200

                    async def __aenter__(self):
                        return self

                    async def __aexit__(self, *a):
                        pass

                    async def aiter_bytes(self):
                        yield data
                return Res()
        return Http

    def ajusta_stake(self, ws):
        """O broker do harness antigo responde sempre US$1; aqui a resposta
        acompanha o stake pedido (como a Deriv real), sem editar o harness."""
        if self.stake is None:
            return
        from websockets.server import ServerProtocol
        from websockets.protocol import OPEN
        stake = self.stake
        orig = ws.data_received

        def troca(o):
            if isinstance(o, dict):
                for k, v in list(o.items()):
                    if k in ('ask_price', 'buy_price'):
                        o[k] = stake
                    elif k in ('payout', 'sell_price'):
                        o[k] = round(stake * 1.9, 2)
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

    def frames(self):
        from websockets.server import ServerProtocol
        from websockets.protocol import OPEN
        out = []
        for ws in self.sockets:
            sp = ServerProtocol(state=OPEN)
            for chunk in ws.transport.sent:
                sp.receive_data(chunk)
            for ev in sp.events_received():
                if isinstance(ev.data, (str, bytes)):
                    out.append(json.loads(ev.data))
        return out

    def buys(self):
        return [f for f in self.frames() if 'buy' in f]


def _instala(monkeypatch, mock):
    def fabrica(ws_holder):
        def socket_factory(url):
            mock.urls.append(url)

            class Ctx:
                async def __aenter__(self):
                    ws = dry._wire_socket()
                    mock.ajusta_stake(ws)
                    ws_holder['ws'] = ws
                    mock.sockets.append(ws)
                    return ws

                async def __aexit__(self, *a):
                    pass
            return Ctx()

        async def token():
            return 'pat_' + 'a' * 64

        def sessao(**kw):
            return DemoReadOnlySession(
                http_factory=mock.http_factory(), socket_factory=socket_factory,
                **{k: v for k, v in kw.items() if k != 'token_provider'},
                token_provider=token)
        monkeypatch.setattr(ac, 'DemoReadOnlySession', sessao)
        # o MESMO factory do main() em producao (clique obrigatorio)
        return ac._real_session_factory_clique
    monkeypatch.setattr(dry, '_session_factory_with', fabrica)


def _clique_pc(work, stake, limite):
    rc.nova_sessao(work)
    import os
    _antes = os.environ.get('OMNI_REAL_CONFIG_ROOT')
    os.environ['OMNI_REAL_CONFIG_ROOT'] = str(work)
    srv = DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                         stop_file=work / 'STOP_DONO',
                         stop_timeout_s=5).start()
    try:
        req = urllib.request.Request(
            'http://127.0.0.1:%d/forex/real/activate' % srv.port,
            method='POST', headers={'Content-Type': 'application/json'},
            data=json.dumps({'stake_usd': stake, 'limite_diario_usd': limite,
                             'account_pin': PIN_REAL}).encode())
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200
    finally:
        srv.stop()
        if _antes is None:
            os.environ.pop('OMNI_REAL_CONFIG_ROOT', None)
        else:
            os.environ['OMNI_REAL_CONFIG_ROOT'] = _antes


def _clique_site(work, stake, limite):
    rc.nova_sessao(work)
    payload = {'stake_usd': stake, 'limite_usd': limite,
               'confirmacao_1': 'LIGAR REAL', 'confirmacao_2': 'LIGAR REAL',
               'intencao_ts': 1700000000}
    ts, nonce = 1795703904, 'nonce-e2e-1'
    row = {'ts': ts, 'nonce': nonce, 'kind': 'real_ativar',
           'payload': payload,
           'sig': relay.assinar_comando('seg', ts, nonce, 'real_ativar',
                                        payload)}
    assert relay.verificar_comando('seg', row, agora=lambda: ts + 2)
    r = relay.executar_comando(work, 'real_ativar', payload,
                               pin_loader=lambda: PIN_REAL)
    assert r == 'real_ativado'


async def _run(tmp_path, monkeypatch, capsys, mock):
    _instala(monkeypatch, mock)
    feeds = {s: fx._BatchFeed([E - 120], last_rx=E - 33)
             for s in fx.runner.PAIRS}
    return await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=(E - 33, E - 3, E + 2, E + 32))


# (digitado no PC, digitado no site, odt-config do painel, valor numerico)
STAKES = [('1', '1.00', '1', 1.0), ('3.5', '3.50', '3.5', 3.5),
          ('0.35', '0.35', '0.35', 0.35)]


def _prepara(work, via, pc, site, painel, limite='20'):
    work.mkdir(exist_ok=True)
    (_clique_pc if via == 'pc' else _clique_site)(
        work, pc if via == 'pc' else site, limite)
    # stake do painel (odt-config) = stake do REAL: o guard exige igualdade
    ac._stake_config_gravar(work, ativo=painel)


@pytest.mark.asyncio
@pytest.mark.parametrize('via', ['pc', 'site'])
@pytest.mark.parametrize('pc,site,painel,num', STAKES)
async def test_com_clique_run_completo_compra_uma_real_certa(
        tmp_path, monkeypatch, capsys, via, pc, site, painel, num):
    work = tmp_path / 'work'
    _prepara(work, via, pc, site, painel)
    mock = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=num)
    code, buy_at, out = await _run(tmp_path, monkeypatch, capsys, mock)
    assert code == 0 and out['orders_sent'] == 1, out
    assert out['status'] == 'settled', out
    assert len(buy_at) == 1
    buys = mock.buys()
    assert len(buys) == 1 and buys[0]['price'] == num
    # so o socket REAL foi aberto (nunca o demo)
    assert mock.urls and all('/ws/real' in u for u in mock.urls)
    assert rc.clique_na_sessao(work) is True
    ev = list((work / 'evidence').glob('evidence-*.json'))
    assert ev and json.loads(ev[0].read_text())['conta'] == 'REAL'
    # P&L gravado em USD reais (mock paga 1.9x)
    con = sqlite3.connect(str(tmp_path / 'a-real.sqlite'))
    row = con.execute("SELECT state,settle_profit FROM order_intents").fetchall()
    con.close()
    assert [r[0] for r in row] == ['settled']
    # (o mock paga round(stake*1.9, 2))
    assert Decimal(row[0][1]) == (Decimal(str(round(num * 1.9, 2)))
                                  - Decimal(str(num)))


@pytest.mark.asyncio
async def test_sem_clique_nunca_compra_real(tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    work.mkdir()
    rc.nova_sessao(work)
    # config REAL valido gravado a mao, SEM clique na sessao
    rc.ativar(1.0, 20, PIN_REAL, root=work, now=1000)
    ac._stake_config_gravar(work, ativo='1')
    mock = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=1.0)
    code, buy_at, out = await _run(tmp_path, monkeypatch, capsys, mock)
    # a sessao e demovida para DEMO: nenhum socket/buy REAL, REAL desligado
    assert all('/ws/real' not in u for u in mock.urls)
    assert all('/ws/demo' in u for u in mock.urls)
    assert rc.carregar(work)['real_ativo'] is False
    assert rc.clique_na_sessao(work) is False
    ev = list((work / 'evidence').glob('evidence-*.json'))
    assert all(json.loads(e.read_text())['conta'] == 'DEMO' for e in ev)


@pytest.mark.asyncio
async def test_sem_clique_so_conta_real_oferecida_zero_frames(
        tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    work.mkdir()
    rc.nova_sessao(work)
    rc.ativar(1.0, 20, PIN_REAL, root=work, now=1000)
    ac._stake_config_gravar(work, ativo='1')
    # a Deriv mock so oferece a conta REAL: sem clique a sessao exige demo
    mock = _Mock([(PIN_REAL, 'real')], stake=1.0)
    code, buy_at, out = await _run(tmp_path, monkeypatch, capsys, mock)
    assert out['status'] == 'session_failed' and out['orders_sent'] == 0
    assert buy_at == [] and mock.frames() == [] and mock.buys() == []


@pytest.mark.asyncio
async def test_clique_de_sessao_anterior_nao_vale_no_novo_boot(
        tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    _prepara(work, 'pc', '1', '1.00', '1')
    rc.nova_sessao(work)  # launcher reiniciou: sessao nova, REAL desligado
    mock = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=1.0)
    code, buy_at, out = await _run(tmp_path, monkeypatch, capsys, mock)
    assert all('/ws/real' not in u for u in mock.urls)
    assert rc.clique_na_sessao(work) is False


@pytest.mark.asyncio
async def test_limite_diario_atingido_bloqueia_buy_real(
        tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    _prepara(work, 'site', '1', '1.00', '1', limite='1')
    # perda de hoje = limite: o guard recusa antes do buy
    mock = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=1.0)
    monkeypatch.setattr(ac, '_perda_real_hoje', lambda conn, ref: 1.0)
    code, buy_at, out = await _run(tmp_path, monkeypatch, capsys, mock)
    assert out['orders_sent'] == 0 and mock.buys() == [] and buy_at == []
    clog = (work / 'cycle-log.jsonl').read_text()
    assert 'real_guard_blocked' in clog


@pytest.mark.asyncio
async def test_restart_com_real_aberto_drena_com_stake_certo_apos_novo_clique(
        tmp_path, monkeypatch, capsys):
    """Boot 1 (REAL, stake 3.5) morre apos o buy. O launcher reinicia (sessao
    nova, REAL desligado); com o NOVO clique o drain liquida o contrato com o
    stake gravado (3.5) e o fluxo segue."""
    work = tmp_path / 'work'
    _prepara(work, 'pc', '3.5', '3.50', '3.5')
    mock1 = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=3.5)
    _instala(monkeypatch, mock1)
    code1, buy1, _ = await fx._boot_opcao_b(tmp_path, monkeypatch, capsys,
                                            'empty', E, kill_after_buy=True)
    assert code1 == 'killed' and len(buy1) == 1
    assert [b['price'] for b in mock1.buys()] == [3.5]
    con = sqlite3.connect(str(tmp_path / 'a-real.sqlite'))
    assert con.execute('SELECT stake FROM contract_stake').fetchall() == [('3.5',)]
    con.close()
    # reinicio do launcher + novo clique do humano
    _prepara(work, 'pc', '3.5', '3.50', '3.5')
    mock2 = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=3.5)
    _instala(monkeypatch, mock2)
    code2, buy2, out2 = await fx._boot_opcao_b(
        tmp_path, monkeypatch, capsys, 'settled', E + 900, fallback_base=E,
        extra_rx=tuple(range(E + 962, E + 1833, 30)),
        bar_schedule=tuple((b + 62, b) for b in range(E + 960, E + 1741, 60)),
        contract_base=805)
    assert code2 == 0 and out2['status'] == 'settled', out2
    assert out2['startup_drain'][0] == dict(contract_id=804, result='settled'), out2
    con = sqlite3.connect(str(tmp_path / 'a-real.sqlite'))
    perdas = con.execute("SELECT contract_id FROM order_intents WHERE state='settled'").fetchall()
    con.close()
    assert len(perdas) >= 1


@pytest.mark.asyncio
async def test_restart_com_real_aberto_sem_clique_drena_e_volta_demo(
        tmp_path, monkeypatch, capsys):
    """v22x37zh (decisão registrada, B): sem novo clique, o drain LE e liquida o
    contrato REAL aberto (stake gravado), mas NENHUMA compra nova sai."""
    work = tmp_path / 'work'
    _prepara(work, 'pc', '3.5', '3.50', '3.5')
    # o stake da DEMO vem da engrenagem (forex_cfg), nao do odt-config
    monkeypatch.setenv('ODT_FOREX_STAKE_USD', '3.5')
    mock1 = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=3.5)
    _instala(monkeypatch, mock1)
    code1, buy1, _ = await fx._boot_opcao_b(tmp_path, monkeypatch, capsys,
                                            'empty', E, kill_after_buy=True)
    assert code1 == 'killed' and len(buy1) == 1
    rc.nova_sessao(work)  # reinicio SEM clique
    mock2 = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=3.5)
    _instala(monkeypatch, mock2)
    code2, buy2, out2 = await fx._boot_opcao_b(
        tmp_path, monkeypatch, capsys, 'settled', E + 900, fallback_base=E,
        extra_rx=tuple(range(E + 962, E + 1833, 30)),
        bar_schedule=tuple((b + 62, b) for b in range(E + 960, E + 1741, 60)),
        contract_base=805)
    assert out2['startup_drain'][0] == dict(contract_id=804, result='settled'), out2
    # decisão registrada: depois do drain a sessao volta sozinha para DEMO, sem
    # restart: a leitura foi na conta REAL e a compra seguinte, na DEMO.
    assert out2['status'] == 'settled' and out2['orders_sent'] == 1, out2
    assert len(buy2) == 1  # a DEMO da borda seguinte rodou, sem restart
    assert mock2.urls and '/ws/real' in mock2.urls[0], mock2.urls
    assert '/ws/demo' in mock2.urls[-1], mock2.urls
    assert not (work / 'real-leitura.json').exists()
    assert rc.clique_na_sessao(work) is False
    assert rc.carregar(work)['real_ativo'] is False
    con = sqlite3.connect(str(tmp_path / 'a-real.sqlite'))
    st = con.execute("SELECT state FROM order_intents WHERE contract_id=804").fetchall()
    con.close()
    assert st == [('settled',)]
    # A (decisão registrada): o REAL liquidado vai para ops/REAL com proveniencia
    # propria; nada do REAL cai em ops/DEMO, e nao ha reparo de projecao.
    assert out2['startup_drain'] == [dict(contract_id=804, result='settled')], out2
    from engine.storage.forex_operation_store import listar_json_ops
    reais = [json.loads(p.read_text()) for p in listar_json_ops(work / 'ops' / 'REAL')]
    assert [(r['conta'], r['provenance'], r['operation_id']) for r in reais] == [
        ('REAL', 'real_verified', 'op:804')]
    assert all(r['operation_id'] != 'op:804'
               for r in (json.loads(p.read_text()) for p in listar_json_ops(work / 'ops' / 'DEMO')))
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))  # DEMO: so a compra da borda
    assert con.execute("SELECT COUNT(*) FROM order_intents WHERE contract_id=804").fetchone()[0] == 0
    con.close()


@pytest.mark.asyncio
async def test_sem_contrato_real_aberto_sem_clique_segue_demo(
        tmp_path, monkeypatch, capsys):
    """Sem REAL aberto e sem clique a sessao e DEMO (nada de leitura REAL)."""
    work = tmp_path / 'work'
    work.mkdir()
    rc.nova_sessao(work)
    rc.ativar(1.0, 20, PIN_REAL, root=work, now=1000)
    ac._stake_config_gravar(work, ativo='1')
    mock = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=1.0)
    code, buy_at, out = await _run(tmp_path, monkeypatch, capsys, mock)
    assert all('/ws/demo' in u for u in mock.urls)
    assert not (work / 'real-leitura.json').exists()


@pytest.mark.asyncio
async def test_real_em_db_com_binding_demo_usa_sqlite_proprio(
        tmp_path, monkeypatch, capsys):
    """decisão registrada (opcao 1): um sqlite por conta. O banco DEMO ja tem o
    binding DEMO; o clique REAL abre <db>-real.sqlite e compra normal, sem
    tocar o gate de binding unico e sem escrever no banco DEMO."""
    work = tmp_path / 'work'
    work.mkdir()
    mock1 = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')])
    _instala(monkeypatch, mock1)
    code1, buy1, _ = await fx._boot_opcao_b(tmp_path, monkeypatch, capsys,
                                            'empty', E, kill_after_buy=True)
    assert code1 == 'killed' and len(buy1) == 1  # DEMO, binding DEMO em a.sqlite
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    n_demo = con.execute("SELECT COUNT(*) FROM order_intents").fetchone()[0]
    con.close()
    _prepara(work, 'pc', '1', '1.00', '1')       # agora o clique REAL
    mock2 = _Mock([(PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=1.0)
    _instala(monkeypatch, mock2)
    code2, buy2, out2 = await fx._boot_opcao_b(
        tmp_path, monkeypatch, capsys, 'settled', E + 900, fallback_base=E,
        extra_rx=tuple(range(E + 962, E + 1833, 30)),
        bar_schedule=tuple((b + 62, b) for b in range(E + 960, E + 1741, 60)),
        contract_base=805)
    assert out2['status'] == 'settled' and len(buy2) == 1, out2
    assert [b['price'] for b in mock2.buys()] == [1.0]
    assert all('/ws/real' in u for u in mock2.urls)
    con = sqlite3.connect(str(tmp_path / 'a-real.sqlite'))
    assert con.execute("SELECT COUNT(*) FROM order_intents").fetchone()[0] == 1
    con.close()
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    assert con.execute("SELECT COUNT(*) FROM order_intents").fetchone()[0] == n_demo
    con.close()


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
