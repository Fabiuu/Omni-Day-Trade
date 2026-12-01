# v22x36f (registroitem 1, confirmacao 11:09 "padrao US$1,00"):
# valor da entrada configuravel, default 1, shape local + min/max pela
# Deriv (proposal de leitura no stake_watch do runner; NENHUM limite
# inventado no cliente). DEMO muda direto; REAL segue so por clique
# humano (runner DEMO-locked inalterado).
import json
from decimal import Decimal

import pytest

from engine.data.deriv_demo_readonly import DemoReadOnlySession, DemoReadOnlyError
from engine.application import forex_demo_relay as relay


def _sessao(stake=None):
    return DemoReadOnlySession(token_provider=lambda: 'tok',
                               account_pin='pin-teste', stake=stake)


# --- sessao: default legado e shape ---

def test_default_legado_um_dolar():
    assert _sessao().stake == Decimal('1')


def test_stake_custom_aceito_duzas_casas():
    assert _sessao('2.50').stake == Decimal('2.50')
    assert _sessao(3).stake == Decimal('3')


@pytest.mark.parametrize('ruim', ['0', '-1', '1.005', 'abc', 'nan', 'inf', None.__class__])
def test_stake_shape_recusado(ruim):
    with pytest.raises(DemoReadOnlyError):
        _sessao(ruim)


def test_set_stake_troca_e_valida():
    s = _sessao()
    assert s.set_stake('4.25') == Decimal('4.25')
    assert s.stake == Decimal('4.25')
    with pytest.raises(DemoReadOnlyError):
        s.set_stake('0')
    assert s.stake == Decimal('4.25')  # recusado nao suja o ativo


# --- kernel: teto de preco ---

@pytest.mark.asyncio
async def test_kernel_price_default_e_custom(tmp_path):
    from test_forex_demo_dispatch_ledger import reserved
    from test_forex_decision_evidence import fixture, NOW
    from test_forex_session_net_risk import risk
    from test_deriv_demo_write_boundary import socket
    from engine.data.deriv_demo_write_boundary import StopWriteBoundary
    from engine.application.forex_demo_dispatch_kernel import (
        create_demo_dispatch_kernel)
    con, ctx, binding, ref = await reserved(tmp_path)
    args = fixture(); args.pop('conn').close(); args['entry_ms'] = NOW
    base = dict(conn=con, binding=binding, context=ctx, risk=risk(),
                boundary=StopWriteBoundary(), ws=socket(),
                evidence_provider=lambda *_a: args,
                session_guard=lambda ref, ws: True,
                utc_ms=lambda: NOW, request_id=7)
    k1 = create_demo_dispatch_kernel(enabled=True, **base)
    assert k1._price == 1
    k2 = create_demo_dispatch_kernel(enabled=True, price=2.5, **base)
    assert k2._price == 2.5
    with pytest.raises(ValueError, match='invalid_price_cap'):
        create_demo_dispatch_kernel(enabled=True, price=0, **base)
    con.close()


# --- relay: comando assinado set_stake ---

def test_verificar_comando_aceita_set_stake_assinado():
    segredo = 's' * 16
    payload = {'stake_usd': '2.50'}
    sig = relay.assinar_comando(segredo, 1000, 'n1', 'set_stake', payload)
    row = dict(ts=1000, nonce='n1', kind='set_stake', payload=payload,
               sig=sig)
    assert relay.verificar_comando(segredo, row, agora=lambda: 1000)
    assert not relay.verificar_comando('x' * 16, row, agora=lambda: 1000)
    row_ruim = dict(row, kind='set_stake_evil')
    assert not relay.verificar_comando(segredo, row_ruim, agora=lambda: 1000)


def test_executar_set_stake_grava_pendente(tmp_path):
    r = relay.executar_comando(tmp_path, 'set_stake',
                               {'stake_usd': '2.50'})
    assert r == 'set_stake_pendente'
    cfg = json.loads((tmp_path / 'odt-config.json').read_text())
    assert cfg['stake_usd_pendente'] == '2.50'
    assert 'stake_usd' not in cfg  # so vira ativo apos a Deriv validar


@pytest.mark.parametrize('payload', [
    {'stake_usd': '0'}, {'stake_usd': '-3'}, {'stake_usd': '1.005'},
    {'stake_usd': 2.5}, {'stake_usd': '1;DROP'}, {}, {'x': '1'}])
def test_executar_set_stake_recusa_formato(tmp_path, payload):
    r = relay.executar_comando(tmp_path, 'set_stake', payload)
    assert r == 'set_stake_recusado_formato'
    assert not (tmp_path / 'odt-config.json').exists()


def test_montar_status_expoe_stake(tmp_path):
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'stake_usd': '2.50', 'stake_usd_pendente': '3'}))
    st = relay.montar_status(tmp_path, utc=lambda: 1000)
    assert st['stake_usd'] == '2.50' and st['stake_usd_pendente'] == '3'
    st2 = relay.montar_status(tmp_path / 'vazio', utc=lambda: 1000)
    assert st2['stake_usd'] == '1' and st2['stake_usd_pendente'] is None


# --- runner: helpers de config ---

def test_runner_stake_config_roundtrip(tmp_path):
    from scripts.aceite_1_live_demo import (_stake_config_ler,
                                            _stake_config_gravar)
    assert _stake_config_ler(tmp_path) == ('1', None)
    _stake_config_gravar(tmp_path, ativo='2')
    assert _stake_config_ler(tmp_path) == ('2', None)
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'stake_usd': '2', 'stake_usd_pendente': '5'}))
    assert _stake_config_ler(tmp_path) == ('2', '5')
    _stake_config_gravar(tmp_path, promover='5')
    assert _stake_config_ler(tmp_path) == ('5', None)
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'stake_usd': '5', 'stake_usd_pendente': '7'}))
    _stake_config_gravar(tmp_path, rejeitar=True)
    assert _stake_config_ler(tmp_path) == ('5', None)
    # config quebrada NUNCA derruba: cai no default
    (tmp_path / 'odt-config.json').write_text('{quebrado')
    assert _stake_config_ler(tmp_path) == ('1', None)
