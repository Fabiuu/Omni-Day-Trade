"""Prova da entrada sem voto do perfil DEMO e suas guardas."""
import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

import scripts.aceite_1_live_demo as runner

_TIMER = Path(__file__).with_name('test_v22x37b_timer_e8.py')
_spec = importlib.util.spec_from_file_location('aceite1_timer_zz17', _TIMER)
tmr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tmr)


def test_votos_disponiveis_conta_so_call_put_available():
    f = runner._votos_disponiveis_demo96
    assert f(None) == 0 and f({}) == 0
    assert f({'a': {'status': 'missing', 'action': 'CALL'}}) == 0
    assert f({'a': {'status': 'available', 'action': 'ABSTAIN'}}) == 0
    assert f({'a': {'status': 'available', 'action': 'PUT'},
              'b': {'status': 'available', 'action': 'CALL'}}) == 2


@pytest.mark.asyncio
async def test_no_quorum_zero_votos_nao_compra_fluxo_real(
        tmp_path, monkeypatch, capsys):
    _, out, linhas = await tmr._run_cenario_saida(
        tmp_path, monkeypatch, capsys, 'orcamento')
    sem_voto = [l for l in linhas if l.get('gate_reason') == 'no_quorum_sem_voto']
    assert sem_voto and sem_voto[0]['votes'], linhas
    for voto in sem_voto[0]['votes'].values():
        assert voto['status'] != 'available' or voto['action'] not in ('CALL', 'PUT')
    decisao = [l for l in linhas if l.get('approved') and l.get('signal')
               and l.get('desempate') == 'sem_voto']
    assert len(decisao) == 1 and out.get('orders_sent') == 1, linhas
    assert decisao[0]['quorum_forcado'] == 'sim'
    # Corte 40s sem fatia pro budget: fase nao abre, quorum e
    # quorum direcional zerados (voto faltando nunca e completo).
    assert decisao[0]['quorum'] == 0
    assert decisao[0]['quorum_dir'] == 0
    assert decisao[0]['direction'] == 'CALL'
    assert decisao[0]['symbol'] == 'frxEURUSD'
    with closing(sqlite3.connect((tmp_path / 'a.sqlite').as_uri() + '?mode=ro',
                                 uri=True)) as conn:
        rows = conn.execute(
            'SELECT reasons, stake, conta FROM decisions WHERE signal_id=?',
            (decisao[0]['signal']['id'],)).fetchall()
    assert len(rows) == 1
    reasons, stake, conta = rows[0]
    assert {'quorum=nao', 'desempate=sem_voto'} <= set(json.loads(reasons))
    assert stake == 1 and conta == 'DEMO'


@pytest.mark.asyncio
async def test_controle_positivo_com_voto_o_mesmo_cenario_compra(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, '_votos_disponiveis_demo96',
                        lambda records: 1)
    code, out, linhas = await tmr._run_cenario_saida(
        tmp_path, monkeypatch, capsys, 'orcamento')
    razoes = [l.get('gate_reason') for l in linhas]
    assert 'no_quorum_sem_voto' not in razoes, razoes
    assert out.get('orders_sent') == 1, out
    assert 'dispatch_validated' in razoes, razoes


def _lado(auth, *, symbol='frxAUDJPY', ranking=('frxAUDJPY', 'frxEURUSD'),
          ordem=('frxAUDJPY', 'frxEURUSD'), close=0.9, toggle=False, perfil=True,
          ocupados=()):
    fechado = SimpleNamespace(open=1, close=close)
    return runner._lado_demo96_sem_voto(
        SimpleNamespace(perfil_demo_96=perfil), auth,
        {'demo96_sem_entradas_forcadas': toggle},
        {'synthesis': {'status': 'unavailable', 'action': None}},
        symbol=symbol, ordem_borda=ordem, ranking_borda=ranking,
        snapshot={'candle_batch': SimpleNamespace(closed=[fechado])},
        pares_ocupados=ocupados)


def test_candle_sem_voto_nunca_escolhe_lado_para_real():
    assert _lado({'environment': 'real', 'verified': True, 'account_type': 'real'}) is None
    assert _lado({'environment': 'demo', 'verified': False, 'account_type': 'demo'}) is None
    assert _lado({'environment': 'demo', 'verified': True, 'account_type': 'real'}) is None


def test_candle_sem_voto_respeita_ranking_e_eurusd_sem_ranking():
    demo = {'environment': 'demo', 'verified': True, 'account_type': 'demo'}
    assert _lado(demo) == 'PUT'
    assert _lado(demo, symbol='frxEURUSD') is None
    assert _lado(demo, ranking=()) is None
    assert _lado(demo, ranking=(), symbol='frxEURUSD', close=1.1) == 'CALL'
    assert _lado(demo, ordem=(), ranking=(), symbol='frxEURUSD') is None
    assert _lado(demo, toggle=True) is None
    assert _lado(demo, perfil=False) is None


def test_sem_voto_escolhe_proximo_par_ranqueado_livre():
    demo = {'environment': 'demo', 'verified': True, 'account_type': 'demo'}
    assert _lado(demo, ocupados={'frxAUDJPY'}) is None
    assert _lado(demo, symbol='frxEURUSD', ocupados={'frxAUDJPY'}) == 'PUT'
    assert _lado(demo, symbol='frxEURUSD', ocupados={'frxAUDJPY', 'frxEURUSD'}) is None
    assert _lado(demo, symbol='frxEURUSD', ranking=(), ocupados={'frxEURUSD'}) is None


@pytest.mark.asyncio
async def test_sem_voto_sem_ranking_e_eurusd_inelegivel_registra_sem_ordem(
        tmp_path, monkeypatch, capsys):
    _, out, linhas = await tmr._run_cenario_saida(
        tmp_path, monkeypatch, capsys, 'no_quorum', par_validado='frxGBPUSD')
    razoes = {l.get('gate_reason') for l in linhas}
    assert 'no_quorum_sem_voto' in razoes, linhas
    assert 'sem_voto_eurusd_inelegivel' in razoes, linhas
    assert not {'dispatch_validated', 'pipeline_excecao'} & razoes, linhas
    assert out.get('orders_sent', 0) == 0, out


@pytest.mark.asyncio
async def test_runner_rejeita_tipo_real_da_api_antes_de_usar_rota_demo(
        tmp_path, monkeypatch, capsys):
    from engine.data import deriv_demo_common as common

    http = tmr.dry.FakeHttp()
    stream = http.stream

    def conta_real(method, url, headers):
        res = stream(method, url, headers)
        if method == 'GET' and url == common.HOST + common.ACCOUNTS:
            dados = res.aiter_bytes

            async def aiter_real():
                async for chunk in dados():
                    payload = json.loads(chunk)
                    payload['data'][0]['account_type'] = 'real'
                    yield json.dumps(payload).encode()

            res.aiter_bytes = aiter_real
        return res

    http.stream = conta_real
    monkeypatch.setattr(tmr.dry, 'FakeHttp', lambda: http)
    # A fixture oferece OTP válido para rota DEMO e socket falso OPEN se
    # o runner chegar lá. A API de conta REAL deve rejeitar antes disso.
    ws_holder = {}
    kw = tmr._kwargs(tmp_path, monkeypatch, ws_holder, {'t': tmr.E - 30},
                     travar=False)
    code = await runner.run(**kw)
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code != 0 and out['status'] == 'session_failed', out
    assert out['orders_sent'] == 0
    assert http.calls == [('GET', common.HOST + common.ACCOUNTS)]
    assert not ws_holder, 'conta real nao pode abrir nem o socket simulado'


@pytest.mark.asyncio
async def test_reavalia_vaga_no_tick_mas_nao_reserva_depois_de_e():
    agora = 90.0
    leituras = []

    async def sleep(passo):
        nonlocal agora
        agora += passo

    def consultar():
        leituras.append(agora)
        return ((2, set(), 'exposicao_maxima_2') if agora < libera
                else (1, {'frxGBPUSD'}, None))

    libera = 90.5
    assert await runner._reavalia_vaga_demo96(
        consultar, utc=lambda: agora, sleep=sleep, limite=92,
        parou=lambda: False) == (1, {'frxGBPUSD'}, None)
    assert leituras == [90, 90.25, 90.5]
    agora = 91.5
    leituras.clear()
    libera = 100.5
    assert await runner._reavalia_vaga_demo96(
        consultar, utc=lambda: agora, sleep=sleep, limite=92,
        parou=lambda: False) == (2, set(), 'exposicao_maxima_2')
    assert leituras == [91.5, 91.75] and agora == 92
