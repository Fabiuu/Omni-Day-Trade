"""Tests for PANEL_RECEIVER_FIXTURE_V1 - pure offline state transitions."""
import copy
import json
import pytest
from engine.bridge import panel_receiver_fixture as prf
from engine.bridge import panel_snapshot as ps
from engine.bridge import agent_view as av
from engine.bridge import panel_display_age as pda


def make_panel(seq: int = 1, boot_id: str = 'boot_test', age: float = 1.0,
               engine_state: str = 'RUNNING') -> dict:
    """Build a valid panel snapshot."""
    view = av.build_agent_view(
        {'favor': dict(status='voted', vote=True, confidence=0.7,
                       observed_mono=0, reason_code='approve')},
        now_mono=int(age) + 100
    )
    snapshot = dict(
        boot_id=boot_id, seq=seq, acq_age_s=age,
        engine_state=engine_state, mode='DEMO',
        services={'ws_connected': True}, pc={}, usage={},
        demo_entries=[], errors=[]
    )
    return ps.build_panel_snapshot(snapshot, view)


def initial_state(boot='boot_test', epoch='rx1', floor=0) -> dict:
    return prf.new_receiver(boot, epoch, floor)


def test_initial_state_shape():
    state = initial_state()
    assert state['v'] == prf.VERSION
    assert state['expected_boot_id'] == 'boot_test'
    assert state['receiver_epoch'] == 'rx1'
    assert state['seq_floor'] == 0
    assert state['last_asof_us'] is None
    assert state['original_panel'] is None
    assert state['received_us'] is None
    assert state['transit_upper_us'] is None
    assert prf.validate_receiver_state(state) is None


def test_initial_empty_tick():
    state = initial_state()
    result = prf.receive_step(state, None, 1000000, observed_epoch='rx1')
    assert result['event'] == prf.EVENT_EMPTY
    assert result['display'] is None
    assert result['state']['last_asof_us'] == 1000000
    assert result['state']['original_panel'] is None
    assert prf.validate_receiver_output(result) is None


def test_initial_empty_tick_clock_regression_fails():
    state = initial_state()
    r1 = prf.receive_step(state, None, 1000000, observed_epoch='rx1')
    with pytest.raises(prf.ReceiverError, match='^INVALID_CLOCK$'):
        prf.receive_step(r1['state'], None, 999999, observed_epoch='rx1')


def test_first_panel_accepted():
    state = initial_state()
    panel = make_panel(seq=1)
    result = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    assert result['event'] == prf.EVENT_ACCEPTED
    assert result['display'] is not None
    assert result['state']['original_panel'] == panel
    assert result['state']['received_us'] == 2000000
    assert result['state']['transit_upper_us'] == 50000
    assert result['state']['last_asof_us'] == 2000000
    assert prf.validate_receiver_output(result) is None


def test_first_panel_below_floor_rejected():
    state = initial_state(floor=5)
    panel = make_panel(seq=3)
    result = prf.receive_step(state, panel, 2000000, transit_upper_us=None, observed_epoch='rx1')
    assert result['event'] == prf.EVENT_REPLAY
    assert result['display'] is None
    assert result['state']['original_panel'] is None
    assert result['state']['transit_upper_us'] is None
    assert prf.validate_receiver_output(result) is None


def test_first_panel_at_floor_rejected():
    state = initial_state(floor=5)
    panel = make_panel(seq=5)
    result = prf.receive_step(state, panel, 2000000, transit_upper_us=None, observed_epoch='rx1')
    assert result['event'] == prf.EVENT_REPLAY
    assert result['display'] is None


def test_first_panel_unknown_transit_is_accepted():
    r=prf.receive_step(initial_state(),make_panel(),2000000,observed_epoch='rx1')
    assert r['event']=='ACCEPTED'
    assert r['state']['transit_upper_us'] is None
    assert r['display']['display']['snapshot']['status']=='UNKNOWN'
    assert r['display']['display']['snapshot']['age_upper_s'] is None


def test_duplicate_same_panel_retains_first_receipt():
    state = initial_state()
    panel = make_panel(seq=1)
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Duplicate 30s later - must not reset received_us or transit
    r2 = prf.receive_step(r1['state'], panel, 32000000, transit_upper_us=None, observed_epoch='rx1')
    assert r2['event'] == prf.EVENT_DUPLICATE
    assert r2['state']['received_us'] == 2000000  # First receipt preserved
    assert r2['state']['transit_upper_us'] == 50000  # First transit preserved
    assert r2['state']['last_asof_us'] == 32000000  # Only asof updated
    assert prf.validate_receiver_output(r2) is None


def test_duplicate_transit_must_be_none():
    state = initial_state()
    panel = make_panel(seq=1)
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    with pytest.raises(prf.ReceiverError, match='^INVALID_INPUT$'):
        prf.receive_step(r1['state'], panel, 32000000, transit_upper_us=100000, observed_epoch='rx1')


def test_same_seq_different_snapshot_equivocation():
    state = initial_state()
    panel1 = make_panel(seq=1)
    r1 = prf.receive_step(state, panel1, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Same seq, different snapshot (different age)
    panel2 = make_panel(seq=1, age=2.0)
    with pytest.raises(prf.ReceiverError, match='^EQUIVOCATION$'):
        prf.receive_step(r1['state'], panel2, 3000000, transit_upper_us=50000, observed_epoch='rx1')


def test_same_seq_different_agent_view_equivocation():
    state = initial_state()
    panel1 = make_panel(seq=1)
    r1 = prf.receive_step(state, panel1, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Same seq, different agent view (permuted agents)
    panel2 = copy.deepcopy(panel1)
    panel2['agent_view']['agents'].reverse()
    with pytest.raises(prf.ReceiverError, match='^EQUIVOCATION$'):
        prf.receive_step(r1['state'], panel2, 3000000, transit_upper_us=50000, observed_epoch='rx1')


def test_int_vs_float_equivocation():
    state = initial_state()
    panel1 = make_panel(seq=1)
    r1 = prf.receive_step(state, panel1, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Same seq, int vs float in seq (would be caught by validation but test canonical equality)
    panel2 = copy.deepcopy(panel1)
    panel2['snapshot']['acq_age_s'] = 1  # validated age1 vs1.0, same seq
    with pytest.raises(prf.ReceiverError, match='^EQUIVOCATION$'):
        prf.receive_step(r1['state'], panel2, 3000000, observed_epoch='rx1')


def test_higher_seq_accepted_gaps_allowed():
    state = initial_state()
    panel1 = make_panel(seq=1)
    r1 = prf.receive_step(state, panel1, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Gap: seq 5 accepted directly
    panel5 = make_panel(seq=5)
    r2 = prf.receive_step(r1['state'], panel5, 3000000, transit_upper_us=60000, observed_epoch='rx1')
    assert r2['event'] == prf.EVENT_ACCEPTED
    assert r2['state']['original_panel'] == panel5
    assert r2['state']['received_us'] == 3000000
    assert r2['state']['transit_upper_us'] == 60000
    assert prf.validate_receiver_output(r2) is None


def test_lower_seq_replay_preserves_cached():
    state = initial_state()
    panel5 = make_panel(seq=5)
    r1 = prf.receive_step(state, panel5, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Replay seq 3 - must preserve seq 5
    panel3 = make_panel(seq=3)
    r2 = prf.receive_step(r1['state'], panel3, 3000000, transit_upper_us=None, observed_epoch='rx1')
    assert r2['event'] == prf.EVENT_REPLAY
    assert r2['state']['original_panel'] == panel5
    assert r2['state']['received_us'] == 2000000
    assert r2['state']['transit_upper_us'] == 50000
    assert r2['state']['last_asof_us'] == 3000000
    assert prf.validate_receiver_output(r2) is None


def test_replay_below_floor_after_cached_preserves():
    state = initial_state(floor=2)
    panel5 = make_panel(seq=5)
    r1 = prf.receive_step(state, panel5, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    panel1 = make_panel(seq=1)  # Below floor
    r2 = prf.receive_step(r1['state'], panel1, 3000000, transit_upper_us=None, observed_epoch='rx1')
    assert r2['event'] == prf.EVENT_REPLAY
    assert r2['state']['original_panel'] == panel5


def test_different_boot_stream_mismatch():
    state = initial_state(boot='boot_a')
    panel = make_panel(boot_id='boot_b')
    with pytest.raises(prf.ReceiverError, match='^STREAM_MISMATCH$'):
        prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')


def test_receiver_epoch_mismatch():
    state = initial_state(epoch='rx1')
    panel = make_panel()
    with pytest.raises(prf.ReceiverError, match='^INVALID_CLOCK$'):
        prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx2')


def test_clock_regression_fails():
    state = initial_state()
    panel = make_panel(seq=1)
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    with pytest.raises(prf.ReceiverError, match='^INVALID_CLOCK$'):
        prf.receive_step(r1['state'], None, 1999999, observed_epoch='rx1')


def test_tick_updates_only_asof():
    state = initial_state()
    panel = make_panel(seq=1)
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    r2 = prf.receive_step(r1['state'], None, 3000000, observed_epoch='rx1')
    assert r2['event'] == prf.EVENT_TICK
    assert r2['state']['last_asof_us'] == 3000000
    assert r2['state']['received_us'] == 2000000
    assert r2['state']['transit_upper_us'] == 50000
    assert r2['state']['original_panel'] == panel
    assert prf.validate_receiver_output(r2) is None


def test_tick_transit_must_be_none():
    state = initial_state()
    panel = make_panel(seq=1)
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    with pytest.raises(prf.ReceiverError, match='^INVALID_INPUT$'):
        prf.receive_step(r1['state'], None, 3000000, transit_upper_us=100000, observed_epoch='rx1')


def test_transit_none_unknown_not_zero():
    a=prf.receive_step(initial_state(),make_panel(age=0),0,observed_epoch='rx1')
    b=prf.receive_step(initial_state(),make_panel(age=0),0,0,observed_epoch='rx1')
    assert a['display']['display']['snapshot']['status']=='UNKNOWN'
    assert b['display']['display']['snapshot']['status']=='WITHIN_BOUND_FIXTURE'
    t=prf.receive_step(a['state'],None,31000000,observed_epoch='rx1')
    assert t['display']['display']['snapshot']['status']=='STALE'
    assert t['display']['display']['snapshot']['age_upper_s'] is None


def test_view_anchor_always_none_in_display():
    state = initial_state()
    panel = make_panel(seq=1)
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    display = r1['display']
    # View anchor is None -> agents unavailable/stale
    for agent in display['display']['agents']:
        if agent['id'] == 'favor':
            assert agent['status'] in (pda.S_UNKNOWN, pda.S_STALE)
            assert agent['current_vote'] is None
            assert agent['current_confidence'] is None


def test_snapshot_age_changes_with_new_seq_but_view_still_none():
    state = initial_state()
    panel1 = make_panel(seq=1, age=1.0)
    r1 = prf.receive_step(state, panel1, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # New seq with different age
    panel2 = make_panel(seq=2, age=5.0)
    r2 = prf.receive_step(r1['state'], panel2, 3000000, transit_upper_us=60000, observed_epoch='rx1')
    # Snapshot age should reflect new panel
    assert r2['display']['display']['snapshot']['age_lower_s'] is not None
    # But view anchor still None
    for agent in r2['display']['display']['agents']:
        if agent['id'] == 'favor':
            assert agent['status'] in (pda.S_UNKNOWN, pda.S_STALE)


def test_display_flags_always_false():
    state = initial_state()
    panel = make_panel(seq=1)
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    display = r1['display']
    assert display['display_only'] is True
    assert display['read_only'] is True
    assert display['actions_enabled'] is False
    assert display['execution_allowed'] is False
    assert display['purchase_gate'] is False
    assert display['calibrated'] is False


# Input validation tests
@pytest.mark.parametrize('boot_id', [1, 1.0, True, '', 'x'*65, 'bad@id', 'bad id'])
def test_boot_id_validation(boot_id):
    with pytest.raises(prf.ReceiverError, match='^INVALID_INPUT$'):
        prf.new_receiver(boot_id, 'rx1', 0)


@pytest.mark.parametrize('epoch', [1, 1.0, True, '', 'x'*65, 'bad@epoch', 'bad epoch'])
def test_epoch_validation(epoch):
    with pytest.raises(prf.ReceiverError, match='^INVALID_INPUT$'):
        prf.new_receiver('boot_test', epoch, 0)


@pytest.mark.parametrize('floor', [-1, 2000000001, 1.0, True, '5'])
def test_seq_floor_validation(floor):
    with pytest.raises(prf.ReceiverError, match='^INVALID_INPUT$'):
        prf.new_receiver('boot_test', 'rx1', floor)


@pytest.mark.parametrize('now_us', [-1, 2**53 + 1, 1.0, True, '1000000'])
def test_now_us_validation(now_us):
    state = initial_state()
    with pytest.raises(prf.ReceiverError, match='^INVALID_CLOCK$'):
        prf.receive_step(state, None, now_us, observed_epoch='rx1')


@pytest.mark.parametrize('transit', [-1, 2**53 + 1, 1.0, True, '1000000', float('nan')])
def test_transit_validation(transit):
    state = initial_state()
    panel = make_panel(seq=1)
    with pytest.raises(prf.ReceiverError, match='^INVALID_CLOCK$'):
        prf.receive_step(state, panel, 2000000, transit_upper_us=transit, observed_epoch='rx1')


# Bool/subclass rejection
class I(int): pass
class F(float): pass

@pytest.mark.parametrize('value', [True, False, I(1), F(1.0)])
def test_bool_subclass_rejected_in_clock(value):
    state = initial_state()
    with pytest.raises(prf.ReceiverError):
        prf.receive_step(state, None, value, observed_epoch='rx1')


# Size/depth/node limits - these fail at panel validation level with INVALID_INPUT
def test_state_size_limit():
    state = initial_state()
    # Create a large panel that would exceed output bounds
    panel = make_panel(seq=1)
    # Add huge errors array - panel validator will reject with INVALID_INPUT
    panel['snapshot']['errors'] = ['x' * 10000] * 10
    with pytest.raises(prf.ReceiverError, match='^INVALID_INPUT$'):
        prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')


def test_cycle_rejected():
    state = initial_state()
    panel = make_panel(seq=1)
    panel['snapshot']['errors'].append(panel)  # cycle
    with pytest.raises(prf.ReceiverError, match='^INVALID_INPUT$'):
        prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')


def test_non_string_key_rejected():
    state = initial_state()
    panel = make_panel(seq=1)
    panel['snapshot']['services'][1] = True  # non-string key
    with pytest.raises(prf.ReceiverError, match='^INVALID_INPUT$'):
        prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')


def test_depth_limit():
    state = initial_state()
    panel = make_panel(seq=1)
    # Create deep nesting
    x = panel['snapshot']['errors']
    for _ in range(20):
        y = []
        x.append(y)
        x = y
    with pytest.raises(prf.ReceiverError, match='^INVALID_INPUT$'):
        prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')


# Validator tests
def test_validator_state_structure():
    state = initial_state()
    assert prf.validate_receiver_state(state) is None
    # Missing key
    bad = copy.deepcopy(state)
    del bad['v']
    assert prf.validate_receiver_state(bad) is not None


def test_validator_output_compatibility():
    state = initial_state()
    panel = make_panel(seq=1)
    result = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    assert prf.validate_receiver_output(result) is None

    # EMPTY with cache should fail
    bad = copy.deepcopy(result)
    bad['event'] = prf.EVENT_EMPTY
    assert prf.validate_receiver_output(bad) is not None

    # TICK without cache should fail
    bad = copy.deepcopy(result)
    bad['event'] = prf.EVENT_TICK
    bad['state']['original_panel'] = None
    assert prf.validate_receiver_output(bad) is not None

    # ACCEPTED receipt != last_asof should fail
    bad = copy.deepcopy(result)
    bad['state']['received_us'] = 1000000
    bad['state']['last_asof_us'] = 2000000
    assert prf.validate_receiver_output(bad) is not None


def test_validator_cannot_prove_provenance():
    """Validator checks structure/compatibility but cannot attest provenance."""
    state = initial_state()
    panel = make_panel(seq=1)
    result = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # A forged state with same structure passes validator
    forged = copy.deepcopy(result)
    forged['state']['received_us'] = 999999  # Different from actual
    forged['state']['last_asof_us'] = 999999
    # This passes structural validation but provenance is not authenticated
    assert prf.validate_receiver_output(forged) is None


# Deterministic output tests
def test_deterministic_same_first_receipt():
    """Two different replay/tick schedules with same first receipt yield same final display."""
    # Schedule A: accepted, tick, replay, tick
    state_a = initial_state()
    panel = make_panel(seq=1)
    r1 = prf.receive_step(state_a, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    r2 = prf.receive_step(r1['state'], None, 3000000, observed_epoch='rx1')
    r3 = prf.receive_step(r2['state'], panel, 4000000, transit_upper_us=None, observed_epoch='rx1')
    r4 = prf.receive_step(r3['state'], None, 5000000, observed_epoch='rx1')
    display_a = r4['display']

    # Schedule B: accepted, replay, tick, tick
    state_b = initial_state()
    r1 = prf.receive_step(state_b, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    r2 = prf.receive_step(r1['state'], panel, 3000000, transit_upper_us=None, observed_epoch='rx1')
    r3 = prf.receive_step(r2['state'], None, 4000000, observed_epoch='rx1')
    r4 = prf.receive_step(r3['state'], None, 5000000, observed_epoch='rx1')
    display_b = r4['display']

    assert display_a == display_b


# Malformed replay validated before ignored
def test_malformed_replay_validated_first():
    state = initial_state()
    panel = make_panel(seq=5)
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Replay with malformed panel (bad version) - must error before being ignored
    bad_panel = copy.deepcopy(panel)
    bad_panel['v'] = 'panel_snapshot_v2'
    with pytest.raises(prf.ReceiverError, match='^INVALID_INPUT$'):
        prf.receive_step(r1['state'], bad_panel, 3000000, transit_upper_us=None, observed_epoch='rx1')


# Immutable in/out isolation
def test_input_isolation():
    state = initial_state()
    panel = make_panel(seq=1)
    original_panel_copy = copy.deepcopy(panel)
    original_state_copy = copy.deepcopy(state)
    prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    assert panel == original_panel_copy
    assert state == original_state_copy


def test_output_isolation():
    state = initial_state()
    panel = make_panel(seq=1)
    result = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Mutate output
    result['state']['original_panel']['snapshot']['seq'] = 999
    # New call should not see mutation
    result2 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    assert result2['state']['original_panel']['snapshot']['seq'] == 1


# Subnormal age inheritance tests (exact 30+submicro)
@pytest.mark.parametrize('tiny',[1e-60,5e-324])
def test_submicro_plus_30_stale(tiny):
    """Sub-microsecond age + 30s elapsed = STALE with lower='30', upper='30.000001'."""
    state = initial_state()
    panel = make_panel(seq=1, age=tiny)  # sub-microsecond age
    # First accept at 2000000
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=0, observed_epoch='rx1')
    # Then tick 30s later
    r2 = prf.receive_step(r1['state'], None, 32000000, observed_epoch='rx1')
    display = r2['display']
    # 30s elapsed + submicro = STALE with lower='30', upper='30.000001'
    assert display['display']['snapshot']['status'] == pda.S_STALE
    assert display['display']['snapshot']['age_lower_s'] == '30'
    assert display['display']['snapshot']['age_upper_s'] == '30.000001'


# Rollback demonstration
def test_rollback_cannot_be_detected():
    """Caller substituting structurally consistent prior state cannot be detected."""
    state = initial_state()
    panel = make_panel(seq=1)
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Caller rolls back to initial state
    rolled_back = initial_state()
    # Validator accepts it as structurally valid
    assert prf.validate_receiver_state(rolled_back) is None
    # But it's a different logical state - receiver cannot detect


# Floor boundary tests
@pytest.mark.parametrize('floor', [0, 1, 2000000000])
def test_floor_boundaries(floor):
    state = initial_state(floor=floor)
    assert state['seq_floor'] == floor
    assert prf.validate_receiver_state(state) is None


# Missing agent UNAVAILABLE, snapshot STALE never makes missing current
def test_missing_agent_unavailable():
    state = initial_state()
    panel = make_panel(seq=1)
    result = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    display = result['display']
    # All 9 agents present, missing ones (not in agent_view) are UNAVAILABLE
    # But our test panel only has 'favor' - others are unavailable
    unavailable_agents = [a for a in display['display']['agents'] if a['status'] == pda.S_MISSING]
    assert len(unavailable_agents) == 8  # 8 missing


def test_stale_snapshot_does_not_revive_missing():
    state = initial_state()
    panel = make_panel(seq=1)
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Tick forward past 30s
    r2 = prf.receive_step(r1['state'], None, 35000000, observed_epoch='rx1')
    display = r2['display']
    # Missing agents stay UNAVAILABLE (MISSING), not revived
    missing = [a for a in display['display']['agents'] if a['status'] == pda.S_MISSING]
    assert len(missing) == 8


# Original panel stale preserved on replay
def test_original_stale_preserved_on_replay():
    state = initial_state()
    panel = make_panel(seq=5, age=40.0)  # Stale snapshot
    r1 = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    # Replay with fresh-looking panel (lower age) - must NOT replace
    fresh_panel = make_panel(seq=3, age=1.0)
    r2 = prf.receive_step(r1['state'], fresh_panel, 3000000, transit_upper_us=None, observed_epoch='rx1')
    assert r2['event'] == prf.EVENT_REPLAY
    assert r2['state']['original_panel'] == panel  # Stale original preserved
    # Display aged from retained stale frame
    assert r2['display']['display']['snapshot']['status'] == pda.S_STALE


# Canonical equality: arrays NOT normalized, object keys sorted
def test_canonical_equality_ignores_key_order():
    state = initial_state()
    panel1 = make_panel(seq=1)
    # Create panel with different key order
    panel2 = json.loads(json.dumps(panel1, sort_keys=False))
    # Force different key order by reconstructing
    panel2 = dict(reversed(list(panel2.items())))
    panel2['snapshot'] = dict(reversed(list(panel2['snapshot'].items())))
    # Actually they'll be equal after canonical JSON
    r1 = prf.receive_step(state, panel1, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    r2 = prf.receive_step(r1['state'], panel2, 3000000, transit_upper_us=None, observed_epoch='rx1')
    assert r2['event'] == prf.EVENT_DUPLICATE


# No automatic fold / inferred authority
def test_no_ready_allow_action_fields():
    state = initial_state()
    panel = make_panel(seq=1)
    result = prf.receive_step(state, panel, 2000000, transit_upper_us=50000, observed_epoch='rx1')
    display = result['display']
    assert 'ready' not in display
    assert 'allow' not in display
    assert 'action' not in display


if __name__ == '__main__':
    pytest.main([__file__, '-v'])

class DS(dict): pass
class LS(list): pass
class SS(str): pass

def accepted(**kw):
    return prf.receive_step(initial_state(),make_panel(**kw),1000000,0,observed_epoch='rx1')

@pytest.mark.parametrize('transit',[0,1,2**53])
def test_empty_tick_cannot_install_bound(transit):
    state=initial_state();saved=copy.deepcopy(state)
    with pytest.raises(prf.ReceiverError,match='^INVALID_INPUT$'):
        prf.receive_step(state,None,0,transit,observed_epoch='rx1')
    assert state==saved

@pytest.mark.parametrize('floor',[1,2,2000000000])
def test_forged_cache_at_or_below_floor_rejected(floor):
    state=accepted()['state'];state['seq_floor']=floor
    assert prf.validate_receiver_state(state)=='INVALID_INPUT'
    with pytest.raises(prf.ReceiverError,match='^INVALID_INPUT$'):
        prf.receive_step(state,None,2000000,observed_epoch='rx1')

@pytest.mark.parametrize('value',[None,[],{},True,0,DS(),LS(),lambda:None])
def test_public_bad_state_fixed_errors_and_validators(value):
    with pytest.raises(prf.ReceiverError,match='^(INVALID_INPUT|INVALID_CLOCK|LIMIT_EXCEEDED)$'):
        prf.receive_step(value,None,0,observed_epoch='rx1')
    assert prf.validate_receiver_state(value) is not None
    assert prf.validate_receiver_output(value) is not None

@pytest.mark.parametrize('field',['expected_boot_id','receiver_epoch','v'])
@pytest.mark.parametrize('bad',['\ud800','ｂoot',SS('boot_test'),[],True,'x'*100000])
def test_state_bad_labels(field,bad):
    state=initial_state();state[field]=bad
    assert prf.validate_receiver_state(state) is not None
    with pytest.raises(prf.ReceiverError,match='^(INVALID_INPUT|INVALID_CLOCK|LIMIT_EXCEEDED)$'):
        prf.receive_step(state,None,0,observed_epoch='rx1')

@pytest.mark.parametrize('bad',[None,'\ud800','rx1\n','ｒx1',SS('rx1'),[],True])
def test_observed_epoch_exact_fixed_error(bad):
    with pytest.raises(prf.ReceiverError,match='^INVALID_CLOCK$'):
        prf.receive_step(initial_state(),None,0,observed_epoch=bad)

@pytest.mark.parametrize('field',['last_asof_us','received_us','transit_upper_us'])
@pytest.mark.parametrize('bad',[True,I(1),-1,2**53+1,float('nan'),[],SS('1')])
def test_state_clock_fields(field,bad):
    state=accepted()['state'];state[field]=bad
    assert prf.validate_receiver_state(state) is not None

@pytest.mark.parametrize('event',['EMPTY','TICK','DUPLICATE','ACCEPTED','REPLAY'])
def test_wrapper_event_cache_compatibility(event):
    empty=prf.receive_step(initial_state(),None,0,observed_epoch='rx1')
    empty['event']=event
    assert (prf.validate_receiver_output(empty) is None)==(event in ('EMPTY','REPLAY'))
    cache=accepted();cache['event']=event
    assert (prf.validate_receiver_output(cache) is None)==(event!='EMPTY')

def test_wrapper_must_recompute_snapshot_and_view_mask():
    r=accepted(age=0)
    r['state']['last_asof_us']+=31000000;r['event']='TICK'
    assert prf.validate_receiver_output(r)=='INVALID_INPUT'
    # A separately valid fresh projection with a forged view anchor still fails.
    r=accepted(age=0);e='rx1';anchor=dict(expected_epoch=e,observed_epoch=e,received_us=1000000,asof_us=1000000,transit_upper_us=0)
    r['display']=pda.project_display(r['state']['original_panel'],anchor,anchor)
    # Fixture favor originally stale; supply a genuinely voted view instead.
    panel=make_panel(age=0);panel['agent_view']=av.build_agent_view({'favor':dict(status='voted',vote=True,confidence=.7,observed_mono=0,reason_code='approve')},now_mono=0)
    r=prf.receive_step(initial_state(),panel,1000000,0,observed_epoch=e)
    r['display']=pda.project_display(panel,anchor,anchor)
    assert pda.validate_panel_display_age(r['display']) is None
    assert prf.validate_receiver_output(r)=='INVALID_INPUT'

@pytest.mark.parametrize('key',['state','event','display'])
def test_wrapper_extra_missing_unhashable(key):
    r=accepted();r.pop(key);assert prf.validate_receiver_output(r) is not None
    r=accepted();r[key]=[];assert prf.validate_receiver_output(r) is not None
    r=accepted();r['extra']=None;assert prf.validate_receiver_output(r) is not None

def test_nested_state_display_output_no_aliases():
    r=accepted();s=copy.deepcopy(r['state'])
    out=prf.receive_step(s,None,2000000,observed_epoch='rx1')
    out['display']['original_panel']['snapshot']['seq']=999
    assert out['state']['original_panel']['snapshot']['seq']==1
    out['state']['original_panel']['agent_view']['agents'].reverse()
    assert s==r['state']

def test_error_does_not_mutate_input_or_cache():
    r=accepted();state=r['state'];saved=copy.deepcopy(state);bad=make_panel(seq=0);bad['v']='bad'
    with pytest.raises(prf.ReceiverError,match='^INVALID_INPUT$'):
        prf.receive_step(state,bad,2000000,0,observed_epoch='rx1')
    assert state==saved

@pytest.mark.parametrize('kind',['node','bytes','depth','cycle','surrogate','hugeint','subclass'])
def test_low_level_budget_canaries(kind):
    if kind=='node':obj={'a':None};limits=(100,10,2)
    elif kind=='bytes':obj='a'*99;limits=(100,10,100)
    elif kind=='depth':obj=[[[None]]];limits=(100,2,100)
    elif kind=='cycle':obj=[];obj.append(obj);limits=(100,10,100)
    elif kind=='surrogate':obj='\ud800';limits=(100,10,100)
    elif kind=='hugeint':obj=1<<100000;limits=(100,10,100)
    else:obj=DS();limits=(100,10,100)
    # Internal helper may expose UnicodeError; public API always normalizes it.
    with pytest.raises((prf.ReceiverError,UnicodeError)):
        prf._json_bound(obj,*limits)
    assert prf.validate_receiver_output(obj) is not None

def test_output_budget_enforced_before_return(monkeypatch):
    state=initial_state();saved=copy.deepcopy(state)
    monkeypatch.setattr(prf,'MAX_OUTPUT_BYTES',100)
    with pytest.raises(prf.ReceiverError,match='^LIMIT_EXCEEDED$'):
        prf.receive_step(state,make_panel(),0,0,observed_epoch='rx1')
    assert state==saved

def test_valid_forged_consistent_state_can_pass_but_not_authenticate():
    r=accepted(age=0);r['state']['received_us']=0;r['state']['last_asof_us']=0
    r['display']=pda.project_display(r['state']['original_panel'],dict(expected_epoch='rx1',observed_epoch='rx1',received_us=0,asof_us=0,transit_upper_us=0),None)
    assert prf.validate_receiver_output(r) is None

@pytest.mark.parametrize('seq',[0,2000000000])
def test_sequence_endpoint_transitions(seq):
    state=initial_state()
    r=prf.receive_step(state,make_panel(seq=seq),0,None,observed_epoch='rx1')
    assert r['event']==('REPLAY' if seq==0 else 'ACCEPTED')
    assert prf.validate_receiver_output(r) is None

def test_no_effect_imports():
    import ast
    from pathlib import Path
    tree=ast.parse(Path(prf.__file__).read_text())
    imports=[]
    for n in ast.walk(tree):
        if isinstance(n,ast.Import):imports += [a.name for a in n.names]
        elif isinstance(n,ast.ImportFrom):imports.append(n.module)
    assert set(imports)<={'json','math','re','functools','engine.bridge'}
    assert not {n.id for n in ast.walk(tree) if isinstance(n,ast.Name)} & {'open','eval','exec','__import__','print','input'}
