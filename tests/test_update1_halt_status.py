"""Halt reason uses closed code, never copies free-form details."""
import json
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
