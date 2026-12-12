"""Item 8: ordem REAL (relogio e asyncio reais, sem fake) das fases A0/A1/B
da borda multi. Prova que, entre contratos, cada fase e estritamente em serie
na ordem de prioridade e que A0 < A1 < B, com o ultimo contrato inline na
task chamadora (executar_em_fases de producao)."""
import asyncio
import time

import pytest

from engine.application.borda_fases import (BordaFases, executar_em_fases,
                                            reservar_em_fases)


def _novo(n, folga=0.5, a0=0.30, a1=0.06):
    return dict(utc=time.time, sleep=asyncio.sleep,
                entry_s=time.time() + folga), a0, a1


async def _rodar(n, atrasos, falha=None, saida_cedo=()):
    """atrasos[i] = (a0_s, b_s). Registra (evento, idx, t) em ordem real."""
    ev = []
    pend = {}
    cfg, a0, a1 = _novo(n)
    reservas = [dict(symbol='S%d' % i) for i in range(n)]

    async def aplicar(r, fase):
        i = fase['idx']
        f = fase['fases']
        f.a0_antes_s = a0
        f.a1_antes_s = a1

        async def quote():
            ev.append(('a0_ini', i, time.monotonic()))
            await asyncio.sleep(atrasos[i][0])
            if falha == ('a0', i):
                raise RuntimeError('quote_falhou')
            ev.append(('a0_fim', i, time.monotonic()))
            return dict(handle=i, recebido_mono=time.monotonic())

        def reserva(cot):
            ev.append(('a1', i, time.monotonic()))
            f.registra(i, did=100 + i)
            return dict(ok=True)

        if i in saida_cedo:
            f.fim(i)
            return
        st = await reservar_em_fases(f, i, quote=quote, gate=lambda: None,
                                     exposicao=lambda: (True, None),
                                     reserva=reserva)
        assert st[0] == 'ok'
        await f.b_inicio(i)
        ev.append(('b_ini', i, time.monotonic()))
        f.marca_despachada(i)
        await asyncio.sleep(atrasos[i][1])
        ev.append(('b_fim', i, time.monotonic()))
        f.b_fim(i)

    def fechar(f):
        pend['lista'] = f.pendentes()

    out = await executar_em_fases(reservas, gate=lambda: None, aplicar=aplicar,
                                  fechar_pendentes=fechar, **cfg)
    return ev, pend, out


def _t(ev, nome, i):
    return next(t for (n, j, t) in ev if n == nome and j == i)


@pytest.mark.asyncio
async def test_fases_estritamente_em_serie_e_ordenadas():
    n = 3
    ev, pend, out = await _rodar(n, [(0.03, 0.02), (0.01, 0.05), (0.04, 0.01)])
    assert len(out['executadas']) == 3 and not out['bloqueadas']
    for i in range(n - 1):
        # A0 de i termina antes do A0 de i+1 comecar; idem B
        assert _t(ev, 'a0_fim', i) <= _t(ev, 'a0_ini', i + 1)
        assert _t(ev, 'a1', i) <= _t(ev, 'a1', i + 1)
        assert _t(ev, 'b_fim', i) <= _t(ev, 'b_ini', i + 1)
    # A0 < A1 < B entre TODOS os contratos
    assert max(_t(ev, 'a0_fim', i) for i in range(n)) <= min(
        _t(ev, 'a1', i) for i in range(n))
    assert max(_t(ev, 'a1', i) for i in range(n)) <= min(
        _t(ev, 'b_ini', i) for i in range(n))
    assert pend['lista'] == []


@pytest.mark.asyncio
async def test_ultimo_contrato_inline_nao_muda_a_ordem():
    # atrasos invertidos: o ultimo (inline) e o mais rapido e o primeiro o mais lento
    ev, pend, out = await _rodar(3, [(0.05, 0.04), (0.02, 0.02), (0.005, 0.005)])
    ordem_b = [i for (n, i, t) in sorted(ev, key=lambda e: e[2]) if n == 'b_ini']
    ordem_a0 = [i for (n, i, t) in sorted(ev, key=lambda e: e[2]) if n == 'a0_ini']
    assert ordem_b == [0, 1, 2]
    assert ordem_a0 == [0, 1, 2]


@pytest.mark.asyncio
async def test_falha_do_primeiro_nao_prende_os_seguintes():
    with pytest.raises(RuntimeError):
        await asyncio.wait_for(
            _rodar(3, [(0.01, 0.01)] * 3, falha=('a0', 0)), timeout=5)


@pytest.mark.asyncio
async def test_saida_cedo_libera_turnos_e_finally_roda():
    ev, pend, out = await asyncio.wait_for(
        _rodar(3, [(0.01, 0.01)] * 3, saida_cedo=(1,)), timeout=5)
    assert [i for (n, i, t) in ev if n == 'b_ini'] == [0, 2]
    assert 'lista' in pend


@pytest.mark.asyncio
async def test_pendente_reservada_sem_dispatch_e_listada_no_finally():
    fechadas = []
    cfg, a0, a1 = _novo(2)

    async def aplicar(r, fase):
        i = fase['idx']
        f = fase['fases']
        f.a0_antes_s = a0
        f.a1_antes_s = a1

        async def quote():
            return dict(handle=i, recebido_mono=time.monotonic())

        def reserva(cot):
            f.registra(i, did=200 + i)
            return dict(ok=True)

        await reservar_em_fases(f, i, quote=quote, gate=lambda: None,
                                exposicao=lambda: (True, None), reserva=reserva)
        await f.b_inicio(i)
        if i == 0:
            f.marca_despachada(i)
        # i == 1 sai sem despachar (ex.: janela perdida)

    await executar_em_fases([dict(), dict()], gate=lambda: None, aplicar=aplicar,
                            fechar_pendentes=lambda f: fechadas.extend(f.pendentes()),
                            **cfg)
    assert fechadas == [1]


def test_proposal_velho_corta_em_4s():
    f = BordaFases(1, utc=time.time, sleep=asyncio.sleep, entry_s=0)
    assert not f.proposal_velho(10.0, 13.9)
    assert f.proposal_velho(10.0, 14.1)


@pytest.mark.asyncio
async def test_a1_so_comeca_depois_de_todas_as_a0_mesmo_com_a0_lenta():
    # A0 total (0.05+0.05+0.20) passa do instante de A1: sem a barreira o A1
    # do contrato 0 sairia antes do fim da A0 do ultimo.
    ev, pend, out = await _rodar(3, [(0.05, 0.01), (0.05, 0.01), (0.20, 0.01)])
    assert min(_t(ev, 'a1', i) for i in range(3)) >= _t(ev, 'a0_fim', 2)


@pytest.mark.asyncio
async def test_recusa_exposicao_em_a1_nao_vira_buy_nem_prende_par_seguinte():
    eventos = []
    fechadas = []
    auditoria = []
    recusar = True
    borda = 1000.0
    pares = ['AUDJPY', 'EURUSD', 'GBPCAD']

    async def aplica(par, ctx):
        fases, idx = ctx['fases'], ctx['idx']

        async def cotar():
            eventos.append(('cota', par))
            return {'handle': par}

        def exposicao():
            eventos.append(('exposicao', par))
            return ((False, 'exposicao_simulada')
                    if par == 'EURUSD' and recusar else (True, None))

        def reserva(_):
            eventos.append(('reserva', par))
            assert not fases.info(idx)  # Nenhum estado de A1 anterior nesta borda.
            fases.registra(idx, did=int(borda) + idx)
            return {'ok': True}

        status, motivo, *_ = await reservar_em_fases(
            fases, idx, quote=cotar, gate=lambda: None, exposicao=exposicao, reserva=reserva)
        if status == 'exposicao':
            assert par == 'EURUSD' and motivo == 'exposicao_simulada'
            assert not fases.info(idx)
            # Mesmo contrato do chamador: o retorno de A1 alimenta o
            # bloqueio da borda e o registro de auditoria do chamador fake.
            fases.registra(idx, bloqueio=motivo)
            auditoria.append((borda, par, motivo))
            return
        assert status == 'ok'
        await fases.b_inicio(idx)
        eventos.append(('despacho', par))
        fases.marca_despachada(idx)
        fases.b_fim(idx)

    async def roda():
        return await executar_em_fases(
            pares, gate=lambda: None, aplicar=aplica, utc=lambda: borda,
            sleep=asyncio.sleep, entry_s=borda,
            fechar_pendentes=lambda f: fechadas.extend(f.pendentes()))

    primeira = await roda()
    assert primeira['bloqueadas'] == [
        {'reserva': 'EURUSD', 'motivo': 'exposicao_simulada'}]
    assert [p for fase, p in eventos if fase == 'cota'] == pares
    assert [p for fase, p in eventos if fase == 'exposicao'] == pares
    assert [p for fase, p in eventos if fase == 'reserva'] == ['AUDJPY', 'GBPCAD']
    assert [p for fase, p in eventos if fase == 'despacho'] == ['AUDJPY', 'GBPCAD']
    assert fechadas == []

    eventos.clear()
    recusar = False
    borda += 900
    segunda = await roda()
    assert segunda['bloqueadas'] == []
    assert segunda['executadas'] == pares
    assert [p for fase, p in eventos if fase == 'reserva'] == pares
    assert [p for fase, p in eventos if fase == 'despacho'] == pares
    assert auditoria == [(1000.0, 'EURUSD', 'exposicao_simulada')]
    assert fechadas == []
