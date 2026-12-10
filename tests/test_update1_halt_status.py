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
    from engine.storage.halt_status import write_halt_measurement
    texto = path.read_text()
    for fields in ({}, *({'valor': v} for v in ('77 confidential', float('nan'), True, -1, 1000001))):
        write_halt_measurement(path, texto, dict(
            limite=5, unidade='quedas_na_janela', texto='confidential', **fields))
        out = montar_status(tmp_path)
        assert out['estado_robo'] == 'halt'
        assert out['halt_details'] == dict(limite=5, unidade='quedas_na_janela')
        assert 'confidential' not in json.dumps(out)
    write_halt_measurement(path, texto, dict(valor=6, limite=5, unidade='foreign_unit'))
    assert halt_diagnostics(tmp_path) == ('rate_limited', None)


def test_measurement_does_not_cross_sentinel_generations(tmp_path):
    from engine.storage.halt_status import halt_diagnostics, write_halt_measurement

    path = tmp_path / 'HALT_SISTEMA'
    texto = json.dumps(dict(motivo='rate_limited', ts=1))
    path.write_text(texto)
    write_halt_measurement(path, texto, dict(valor=6, limite=5, unidade='quedas_na_janela'))
    assert halt_diagnostics(tmp_path)[1]['valor'] == 6
    replacement = tmp_path / 'replacement'
    replacement.write_text(texto)
    replacement.replace(path)
    assert halt_diagnostics(tmp_path) == ('rate_limited', None)


def test_stake_halt_legacy_bytes_persist_if_measurement_raises(tmp_path, monkeypatch):
    from engine.application.forex_demo_stake_spin import grava_halt_stake, MOTIVO_PARADA_STAKE
    from engine.storage import halt_status

    expected = {'motivo': MOTIVO_PARADA_STAKE, 'ts': 1234.568}
    seen = []

    def falha(path, *_args, **_kwargs):
        seen.append(json.loads(path.read_text()))
        raise RuntimeError('measurement failed')

    monkeypatch.setattr(halt_status, 'write_halt_measurement', falha)
    assert grava_halt_stake(tmp_path, agora=lambda: 1234.56789, contagem=3)
    assert seen == [expected]
    assert json.loads((tmp_path / 'HALT_SISTEMA').read_text()) == expected
    assert montar_status(tmp_path)['estado_robo'] == 'halt'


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
    from engine.storage.halt_status import write_halt_measurement
    path = tmp_path / 'HALT_SISTEMA'
    texto = json.dumps(dict(motivo=code))
    path.write_text(texto)
    write_halt_measurement(path, texto, dict(valor=2, limite=2, unidade='bloqueios_no_dia'),
                           rule='stake_divergente')
    result = montar_status(tmp_path, utc=lambda: clock)
    assert result['estado_robo'] == 'halt'
    assert result['halt_reason'] == expected
    assert result['halt_details'] is None


@pytest.mark.parametrize('source', ['launcher', 'runner'])
def test_halt_returns_while_optional_measurement_lock_is_occupied(tmp_path, source):
    import subprocess
    import sys
    from pathlib import Path

    from engine.ops.durable_json import lock_for, OwnerLease

    sidecar = tmp_path / 'HALT_SISTEMA.medicao.json'
    script = """
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from engine.application.forex_demo_stake_spin import grava_halt_stake, MOTIVO_PARADA_STAKE
from engine.storage.halt_status import halt_diagnostics
from scripts.launcher_demo_continuo import _halt

root, source = Path(sys.argv[1]), sys.argv[2]
if source == 'launcher':
    rule = 'rate_limited'
    assert _halt(SimpleNamespace(work_root=root), rule, medicao={
        'valor': 6, 'limite': 5, 'unidade': 'quedas_na_janela',
    }) == ('halt', rule)
else:
    rule = MOTIVO_PARADA_STAKE
    assert grava_halt_stake(root, contagem=3)
assert set(json.loads((root / 'HALT_SISTEMA').read_text())) == {'motivo', 'ts'}
assert json.loads((root / 'HALT_SISTEMA').read_text())['motivo'] == rule
assert halt_diagnostics(root)[1] is None
"""
    # Hold both locks: the current optional lease must fail immediately;
    # regressing to the shared blocking writer would make the child time out.
    with OwnerLease(sidecar), lock_for(sidecar):
        subprocess.run([sys.executable, '-c', script, str(tmp_path), source],
                       cwd=Path(__file__).resolve().parent.parent, check=True, timeout=5)
        assert not sidecar.exists()
        assert montar_status(tmp_path)['estado_robo'] == 'halt'


@pytest.mark.parametrize('raw', ['{bad json', '[' * 1000 + '0' + ']' * 1000])
def test_corrupt_optional_sidecar_does_not_hide_halt(tmp_path, raw):
    (tmp_path / 'HALT_SISTEMA').write_text('{"motivo":"rate_limited"}')
    (tmp_path / 'HALT_SISTEMA.medicao.json').write_text(raw)
    out = montar_status(tmp_path)
    assert out['estado_robo'] == 'halt'
    assert out['halt_reason'] == 'rate_limited'
    assert out['halt_details'] is None


def test_optional_measurement_windows_lock_is_one_nonblocking_attempt(tmp_path, monkeypatch):
    from engine.ops import durable_json
    from engine.storage.halt_status import write_halt_measurement

    attempts = []

    class WindowsLock:
        LK_NBLCK = 2

        def locking(self, _fd, mode, size):
            attempts.append((mode, size))
            raise OSError('busy')

    monkeypatch.setattr(durable_json, 'fcntl', None)
    monkeypatch.setattr(durable_json, 'msvcrt', WindowsLock())
    path = tmp_path / 'HALT_SISTEMA'
    texto = '{"motivo":"rate_limited"}'
    path.write_text(texto)
    write_halt_measurement(path, texto, {'valor': 6})
    assert attempts == [(WindowsLock.LK_NBLCK, 1)]
    assert not (tmp_path / 'HALT_SISTEMA.medicao.json').exists()
    assert path.read_text() == texto
