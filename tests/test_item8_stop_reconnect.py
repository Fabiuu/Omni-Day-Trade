"""Synthetic STOP and late-settlement regression coverage, not a historical replay.

Issue 432: o replay historico nao registra a ordem de recibo, STOP,
reconexao e liquidacao, entao estes cenarios sao sinteticos e nao
substituem prova de campo. A variante mesma-borda reapresenta no boot
seguinte os tempos REAIS de compra de cada contrato (os dois na
primeira borda); a variante horario-divergente mantem, em caso
separado, a reapresentacao divergente e prova que a validacao de timing
continua fail-closed.
"""
import json
import random

import pytest

from engine.data.deriv_demo_readonly import DemoReadOnlySession
from engine.data.deriv_demo_reconciliation import (
    parse_demo_poc_settlement,
    parse_demo_profit_table,
)
from scripts import aceite_1_live_demo as runner
from tests import test_v22x36zj_cadencia_paralela as base


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cenario", ["bordas_distintas", "mesma_borda", "horario_divergente"],
    ids=["bordas-distintas", "mesma-borda", "horario-divergente"])
async def test_stop_com_reconexao_e_liquidacao_pendente(
        tmp_path, monkeypatch, capsys, cenario):
    mesma_borda = cenario != "bordas_distintas"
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
    # Sem trava de perna, o 3o candidato da mesma borda chega ao
    # dispatch DURANTE a reconexao: o guard de sessao verificada
    # recusa pre-envio (dispatch_verified_session_changed, nada
    # saiu) e o run para fail-closed (manual_review) sem comprar na
    # borda seguinte. So 804/805 compram (mesma-borda: os dois na
    # primeira; bordas-distintas: um por borda, via ranking).
    assert len(compras) == 2 and resumo['orders_sent'] == 2
    assert e <= compras[0] <= e + 5
    if mesma_borda:
        assert e <= compras[1] <= e + 5
    else:
        assert segunda <= compras[1] <= segunda + 5
    estados = base._intents(tmp_path / 'a.sqlite')
    assert set(estados) == {804, 805}
    assert estados[805] == 'bought_unrecorded'

    # A evidencia sintetica de B fica disponivel apenas no boot posterior.
    etapa = 'reconciliacao'
    (tmp_path / 'work' / 'STOP').unlink()
    # Tempos reais de compra por cenario: na mesma-borda, 804/805
    # compraram os dois na primeira borda. Semear 805 na
    # segunda borda (cenario divergente) contradiz o recibo persistido
    # e tem de seguir reprovando em profit_timing, sem afrouxar a
    # validacao nem aumentar timeout/TTL.
    seed_buys = {
        'bordas_distintas': {804: e, 805: segunda},
        'mesma_borda': {804: e, 805: e},
        'horario_divergente': {804: e, 805: segunda},
    }[cenario]
    codigo_replay, compras_replay, _ = await base.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds={}, rx_schedule=(), profit_all=True,
        clock_start=segunda + 967, seed_buys=seed_buys,
        extra_argv=('--perfil-demo-96', '--reconcile-only', '--max-minutes', '5'))
    assert not compras_replay
    estados_replay = base._intents(tmp_path / 'a.sqlite')
    if cenario == 'horario_divergente':
        # O broker simulado reapresenta B na segunda borda, contrariando o recibo.
        assert ('reconciliacao', 'parse', 'profit_timing') in falhas
        assert codigo_replay != 0 and estados_replay[805] == 'bought_unrecorded'
    elif cenario == 'mesma_borda':
        # Timing coerente: 804/805 liquidam sem falha de parse/apply.
        # O rc segue 3 (manual_review) pela intent ambigua do 3o
        # candidato recusado pre-envio na reconexao, que so o dono
        # resolve -- fail-closed, nao afrouxar aqui.
        assert falhas == []
        assert codigo_replay == 3
        assert estados_replay == {804: 'settled', 805: 'settled'}
    else:
        assert codigo_replay == 0, falhas
        assert estados_replay == {804: 'settled', 805: 'settled'}, falhas


# Estresse deterministico da corrida STOP x liquidacao atrasada
# (issue 432): seeds e contagem registradas aqui; offsets relativos a
# borda (reserva/compra/liquidacao/STOP), sem horario de ordem real.
# O cenario de ponta a ponta acima prova a corrida no runner; este
# estresse cobre em volume a validacao de timing que a reconciliacao
# aplica depois do STOP, nas duas fontes (profit_table e POC), sem
# afrouxar janela, timeout ou TTL.
_SEEDS_ESTRESSE = (104729, 271828, 314159, 161803)
_CASOS_POR_SEED = 600
_CONTA_SINTETICA = 'dot-' + '0' * 32


def _envelope_profit(request_id, reserved_ms, purchase, sell):
    return json.dumps({
        'req_id': request_id, 'msg_type': 'profit_table',
        'echo_req': {'profit_table': 1,
                     'date_from': reserved_ms // 1000 - 60,
                     'limit': 500, 'offset': 0, 'sort': 'DESC',
                     'req_id': request_id},
        'profit_table': {'count': 1, 'transactions': [{
            'contract_id': 804, 'transaction_id': 902, 'buy_price': 1,
            'sell_price': 1.9, 'purchase_time': purchase,
            'sell_time': sell}]}})


def _envelope_poc(request_id, purchase, sell):
    return json.dumps({
        'req_id': request_id, 'msg_type': 'proposal_open_contract',
        'echo_req': {'proposal_open_contract': 1, 'contract_id': 804,
                     'req_id': request_id},
        'proposal_open_contract': {
            'contract_id': 804, 'status': 'won', 'is_sold': 1,
            'buy_price': 1, 'sell_price': 1.9,
            'purchase_time': purchase, 'sell_time': sell,
            'transaction_ids': {'buy': 901, 'sell': 902}}})


def test_estresse_stop_liquidacao_atrasada_seeds_registradas():
    coerentes = divergentes = stop_antes = stop_depois = 0
    for seed in _SEEDS_ESTRESSE:
        rng = random.Random(seed)
        for caso in range(_CASOS_POR_SEED):
            borda = base.E + 900 * rng.randrange(0, 96)
            reserved_ms = (borda + rng.randrange(0, 5)) * 1000
            # Compra dentro da janela aceita em torno da reserva.
            purchase = reserved_ms // 1000 + rng.randrange(-10, 31)
            # Liquidacao atrasada: da duracao minima a 30 min alem dela.
            sell = purchase + rng.randrange(890, 2701)
            observed_ms = (sell + rng.randrange(0, 601)) * 1000
            # STOP em offset relativo: antes ou depois da liquidacao.
            stop_em = sell + rng.randrange(-1800, 601)
            if stop_em < sell:
                stop_antes += 1
            else:
                stop_depois += 1
            request_id = caso + 1
            for parse, raw in (
                    (parse_demo_profit_table,
                     _envelope_profit(request_id, reserved_ms,
                                      purchase, sell)),
                    (parse_demo_poc_settlement,
                     _envelope_poc(request_id, purchase, sell))):
                evidencia = parse(
                    raw, request_id=request_id, contract_id=804,
                    account_ref=_CONTA_SINTETICA,
                    reserved_ms=reserved_ms, observed_ms=observed_ms)
                assert evidencia.purchase_time == purchase
                assert evidencia.sell_time == sell
                assert evidencia.status == 'WIN'
            coerentes += 1
            # Reapresentacao divergente (compra deslocada uma borda):
            # a mesma validacao reprova, nas duas fontes.
            if caso % 10 == 0:
                for parse, raw in (
                        (parse_demo_profit_table,
                         _envelope_profit(request_id, reserved_ms,
                                          purchase + 900, sell + 900)),
                        (parse_demo_poc_settlement,
                         _envelope_poc(request_id, purchase + 900,
                                       sell + 900))):
                    with pytest.raises(ValueError, match='profit_timing'):
                        parse(raw, request_id=request_id, contract_id=804,
                              account_ref=_CONTA_SINTETICA,
                              reserved_ms=reserved_ms,
                              observed_ms=observed_ms + 900_000)
                divergentes += 1
    total = len(_SEEDS_ESTRESSE) * _CASOS_POR_SEED
    assert coerentes == total == 2400
    assert divergentes == total // 10
    assert stop_antes > 0 and stop_depois > 0
    assert stop_antes + stop_depois == total

