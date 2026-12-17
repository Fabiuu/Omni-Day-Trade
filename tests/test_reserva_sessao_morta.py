"""Reserva com sessao de compra morta: reconnect com gate + retry unico.

Campo: bordas aprovadas caiam em reservation_refused
(DemoReadOnlyError na cotacao) e a sessao abortada nunca reconectava
antes da reserva seguinte. Fail-closed intacto: gate divergente ou
segunda falha propagam, sem intent.
"""
import asyncio
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as m
from engine.data.deriv_demo_readonly import DemoReadOnlyError

SRC = Path(m.__file__).read_text(encoding='utf-8')


def test_sessao_morta_reconecta_e_gera_intent():
    tentativas = []
    logs = []

    async def tentar():
        tentativas.append(1)
        if len(tentativas) == 1:
            raise DemoReadOnlyError(classe='Stop',
                                    requisito='SOCKET_INVALID')
        return ({'status': 'local_intent_reserved_no_dispatch'}, None, None)

    async def reconectar():
        return 'ok'

    out = asyncio.run(m._reserva_com_reconnect(
        tentar, reconectar=reconectar, socket_aberto=lambda: True,
        log=logs.append))
    assert out[0]['status'] == 'local_intent_reserved_no_dispatch'
    assert len(tentativas) == 2
    assert logs == ['reserva_retry_reconnect_ok']


def test_socket_fechado_reconecta_antes_da_reserva():
    ordem = []

    async def tentar():
        ordem.append('tentar')
        return ('ok', None, None)

    async def reconectar():
        ordem.append('reconectar')
        return 'ok'

    out = asyncio.run(m._reserva_com_reconnect(
        tentar, reconectar=reconectar, socket_aberto=lambda: False,
        log=lambda motivo: ordem.append(motivo)))
    assert out == ('ok', None, None)
    assert ordem == ['reconectar', 'pre_reserva_reconnect_ok', 'tentar']


def test_gate_divergente_fail_closed_sem_retry():
    tentativas = []

    async def tentar():
        tentativas.append(1)
        raise DemoReadOnlyError(classe='TimeoutError')

    async def reconectar():
        return 'diverged'

    with pytest.raises(DemoReadOnlyError):
        asyncio.run(m._reserva_com_reconnect(
            tentar, reconectar=reconectar, socket_aberto=lambda: True))
    assert len(tentativas) == 1


def test_segunda_falha_propaga_sem_terceira_tentativa():
    tentativas = []

    async def tentar():
        tentativas.append(1)
        raise DemoReadOnlyError(classe='TimeoutError')

    async def reconectar():
        return 'ok'

    with pytest.raises(DemoReadOnlyError):
        asyncio.run(m._reserva_com_reconnect(
            tentar, reconectar=reconectar, socket_aberto=lambda: True))
    assert len(tentativas) == 2


def test_diag_completo_sanitizado_no_cycle_log():
    exc = DemoReadOnlyError(
        codigo='InvalidToken', classe='Stop', requisito='SOCKET_INVALID',
        ws_close=1006, campo='duration',
        ws_estado={'estado': 'CLOSED', 'ws_close_codigo': 1006})
    d = m._diag_exc(exc)
    assert d['gate_erro_classe'] == 'Stop'
    assert d['gate_erro_requisito'] == 'SOCKET_INVALID'
    assert d['gate_erro_ws_close'] == 1006
    assert d['gate_erro_campo'] == 'duration'
    assert d['gate_erro_ws_estado']['estado'] == 'CLOSED'
    # Allowlist do log_cycle nao descarta mais o diag.
    for campo in ('gate_erro_classe', 'gate_erro_requisito',
                  'gate_erro_ws_close', 'gate_erro_campo',
                  'gate_erro_janela_de', 'gate_erro_janela_ate',
                  'gate_erro_mensagem', 'gate_erro_ws_estado'):
        assert f"'{campo}'" in SRC
    # Wiring no tail da compra.
    assert '_reserva_com_reconnect(' in SRC
    assert 'pre_reserva_reconnect_ok' in SRC


def test_reconnect_antes_da_espera_do_tail():
    # Campo: reconnect na reserva (E-3,7) comia a janela da evidencia
    # (final_timing_invalid); o pre-check vive antes da espera do tail.
    i_pre = SRC.index("gate_reason='pre_reserva_reconnect_ok'")
    i_espera = SRC.index('_guarda_espera = _RelogioParado()')
    assert i_pre < i_espera
