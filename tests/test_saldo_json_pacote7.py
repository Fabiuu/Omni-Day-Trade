"""Pacote 7: saldo.json do runner (ODT_SALDO_JSON), precedencia por
ts_epoch no relay, saldo velho = sem dado. OFF = legado."""
import json

import pytest

import scripts.aceite_1_live_demo as runner
from engine.application import forex_demo_relay as relay
from engine.ops import saldo_json as sj

T0 = 1_800_000_000


def _ler(p):
    return json.loads((p / 'saldo.json').read_text())


def test_boot_so_demo_usd_numero_valido(tmp_path):
    assert not sj.grava_boot(tmp_path, {'balance': '10000.50', 'currency': 'USD'},
                             environment='real', agora=T0)
    assert not sj.grava_boot(tmp_path, {'balance': '1', 'currency': 'EUR'},
                             environment='demo', agora=T0)
    assert not sj.grava_boot(tmp_path, {'balance': 'abc', 'currency': 'USD'},
                             environment='demo', agora=T0)
    assert not sj.grava_boot(tmp_path, {'balance': '-3', 'currency': 'USD'},
                             environment='demo', agora=T0)
    assert not (tmp_path / 'saldo.json').exists()
    assert sj.grava_boot(tmp_path, {'balance': '10000.50', 'currency': 'USD'},
                         environment='demo', agora=T0)
    d = _ler(tmp_path)
    assert d['saldo_demo'] == 10000.5 and d['ts_epoch'] == T0
    assert d['environment'] == 'demo' and d['currency'] == 'USD'
    assert set(d) == {'saldo_demo', 'ts_epoch', 'fonte', 'environment',
                      'currency'}


def test_recibo_e_settle_precisam_de_base_demo(tmp_path):
    rec = json.dumps({'buy': {'balance_after': 9999.5}})
    assert not sj.grava_recibo(tmp_path, rec, agora=T0)      # sem base
    assert not sj.aplica_settle(tmp_path, '1.9', agora=T0)
    sj.grava_boot(tmp_path, {'balance': '10000', 'currency': 'USD'},
                  environment='demo', agora=T0)
    assert sj.grava_recibo(tmp_path, rec, agora=T0 + 5)
    assert _ler(tmp_path)['saldo_demo'] == 9999.5
    assert sj.aplica_settle(tmp_path, '1.9', agora=T0 + 900)
    assert _ler(tmp_path)['saldo_demo'] == 10001.4
    assert not sj.aplica_settle(tmp_path, 'x', agora=T0 + 901)
    assert not sj.grava_recibo(tmp_path, '{"buy":{}}', agora=T0 + 902)


def test_le_saldo_velho_ou_futuro_e_none(tmp_path):
    sj.grava_boot(tmp_path, {'balance': '5', 'currency': 'USD'},
                  environment='demo', agora=T0)
    assert sj.le_saldo(tmp_path, agora=T0 + 600) == (5.0, T0)
    assert sj.le_saldo(tmp_path, agora=T0 + 601) is None
    assert sj.le_saldo(tmp_path, agora=T0 - 61) is None
    (tmp_path / 'saldo.json').write_text('{"saldo_demo": 5}')
    assert sj.le_saldo(tmp_path, agora=T0) is None


def test_helper_do_runner_off_e_noop(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_SALDO_JSON', raising=False)
    assert runner._saldo_json('grava_boot', tmp_path,
                              {'balance': '1', 'currency': 'USD'},
                              environment='demo') is False
    assert not (tmp_path / 'saldo.json').exists()
    monkeypatch.setenv('ODT_SALDO_JSON', '1')
    assert runner._saldo_json('grava_boot', tmp_path,
                              {'balance': '1', 'currency': 'USD'},
                              environment='demo') is True
    n = runner._FALHAS_SALDO['erro']
    assert runner._saldo_json('acao_inexistente', tmp_path) is False
    assert runner._FALHAS_SALDO['erro'] == n + 1


def _status(tmp_path, agora):
    return relay.montar_status(tmp_path, utc=lambda: agora)


def test_relay_off_le_saldo_json_legado_sem_idade(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_SALDO_JSON', raising=False)
    (tmp_path / 'saldo.json').write_text('{"saldo_demo": 77.5}')
    assert _status(tmp_path, T0)['saldo_demo'] == 77.5


def test_relay_on_usa_saldo_novo_e_esconde_velho(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_SALDO_JSON', '1')
    (tmp_path / 'saldo.json').write_text('{"saldo_demo": 77.5}')
    assert _status(tmp_path, T0)['saldo_demo'] is None    # sem ts = invalido
    sj.grava_boot(tmp_path, {'balance': '77.5', 'currency': 'USD'},
                  environment='demo', agora=T0)
    assert _status(tmp_path, T0 + 30)['saldo_demo'] == 77.5
    assert _status(tmp_path, T0 + 700)['saldo_demo'] is None


def test_relay_on_recibo_mais_novo_vence(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_SALDO_JSON', '1')
    sj.grava_boot(tmp_path, {'balance': '100', 'currency': 'USD'},
                  environment='demo', agora=T0)
    monkeypatch.setattr(relay, '_ultimo_buy', lambda w: {
        'contract_id': 1, 'purchase_time': T0 + 10, 'balance_after': 99.0})
    assert _status(tmp_path, T0 + 20)['saldo_demo'] == 99.0
    sj.grava_recibo(tmp_path, {'buy': {'balance_after': 98.0}}, agora=T0 + 10)
    assert _status(tmp_path, T0 + 20)['saldo_demo'] == 98.0   # ts >= recibo
