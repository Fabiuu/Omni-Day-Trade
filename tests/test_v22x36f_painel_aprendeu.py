# -*- coding: utf-8 -*-
"""v22x36f painel 'o que aprendeu' (decisão registrada, fila 13:48): bloco
'aprendizado' do montar_status com pesos por indicador, priors do
estudo de base e fatores de vol; so sob ODT_APRENDIZADO_NUMERICO=1,
fail-closed None, legado byte-identico com a flag OFF."""
import json

import pytest

from engine.application.forex_demo_relay import montar_status


def _seed(tmp_path):
    mem = tmp_path / 'agents-memory'
    mem.mkdir()
    (tmp_path / 'base-study').mkdir()
    doc = {'date': '2026-11-24',
           'study': {'12|rsi_extreme': {'rate': 0.7, 'n': 40,
                                        'n_valid': 15}}}
    (tmp_path / 'base-study' / 'frxEURUSD.json').write_text(
        json.dumps(doc), encoding='utf-8')
    (tmp_path / 'azathoth-hist').mkdir()
    candles = [[1700000000 + i * 60, 1.10 + (i % 50) * 0.0002]
               for i in range(2000)]
    # ultimo dia muito mais volatil
    for i in range(1440):
        candles.append([1700000000 + (2000 + i) * 60,
                        1.10 + (i % 40) * 0.004])
    (tmp_path / 'azathoth-hist' / 'frxEURUSD.json').write_text(
        json.dumps({'date': '2026-11-24', 'candles': candles}),
        encoding='utf-8')


def test_aprendizado_flag_off_byte_identico(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_APRENDIZADO_NUMERICO', raising=False)
    _seed(tmp_path)
    st = montar_status(tmp_path, utc=lambda: 12 * 3600 + 100)
    assert st['aprendizado'] is None


def test_aprendizado_bloco_com_priors_e_vol(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    _seed(tmp_path)
    st = montar_status(tmp_path, utc=lambda: 12 * 3600 + 100)
    bloco = st['aprendizado']
    assert type(bloco) is dict
    assert bloco['priors_base'] == {'frxEURUSD': {'rsi_extreme': 0.7}}
    assert bloco['vol_fatores']['frxEURUSD'] < 1.0
    # features vazio sem memoria de liquidacao = sem chave
    assert 'features' not in bloco
    # hora sem celula = sem priors
    st2 = montar_status(tmp_path, utc=lambda: 5 * 3600)
    assert 'priors_base' not in st2['aprendizado']


def test_aprendizado_fail_closed(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    # sem caches = None
    st = montar_status(tmp_path, utc=lambda: 12 * 3600)
    assert st['aprendizado'] is None
    # cache corrompido = ignorado
    (tmp_path / 'base-study').mkdir()
    (tmp_path / 'base-study' / 'frxEURUSD.json').write_text(
        '{lixo', encoding='utf-8')
    st2 = montar_status(tmp_path, utc=lambda: 12 * 3600)
    assert st2['aprendizado'] is None


@pytest.mark.parametrize('account', ['DEMO', 'REAL'])
def test_aprendizado_preserves_halt_scope_from_launcher_state(tmp_path, monkeypatch, account):
    from engine.storage.halt_status import write_halt_measurement

    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    _seed(tmp_path)
    clock = 12 * 3600 + 100
    (tmp_path / 'state.json').write_text(json.dumps(
        dict(schema_version=1, ts_epoch=clock, conta=account)))
    sentinel = tmp_path / 'HALT_SISTEMA'
    content = '{"motivo":"par_bloqueado_2x_dia"}'
    sentinel.write_text(content)
    detail = dict(valor=2, limite=2, unidade='bloqueios_no_dia')
    write_halt_measurement(sentinel, content, detail)
    st = montar_status(tmp_path, utc=lambda: clock)
    assert st['aprendizado']['priors_base'] == {'frxEURUSD': {'rsi_extreme': 0.7}}
    assert st['estado_robo'] == 'halt'
    assert st['halt_reason'] == ('par_bloqueado_2x_dia' if account == 'DEMO' else None)
    assert st['halt_details'] == (detail if account == 'DEMO' else None)
