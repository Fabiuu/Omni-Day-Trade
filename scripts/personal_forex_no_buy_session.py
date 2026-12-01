"""Local RAM-only cooperative session. No market inputs, provider or order capability.
Non-daemon thread cooperation is required; join timeout is NOT a hard exit bound.
"""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
import io
import json
import math
import os
from pathlib import Path
import signal
import stat
import sys
import threading
import time
import uuid
import warnings

VERSION = 'PERSONAL_FOREX_NO_BUY_SESSION_V1'
CHECKOUT = Path(__file__).resolve().parents[1]
STARTUP_SECONDS, WORK_SECONDS, JOIN_SECONDS, WAIT_SECONDS = 1.0, 2.0, 1.0, 0.05

class SessionInputError(ValueError):
    pass

class SessionError(RuntimeError):
    pass


def _require(value):
    if value is not True:
        raise SessionError('SESSION_FAILED')


@dataclass
class _State:
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    clock_epoch: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: str = 'INITIAL_UNKNOWN_STOPPED'
    exposure: str = 'UNKNOWN'
    ready: threading.Event = field(default_factory=threading.Event)
    stop_requested: threading.Event = field(default_factory=threading.Event)
    stop_observed: threading.Event = field(default_factory=threading.Event)
    finished: threading.Event = field(default_factory=threading.Event)
    worker_started: bool = False
    work_state_before_stop: str | None = None
    worker_failed: bool = False


def _worker(state):
    try:
        state.worker_started = True
        state.state = 'WAITING_FOR_VERIFIED_INPUT'
        state.ready.set()  # entry into actual wait work, not thread.start() alone
        while not state.stop_requested.wait(WAIT_SECONDS):
            pass
        state.work_state_before_stop = state.state
        state.stop_observed.set()  # only this worker can acknowledge its own STOP
    except BaseException:
        state.worker_failed = True
    finally:
        state.finished.set()  # completion by itself never substitutes for STOP ack


def _clock_value(clock, previous=None):
    value = clock()
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise SessionError('SESSION_FAILED')
    if previous is not None and value < previous:
        raise SessionError('SESSION_FAILED')
    return value


def _run_session(*, _clock=time.monotonic, _signal_flag=None, _control=None,
                 _target=_worker, _ready_observer=None, _thread_factory=threading.Thread, _state=None):
    """Test-only clock/control injection. CLI supplies no clients or work callbacks."""
    state = _State() if _state is None else _state
    worker = _thread_factory(target=_target, args=(state,), daemon=False, name='forex-no-input-session')
    started = False
    reason = None
    failed = False
    flag = _signal_flag if _signal_flag is not None else [None]

    def request_stop(candidate):
        nonlocal reason
        if reason is None:
            reason = candidate
        state.stop_requested.set()

    def captured_signal():
        return {signal.SIGINT:'SIGINT', getattr(signal,'SIGTERM',15):'SIGTERM'}.get(flag[0])

    try:
        # Native startup deadline is independent of any injected or broken work clock.
        startup_end = time.monotonic() + STARTUP_SECONDS
        worker.start()
        started = True
        while not state.ready.is_set():
            observed = captured_signal()
            if observed is not None:
                request_stop(observed)
            if state.finished.is_set() or time.monotonic() >= startup_end:
                raise SessionError('SESSION_FAILED')
            state.ready.wait(min(WAIT_SECONDS, max(0.0,startup_end-time.monotonic())))
        _require(state.worker_started is True and state.state=='WAITING_FOR_VERIFIED_INPUT')
        # Deadline begins only when the owner observes actual work readiness.
        began = previous = _clock_value(_clock)
        if _ready_observer is not None:
            _ready_observer()
        while reason is None:
            observed = captured_signal()
            if observed is not None:
                request_stop(observed)
                break
            if _control is not None:
                command = _control()
                if command is not None:
                    _require(command=='CANCEL')
                    request_stop('CANCEL')
                    break
            now = _clock_value(_clock, previous)
            previous = now
            # A signal captured during clock/control evaluation wins over deadline.
            observed = captured_signal()
            if observed is not None:
                request_stop(observed)
            elif now-began >= WORK_SECONDS:
                request_stop('DEADLINE')
            elif state.finished.wait(WAIT_SECONDS):
                raise SessionError('SESSION_FAILED')
    except BaseException:
        failed = True
        request_stop('CANCEL')
    finally:
        # Cleanup never consults fake/work clock, even when it failed or regressed.
        if started:
            request_stop(reason or 'CANCEL')
            worker.join(JOIN_SECONDS)
    if started and worker.is_alive():
        # No daemonization, unsafe thread kill, false ack, or hard-exit claim.
        raise SessionError('SESSION_STOP_UNCONFIRMED')
    if failed or not started or state.worker_failed or not state.ready.is_set():
        raise SessionError('SESSION_FAILED')
    if not (state.stop_observed.is_set() and state.finished.is_set()
            and state.worker_started is True and state.work_state_before_stop=='WAITING_FOR_VERIFIED_INPUT'):
        raise SessionError('SESSION_STOP_UNCONFIRMED')
    state.state = 'STOPPED_OBSERVED'
    return dict(version=VERSION, scope='LOCAL_RAM_ONLY_NO_INPUT', session_id=state.session_id,
        clock_epoch=state.clock_epoch,state=state.state,work_state_before_stop=state.work_state_before_stop,
        stop_reason=reason,stop_requested=True,stop_observed=True,worker_started=True,
        worker_finished=True,worker_joined=True,worker_alive=False,exposure='UNKNOWN',
        source_status='UNAVAILABLE',votes_status='UNAVAILABLE',settlement_status='UNAVAILABLE',
        phase_analysis_complete=False,final_available=False,rollover_allowed=False,
        hypothetical_intents=0,provider_no_buy_verified=False,execution_allowed=False,
        purchase_gate=False,live_ready=False,windows_validated=False,calibrated=False,
        restart_state='INITIAL_UNKNOWN_STOPPED')


def _new_root(raw):
    if type(raw) is not str or not raw or '\x00' in raw:
        raise SessionInputError('SESSION_INPUT_REJECTED')
    path = Path(raw)
    if (not path.is_absolute() or raw!=str(path) or any(p in ('.','..') for p in raw.replace('\\','/').split('/'))
            or '//' in raw.replace('\\','/') or path==Path(path.anchor) or path==CHECKOUT):
        raise SessionInputError('SESSION_INPUT_REJECTED')
    try:
        for parent in reversed(path.parents):
            info=parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise SessionInputError('SESSION_INPUT_REJECTED')
        try:
            path.lstat()
        except FileNotFoundError:
            pass
        else:
            raise SessionInputError('SESSION_INPUT_REJECTED')
        path.mkdir(mode=0o700)
    except (OSError,ValueError):
        raise SessionInputError('SESSION_INPUT_REJECTED') from None
    return path


def _same_typed(actual,expected):
    _require(type(actual) is dict and set(actual)==set(expected))
    for key,value in expected.items():
        _require(type(actual[key]) is type(value) and actual[key]==value)


class _Parser(argparse.ArgumentParser):
    def error(self,message):
        raise SessionInputError('SESSION_INPUT_REJECTED')

    def print_usage(self,file=None):
        (file or sys.stderr).write('SESSION_INPUT_REJECTED\n')


def main(argv=None):
    parser=_Parser(prog='personal_forex_no_buy_session',allow_abbrev=False,
        description='Finite local NO INPUT session, no provider, market data, orders or Windows validation.')
    parser.add_argument('--root',required=True,help='New absolute disposable destination; existing parent required.')
    args=list(sys.argv[1:] if argv is None else argv)
    if args==['--help']:
        parser.print_help()
        return 0
    prior={}
    flag=[None]
    def record_signal(number,frame):
        if flag[0] is None:
            flag[0]=number  # scalar only: no locks, events, I/O, JSON or join in handler
    try:
        if len(args)!=2 or args[0]!='--root':
            raise SessionInputError('SESSION_INPUT_REJECTED')
        parsed=parser.parse_args(args)
        path=_new_root(parsed.root)
        state=_State()  # session exists before installing signal handlers
        try:
            for number in (signal.SIGINT,signal.SIGTERM):
                prior[number]=signal.getsignal(number)
                signal.signal(number,record_signal)
            with warnings.catch_warnings(),redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
                warnings.simplefilter('ignore')
                report=_run_session(_signal_flag=flag,_state=state)
                encoded=json.dumps(report,sort_keys=True,separators=(',',':')).encode('utf8')
                _require(len(encoded)<=8192)
                destination=path/'session-summary.json'
                fd=os.open(str(destination),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'wb') as stream:
                    stream.write(encoded+b'\n')
                _same_typed(json.loads(destination.read_text(encoding='utf8')),report)
        finally:
            for number,handler in prior.items():
                signal.signal(number,handler)
    except SessionInputError:
        print('SESSION_INPUT_REJECTED',file=sys.stderr)
        return 2
    except SessionError as error:
        code='SESSION_STOP_UNCONFIRMED' if str(error)=='SESSION_STOP_UNCONFIRMED' else 'SESSION_FAILED'
        print(code,file=sys.stderr)
        return 3
    except BaseException:
        print('SESSION_FAILED',file=sys.stderr)
        return 3
    print(json.dumps(report,sort_keys=True,separators=(',',':')))
    return {'SIGINT':130,'SIGTERM':143}.get(report['stop_reason'],0)


if __name__=='__main__':
    raise SystemExit(main())
