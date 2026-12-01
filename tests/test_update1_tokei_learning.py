"""Settled clear-control outcomes widen, never shrink the calendar gate."""
import pytest
from engine.data.agent_learning import tokei_fator_janela
from engine.storage.forex_agent_settlement_json import save_agent_settlement
from engine.agents.forex_role_pipeline import prepare_role_readings
from test_update1_raiden_vol import _rec, _args_limpo


def store(tmp_path, count, result, **changes):
    for i in range(count):
        rec = _rec(8000 + i, result, agent='entry_timer')
        rec.update(agent_kind='control', vote=None, control={
            'enabled': True, 'block_new_entries': False,
            'reason_code': 'clear', 'direction': None, 'role': 'guard'})
        rec.update(changes)
        save_agent_settlement(tmp_path, rec)


def test_empty_keeps_legacy(tmp_path):
    assert tokei_fator_janela(tmp_path) == 1.0


def test_loss_sample_widens_with_cap(tmp_path):
    store(tmp_path, 60, 'loss')
    assert tokei_fator_janela(tmp_path) == 2.0


def test_wins_never_shrink(tmp_path):
    store(tmp_path, 60, 'win')
    assert tokei_fator_janela(tmp_path) == 1.0


def test_blocked_controls_do_not_invent_counterfactual(tmp_path):
    store(tmp_path, 60, 'loss', control={'enabled': True,
        'block_new_entries': True, 'reason_code': 'high_impact_news',
        'direction': None, 'role': 'guard'})
    assert tokei_fator_janela(tmp_path) == 1.0


def test_directional_records_do_not_count_as_control(tmp_path):
    store(tmp_path, 60, 'loss', agent_kind='vote',
          vote={'direction': 'CALL', 'confidence': 0.7, 'status': 'available'},
          control=None)
    assert tokei_fator_janela(tmp_path) == 1.0


@pytest.mark.parametrize('factor', [None, False, -1, 0.5, float('nan')])
def test_invalid_factor_never_shrinks(factor):
    args = _args_limpo({'available': False})
    assert prepare_role_readings(**args, tokei_factor=factor) == prepare_role_readings(**args)


def test_wider_window_blocks_previously_clear_time():
    args = _args_limpo({'available': False})  # event+1801, just outside 30m
    assert not prepare_role_readings(**args)['block_new_entries']
    out = prepare_role_readings(**args, tokei_factor=2)
    assert out['block_new_entries']
    guard = out['readings']['entry_timer']
    assert guard['reason_code'] == 'high_impact_news'
    assert guard['learned_before_min'] == 30 and guard['learned_after_min'] == 60


def test_live_wiring_has_two_factor_reads():
    from pathlib import Path
    src = Path('scripts/aceite_1_live_demo.py').read_text()
    assert src.count('tokei_factor=_tokei_fator_leitura(work_root, extra_syms)') == 2
