"""Halt reason uses closed code, never copies free-form details."""
import json

import pytest
from engine.storage.halt_status import halt_reason
from engine.application.forex_demo_relay import montar_status
from engine.storage.continuo_status import read_continuo_status


def test_halt_reason_and_local_relay_parity(tmp_path):
    (tmp_path / 'HALT_SISTEMA').write_text(json.dumps({
        'motivo': 'rc_manual_review', 'detalhe': 'SECRET'}))
    assert halt_reason(tmp_path) == 'rc_manual_review'
    for out in (montar_status(tmp_path), read_continuo_status(
            tmp_path, symbol='frxEURUSD', now_epoch=1796060000)):
        assert out['estado_robo'] == 'halt'
        assert out['halt_reason'] == 'rc_manual_review'
        assert 'SECRET' not in json.dumps(out)


def test_bad_or_missing_reason_never_discloses(tmp_path):
    assert halt_reason(tmp_path) is None
    for raw in ('bad json', '{"motivo":"token=SECRET"}', 'x' * 9000):
        (tmp_path / 'HALT_SISTEMA').write_text(raw)
        assert halt_reason(tmp_path) is None


def test_measurement_from_stake_writer_local_and_relay(tmp_path):
    from engine.application.forex_demo_stake_spin import grava_halt_stake

    assert grava_halt_stake(tmp_path, contagem=4)
    assert not grava_halt_stake(tmp_path, contagem=9)
    for out in (montar_status(tmp_path), read_continuo_status(
            tmp_path, symbol='frxEURUSD', now_epoch=1796060000)):
        assert out['estado_robo'] == 'halt'
        assert out['halt_reason'] == 'stake_divergente'
        assert out['halt_details'] == dict(valor=4, limite=3, unidade='recusas_consecutivas')


def test_measurement_has_no_text_or_unverified_counter(tmp_path):
    from engine.application.forex_demo_relay import _CHAVES_ADITIVAS_SEM_COLUNA
    from engine.storage.halt_status import halt_diagnostics

    path = tmp_path / 'HALT_SISTEMA'
    assert montar_status(tmp_path)['halt_details'] is None
    assert 'halt_details' in _CHAVES_ADITIVAS_SEM_COLUNA
    path.write_text(json.dumps(dict(motivo='rate_limited', detalhe='free form 98')))
    assert halt_diagnostics(tmp_path) == ('rate_limited', None)
    for value in ('77 confidential', float('nan'), True, -1, 1000001):
        path.write_text(json.dumps(dict(motivo='rate_limited', medicao=dict(
            valor=value, limite=5, unidade='quedas_na_janela', texto='confidential'))))
        out = montar_status(tmp_path)
        assert out['halt_details'] == dict(limite=5, unidade='quedas_na_janela')
        assert 'confidential' not in json.dumps(out)
    path.write_text(json.dumps(dict(motivo='rate_limited', medicao=dict(
        valor=6, limite=5, unidade='foreign_unit'))))
    assert halt_diagnostics(tmp_path) == ('rate_limited', None)


@pytest.mark.parametrize('scope', ['real_account', 'real_read_only'])
@pytest.mark.parametrize('code,expected', [
    ('par_bloqueado_2x_dia', None),
    ('stake divergente: confira a engrenagem', None),
    ('rate_limited', 'rate_limited'),
])
def test_real_status_keeps_legacy_halt_reason_and_no_details(tmp_path, scope, code, expected):
    clock = 1796060000
    if scope == 'real_account':
        (tmp_path / 'state.json').write_text(json.dumps(
            dict(schema_version=1, ts_epoch=clock, conta='REAL')))
    else:
        (tmp_path / 'real-leitura.json').write_text('{"real_somente_leitura":true}')
    (tmp_path / 'HALT_SISTEMA').write_text(json.dumps(dict(
        motivo=code, regra='stake_divergente',
        medicao=dict(valor=2, limite=2, unidade='bloqueios_no_dia'))))
    result = montar_status(tmp_path, utc=lambda: clock)
    assert result['estado_robo'] == 'halt'
    assert result['halt_reason'] == expected
    assert result['halt_details'] is None
