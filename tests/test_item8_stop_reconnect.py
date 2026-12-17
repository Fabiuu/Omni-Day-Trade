"""Synthetic STOP and late-settlement regression coverage, not a historical replay."""
import pytest

from engine.data.deriv_demo_readonly import DemoReadOnlySession
from scripts import aceite_1_live_demo as runner
from tests import test_v22x36zj_cadencia_paralela as base


@pytest.mark.asyncio
@pytest.mark.parametrize("mesma_borda", [False, True], ids=["bordas-distintas", "horario-divergente"])
async def test_stop_com_reconexao_e_liquidacao_pendente(
        tmp_path, monkeypatch, capsys, mesma_borda):
    e, segunda = base.E, base.E2
    stop_em = segunda + 120
    eventos = []
    original_poc = DemoReadOnlySession._proposal_open_contract_message
    original_reconnect = runner._session_reconnect
    original_stop = runner._parada_solicitada
    etapa = 'primeiro'
    falhas = []
    original_parse = runner.parse_demo_profit_table
    original_apply = runner.apply_demo_profit_table

    def observa_parse(*args, **kwargs):
        try:
            return original_parse(*args, **kwargs)
        except ValueError as erro:
            falhas.append((etapa, 'parse', str(erro)))
            raise

    def observa_apply(*args, **kwargs):
        try:
            return original_apply(*args, **kwargs)
        except ValueError as erro:
            falhas.append((etapa, 'apply', str(erro)))
            raise

    monkeypatch.setattr(runner, 'parse_demo_profit_table', observa_parse)
    monkeypatch.setattr(runner, 'apply_demo_profit_table', observa_apply)

    async def poc(self, contrato):
        if etapa == 'primeiro' and contrato == 805 and 'queda' not in eventos:
            eventos.append('queda')
            raise ConnectionError('queda sintetica durante consulta de B')
        return await original_poc(self, contrato)

    async def reconecta(*args, **kwargs):
        resultado = await original_reconnect(*args, **kwargs)
        if etapa == 'primeiro':
            eventos.append('reconexao')
        return resultado

    def stop(root):
        resultado = original_stop(root)
        if etapa == 'primeiro' and resultado in ('STOP', 'STOP_DONO') and 'stop' not in eventos:
            eventos.append('stop')
        return resultado

    def ranking(args, symbols, feeds, *, utc, ranking_borda, **kwargs):
        par = ('frxEURUSD', 'frxUSDJPY')[utc() >= segunda - 90]
        ranking_borda.append(par)
        return [par]

    if not mesma_borda:
        monkeypatch.setattr(runner, '_ordem_borda_ciclo', ranking)
    monkeypatch.setattr(DemoReadOnlySession, '_proposal_open_contract_message', poc)
    monkeypatch.setattr(runner, '_session_reconnect', reconecta)
    monkeypatch.setattr(runner, '_parada_solicitada', stop)
    _, compras, resumo = await base.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=base._feeds(),
        rx_schedule=base._rx_ate(e, segunda), bar_schedule=((segunda - 33, e + 780),),
        stop_at_clock=stop_em, profit_mode='empty',
        poc_overrides={804: {'sell_time': segunda + 45}, 805: {'sell_time': segunda + 900}},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    assert eventos == ['queda', 'reconexao', 'stop']
    # sem teto global: com 2 abertos a borda seguinte compra o 3o par
    esperado = 4 if mesma_borda else 2
    assert len(compras) == esperado and resumo['orders_sent'] == esperado
    assert e <= compras[0] <= e + 5
    if mesma_borda:
        assert e <= compras[1] <= e + 5
        assert segunda <= compras[2] <= segunda + 5
        assert segunda <= compras[3] <= segunda + 5
    else:
        assert segunda <= compras[1] <= segunda + 5
    estados = base._intents(tmp_path / 'a.sqlite')
    assert set(estados) == ({804, 805, 806, 807} if mesma_borda else {804, 805})
    assert estados[805] == 'bought_unrecorded'

    # A evidencia sintetica de B fica disponivel apenas no boot posterior.
    etapa = 'reconciliacao'
    (tmp_path / 'work' / 'STOP').unlink()
    codigo_replay, compras_replay, _ = await base.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds={}, rx_schedule=(), profit_all=True,
        clock_start=segunda + 967, seed_buys={804: e, 805: segunda},
        extra_argv=('--perfil-demo-96', '--reconcile-only', '--max-minutes', '5'))
    assert not compras_replay
    estados_replay = base._intents(tmp_path / 'a.sqlite')
    if mesma_borda:
        # O broker simulado reapresenta B na segunda borda, contrariando o recibo.
        assert ('reconciliacao', 'parse', 'profit_timing') in falhas
        assert codigo_replay != 0 and estados_replay[805] == 'bought_unrecorded'
    else:
        assert codigo_replay == 0, falhas
        assert estados_replay == {804: 'settled', 805: 'settled'}, falhas
