"""Finite synthetic forex rehearsal. No provider, live runtime, or order authority."""
from contextlib import closing
from copy import deepcopy
import argparse
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import warnings

# Import source only from this checkout, never from supplied destination contents.
CHECKOUT = Path(__file__).resolve().parents[1]
if str(CHECKOUT) not in sys.path:
    sys.path.insert(0, str(CHECKOUT))
from engine.agents import directional_contract as dc, directional_adapter as da
from engine.agents import directional_scoreboard as sb, pipeline_trace as pt, fixture_archive as fa

ACCOUNT = 'FIXTURE_OFFLINE_REHEARSAL'
EPOCH = 'fixture_rehearsal_epoch_v1'
START = 1000000
READY = START + 900000000
END = READY + 10000000
SECOND_PAIR = 'frxUSDJPY'
AGENT_IDS = dc.AGENT_IDS
W_INITIAL = tuple((n, '1.000000000000') for n in AGENT_IDS)
SCOPE = dict(broker='deriv',asset_class='forex',product='options',contract_family='rise_fall',
    environment='demo',symbol='frxEURUSD',duration_s=900,decision_id='fixture_d1',signal_id='fixture_s1',
    horizon_id='fixture_h1',evidence_asof_ms=1000,weight_version='fixture_w1',config_version='fixture_c1',memory_version='fixture_m1')
UUID = '9edb146b-cc12-443d-898a-937a048771af'  # public synthetic metadata, not account identity
VERSION = 'FOREX_PERSONAL_APP_OFFLINE_REHEARSAL_V1'

class RehearsalInputError(ValueError):
    pass

class RehearsalError(RuntimeError):
    pass

def require(value):
    if value is not True:
        raise RehearsalError('REHEARSAL_FAILED')

def trusted_input(*, phase=da.INITIAL, phase_id='phase1', parent_phase_id=None,
                  knowledge_snapshot_id='snap1', parent_knowledge_snapshot_id=None,
                  provisional_digest=None, previous_contract=None, settlement_pin=None,
                  initial_empty_pin='empty_account_fixture',
                  weights=None, clock_epoch=EPOCH, received_us=None, checked_us=None,
                  produced_us=None, validated_utc_ms=1000):
    if weights is None:
        weights = [list(x) for x in W_INITIAL]
    if received_us is None:
        received_us = {n: READY for n in AGENT_IDS}
    if checked_us is None:
        checked_us = READY
    if produced_us is None:
        produced_us = READY
    return dict(
        scope=deepcopy(SCOPE),
        eligible_symbols=['frxEURUSD'],
        weights=weights,
        clock_epoch=clock_epoch,
        received_us=received_us,
        checked_us=checked_us,
        produced_us=produced_us,
        validated_utc_ms=validated_utc_ms,
        receipt_ttl_us=30000000,
        phase=phase,
        phase_id=phase_id,
        parent_phase_id=parent_phase_id,
        knowledge_snapshot_id=knowledge_snapshot_id,
        parent_knowledge_snapshot_id=parent_knowledge_snapshot_id,
        lineage=dict(
            provisional_digest=provisional_digest,
            previous_contract=previous_contract,
            settlement_pin=settlement_pin,
            initial_empty_pin=initial_empty_pin,
        ),
        expected=dict(account=ACCOUNT, environment='demo', profile=sb.FAMILY, currency='USD'),
        source_fixture=True,
        dependencies=[dict(
            id='candles', version='v1', cutoff_utc_ms=1000, pin='fixture_pin',
            publication_utc_ms=None, revision=None, source_ttl_verified=False,
        )],
    )

def records_all_buy(confidence=1.0, action='BUY'):
    return {n: dict(scope=deepcopy(SCOPE), status='available', action=action,
                    confidence=confidence, reason_code=action.lower()) for n in AGENT_IDS}

def receipt(*, phase=da.INITIAL, **kw):
    """Freeze a canonical receipt with all 11 agents BUY at confidence 1.0."""
    t = trusted_input(phase=phase, **kw)
    r = da.freeze(records_all_buy(), trusted=t)
    return r

def execution_dict(r, *, contract='contract1', direction='BUY',
                   buy_price='1', total_payout='1.8',
                   executed_us=READY+4, executed_utc_ms=1001,
                   execution_pin='execution_fixture'):
    return dict(
        version=da.VERSION,
        account=ACCOUNT,
        environment='demo',
        profile=sb.FAMILY,
        currency='USD',
        contract=contract,
        direction=direction,
        symbol='frxEURUSD',
        duration_s=900,
        receipt_digest=r.digest,
        confirmation='CONFIRMED_FIXTURE',
        buy_price=buy_price,
        total_payout=total_payout,
        clock_epoch=EPOCH,
        executed_us=executed_us,
        executed_utc_ms=executed_utc_ms,
        execution_pin=execution_pin,
        **da.FLAGS,
    )

def terminal_dict(*, contract='contract1', original_terminal_utc_ms=901001,
                  ordering_pin='terminal_fixture', evidence_pin='e1',
                  endpoint_pin='ep1', parser_version='parser1'):
    return dict(
        version=da.VERSION,
        account=ACCOUNT,
        contract=contract,
        original_terminal_utc_ms=original_terminal_utc_ms,
        clock_epoch='unix_utc_ms_v1',
        ordering_pin=ordering_pin,
        evidence_pin=evidence_pin,
        endpoint_pin=endpoint_pin,
        parser_version=parser_version,
        fixture_finality=True,
        **da.FLAGS,
    )

def outcome_dict(*, contract='contract1', revision_id='v1',
                 parent_revision_id=None, status='won', realized_profit='0.8',
                 fixture_finality=True, provider_event_utc_ms=901001,
                 applied_utc_ms=901002, external_id='transport', kind='fixture',
                 fixture_correction=False):
    return dict(
        account=ACCOUNT,
        contract=contract,
        revision_id=revision_id,
        parent_revision_id=parent_revision_id,
        status=status,
        realized_profit=realized_profit,
        fixture_finality=fixture_finality,
        provider_event_utc_ms=provider_event_utc_ms,
        applied_utc_ms=applied_utc_ms,
        external_id=external_id,
        kind=kind,
        fixture_correction=fixture_correction,
    )

def economic_fixture(fixture_id, bundles, receipts, terminals, outcomes, initial_weights=W_INITIAL):
    return pt.EconomicFixture(fixture_id, bundles, receipts, terminals, outcomes, initial_weights)

def inventory_dict(fixture_id='inv1', positions=None, us=START):
    return dict(fixture_id=fixture_id, account=ACCOUNT,
                positions=[] if positions is None else positions,
                us=us, clock_epoch=EPOCH)

def expected_context(r=None, *, gates=None, inventories=None, rearms=None,
                     acceptances=None, reconciliations=None, receipts=None, economics=None):
    r = r or receipt()
    attempt_id = pt.attempt_identity(ACCOUNT, 'fixture_d1', r.digest, 1)
    return pt.Expected(
        account=ACCOUNT,
        inventories=inventories if inventories is not None else (inventory_dict(),),
        rearms=rearms if rearms is not None else (
            dict(fixture_id='arm1', account=ACCOUNT, generation=1),
            dict(fixture_id='arm2', account=ACCOUNT, generation=2),
        ),
        gates=gates if gates is not None else (
            dict(fixture_id='gate1', account=ACCOUNT, receipt_digest=r.digest, generation=1),
        ),
        acceptances=acceptances if acceptances is not None else (
            dict(fixture_id='accepted1', account=ACCOUNT, contract='contract1',
                 receipt_digest=r.digest, direction='BUY', attempt_id=attempt_id),
        ),
        reconciliations=reconciliations if reconciliations is not None else (),
        receipts=receipts if receipts is not None else (r,),
        economics=economics if economics is not None else (),
    )

def event_dict(kind, us=None, **payload):
    return dict(
        seq=0,
        us=READY+10 if us is None else us,
        utc_ms=3000+((READY+10 if us is None else us)-START)//1000,
        clock_epoch=EPOCH,
        kind=kind,
        payload=payload,
    )

def base_events(r=None):
    r = r or receipt()
    return [
        event_dict('inventory', START, fixture_id='inv1'),
        event_dict('rearm', START, fixture_id='arm1', generation=1),
        event_dict('analysis_start', START, phase_id='phase1', snapshot_id='snap1', parent_snapshot_id=None),
        event_dict('analysis_complete', READY),
        event_dict('final', READY+1, receipt_digest=r.digest),
    ]

def seal_and_run(events, expected, trace_id='trace1', start_us=START, cutoff_us=END, clock_epoch=EPOCH):
    events = deepcopy(events)
    events.append(event_dict('boundary', cutoff_us, trace_id=trace_id))
    for i, e in enumerate(events):
        e['seq'] = i
    events = tuple(events)
    manifest = pt.seal(events, trace_id=trace_id, account=ACCOUNT,
                       start_us=start_us, cutoff_us=cutoff_us, clock_epoch=clock_epoch)
    return pt.run_trace(events, manifest=manifest, expected=expected)

def opened_events(r):
    return base_events(r)+[event_dict('reserve',READY+2,receipt_digest=r.digest,generation=1,gate_fixture='gate1'),event_dict('attempt',READY+3,generation=1),event_dict('accepted',READY+4,fixture_id='accepted1')]

def phase2_receipt(*,when,phase=da.PENDING,weights=W_INITIAL,symbol='frxEURUSD',provisional_digest=None):
    t=trusted_input(phase=phase,phase_id='phase2',parent_phase_id='phase1',knowledge_snapshot_id='snap2',parent_knowledge_snapshot_id='snap1',previous_contract='contract1',initial_empty_pin=None,settlement_pin='settled_fixture' if phase==da.FINAL else None,provisional_digest=provisional_digest,received_us={n:when for n in AGENT_IDS},checked_us=when,produced_us=when,weights=[list(x) for x in weights])
    t['scope'].update(decision_id='d2',signal_id='s2',horizon_id='h2',symbol=symbol)
    t['eligible_symbols']=['frxEURUSD',SECOND_PAIR]
    records=records_all_buy()
    for row in records.values():row['scope']=deepcopy(t['scope'])
    return da.freeze(records,trusted=t)

def phase2_start(when=READY+5):
    return event_dict('analysis_start',when,phase_id='phase2',snapshot_id='snap2',parent_snapshot_id='snap1')


def scenario():
    """Run independent boundary traces and one positive immutable history."""
    r = receipt()
    selection = da.revalidate(r)['selection']
    require(selection['result'] == 'BUY' and selection['quorum_count'] == 9
            and len(selection['effective_policy']) == 11)
    at = READY + 5 + 900000000
    # Each scenario freezes its own fresh receipt, not a report from the other run.
    for elapsed, expected_prep, expected_reason in (
        (899999999, 'PREPARING_NEXT', 'PHASE_ANALYSIS_INCOMPLETE'),
        (900000000, 'PROVISIONAL', 'OBSERVED'),
    ):
        when = READY + 5 + elapsed
        provisional = phase2_receipt(when=when)
        bound = seal_and_run(opened_events(r) + [phase2_start(), event_dict('provisional', when,
            receipt_digest=provisional.digest)], expected_context(r, receipts=(r, provisional)), cutoff_us=when+1)
        state = bound.history[-2][2]
        require((state.preparation, state.reason, state.exposure, len(state.intents)) ==
                (expected_prep, expected_reason, 'OPEN_FIXTURE', 1))
    bundle = da.bundle(r, execution=execution_dict(r), terminal=terminal_dict())
    won = outcome_dict()
    loss = outcome_dict(revision_id='v2', parent_revision_id='v1', status='lost',
        realized_profit='-1', fixture_correction=True)
    first = economic_fixture('eco1', (bundle,), (r,), (terminal_dict(),), (won,))
    corrected = economic_fixture('eco2', (bundle,), (r,), (terminal_dict(),), (won,loss))
    replay = da.replay_set(corrected.bundles, expected_receipts=corrected.expected_receipts,
        expected_terminals=corrected.expected_terminals, outcomes=corrected.outcomes, initial_weights=W_INITIAL)
    require(replay.replay.weights == tuple((n,'0.973000000000') for n in AGENT_IDS))
    provisional = phase2_receipt(when=at)
    final = phase2_receipt(when=at+4, phase=da.FINAL,
        weights=tuple((n,'0.973000000000') for n in AGENT_IDS), provisional_digest=provisional.digest)
    context = expected_context(r, receipts=(r,provisional,final), economics=(first,corrected),
        inventories=(inventory_dict(), inventory_dict('after',us=at+3)),
        reconciliations=(dict(fixture_id='recon',account=ACCOUNT,contract='contract1',
            economic_hash=replay.replay.version_hash,inventory_id='after'),))
    events = opened_events(r) + [phase2_start(),
        event_dict('provisional',at,receipt_digest=provisional.digest),
        event_dict('terminal_apply',at+1,fixture_id='eco1',contract='contract1'),
        event_dict('correction',at+2,fixture_id='eco2',contract='contract1'),
        event_dict('reconcile',at+3,fixture_id='recon'),
        event_dict('final',at+4,receipt_digest=final.digest)]
    result = seal_and_run(events, context, cutoff_us=at+5)
    state = result.state
    require(state.preparation=='FINAL' and state.exposure=='NONE_FIXTURE')
    require(state.final_receipt==final.digest and state.final_materialization_hash==replay.replay.version_hash)
    require(state.pending_materialization==() and state.reconciliation_id=='recon')
    require(len(state.intents)==len(state.contracts)==1 and len(state.ledger)==2)
    require(state.economic_replay.replay.weights==tuple((n,'0.973000000000') for n in AGENT_IDS))
    require(state.economic_replay.bundles==(bundle,))
    require(state.economic_replay.replay.canonical==((ACCOUNT,'contract1','lost'),))
    require(state.execution_allowed is False and state.purchase_gate is False and state.calibrated is False)
    return result, context


def new_root(raw):
    """Reject rather than resolve destination symlinks or normalize ambiguous paths."""
    if type(raw) is not str or not raw or '\x00' in raw:
        raise RehearsalInputError('REHEARSAL_INPUT_REJECTED')
    path = Path(raw)
    # Native canonical absolute spelling only. No ., .., duplicate separators or trailing separator.
    if not path.is_absolute() or raw != str(path) or any(p in ('.','..') for p in raw.replace('\\','/').split('/')) or '//' in raw.replace('\\','/'):
        raise RehearsalInputError('REHEARSAL_INPUT_REJECTED')
    if path == Path(path.anchor) or path == CHECKOUT:
        raise RehearsalInputError('REHEARSAL_INPUT_REJECTED')
    try:
        for parent in reversed(path.parents):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise RehearsalInputError('REHEARSAL_INPUT_REJECTED')
        try:
            path.lstat()
        except FileNotFoundError:
            pass
        else:
            raise RehearsalInputError('REHEARSAL_INPUT_REJECTED')
        path.mkdir(mode=0o700)  # exclusive leaf only; never chmod parents or clean partials
    except (OSError, ValueError):
        raise RehearsalInputError('REHEARSAL_INPUT_REJECTED') from None
    return path


def summary():
    return dict(version=VERSION, scope='FIXED_SYNTHETIC_OFFLINE', status='REHEARSAL_COMPLETED',
        trace_version=pt.VERSION, symbol='frxEURUSD', duration_s=900, simulated_phase_us=900000000,
        early_boundary='BLOCKED_AS_EXPECTED', exact_boundary='ACCEPTED_FIXTURE_ONLY',
        archive_status='HISTORY_ONLY', archive_sequence=1, hypothetical_intents=1,
        economic_applications=2, final_weight='0.973000000000', broker_settlement_verified=False,
        windows_validated=False, live_ready=False, execution_allowed=False, purchase_gate=False,
        calibrated=False, admission_blocked=True, read_only_recovery=True)


def same_typed(actual, expected):
    require(type(actual) is dict and set(actual)==set(expected))
    for key, value in expected.items():
        require(type(actual[key]) is type(value) and actual[key]==value)


def run(root):
    """Create a fresh disposable fixture root; never clean it, even after failure."""
    path = new_root(root)
    try:
        result, context = scenario()
        database = path/'rehearsal-v2.sqlite'
        require(fa.initialize(str(database),ledger_uuid=UUID,account=ACCOUNT).status=='INIT_OK')
        request = dict(ledger_uuid=UUID, account=ACCOUNT, commit_id='fixture_c1',
            previous_sequence=0, previous_hash='', events=tuple(da.load_json(e) for e in result.events),
            manifest=result.manifest, expected=context)
        reply = fa.append(str(database), **request)
        require(reply.status=='APPEND_OK' and type(reply.sequence) is int and reply.sequence==1)
        retry = fa.append(str(database), **request)  # original head, not the returned current head
        require(retry.status=='IDEMPOTENT_EXISTING' and retry.sequence==1 and retry.commit_hash==reply.commit_hash)
        before = database.read_bytes()
        recovered = fa.recover(str(database),ledger_uuid=UUID,account=ACCOUNT,expected_head=(1,reply.commit_hash))
        require(recovered.status=='HISTORY_ONLY' and type(recovered.sequence) is int and recovered.sequence==1)
        require(recovered.admission_blocked is True and recovered.execution_allowed is False
                and recovered.purchase_gate is False and recovered.calibrated is False)
        with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as conn:
            for table, count in (('commits',1),('checkpoints',1),('attempts',1),('contracts',1),('decisions',1),('marker_refs',1)):
                require(conn.execute('SELECT count(*) FROM '+table).fetchone()==(count,))
            require(conn.execute('PRAGMA integrity_check').fetchone()==('ok',))
        require(database.read_bytes()==before)  # read-only history check, not power-loss durability proof
        expected = summary()
        encoded = json.dumps(expected,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode('utf8')
        require(len(encoded)<=8192)
        dest = path/'rehearsal-summary.json'
        fd = os.open(str(dest),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as stream:
            stream.write(encoded+b'\n')
        actual = json.loads(dest.read_text(encoding='utf8'))
        same_typed(actual,expected)
        return actual
    except Exception:
        raise RehearsalError('REHEARSAL_FAILED') from None


class ClosedParser(argparse.ArgumentParser):
    def error(self, message):
        raise RehearsalInputError('REHEARSAL_INPUT_REJECTED')

    def print_usage(self, file=None):
        (file or sys.stderr).write('REHEARSAL_INPUT_REJECTED\n')


def main(argv=None):
    parser = ClosedParser(prog='forex_offline_rehearsal',allow_abbrev=False,
        description='Finite synthetic offline rehearsal. No network, orders or Windows validation.')
    parser.add_argument('--root',required=True,help='New absolute disposable destination; existing parent required.')
    args = list(sys.argv[1:] if argv is None else argv)
    if args==['--help']:
        parser.print_help()
        return 0
    try:
        if len(args)!=2 or args[0]!='--root':
            raise RehearsalInputError('REHEARSAL_INPUT_REJECTED')
        parsed = parser.parse_args(args)
        # Library diagnostics/warnings must not echo paths or input values through this CLI.
        with warnings.catch_warnings(), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            warnings.simplefilter('ignore')
            report = run(parsed.root)
    except RehearsalInputError:
        print('REHEARSAL_INPUT_REJECTED',file=sys.stderr)
        return 2
    except Exception:
        print('REHEARSAL_FAILED',file=sys.stderr)
        return 3
    print(json.dumps(report,sort_keys=True,separators=(',',':')))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
