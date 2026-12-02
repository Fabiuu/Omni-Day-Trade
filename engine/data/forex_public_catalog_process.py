"""One-shot catalog process owner. Offline tests only until separately released.
Clocks and IPC are local facts, not antitamper. No hard OS/FS/start/reap bound.
"""
import json
import hashlib
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import time
import uuid

from engine.data.forex_public_catalog_receipt import (
    CatalogReceiptError, parse_catalog_receipt, recheck_catalog_receipt,
)

VERSION = 'PERSONAL_FOREX_PUBLIC_CATALOG_PROCESS_V1'
_CHILD_STAGES = frozenset({'control','env','ready','fetch','publish'})
ENDPOINT = 'wss://api.derivws.com/trading/v1/options/ws/public'
REQUEST = '{"active_symbols":"full","req_id":1}'
CHECKOUT = Path(__file__).resolve().parents[2]
CHILD = CHECKOUT / 'scripts' / 'forex_public_catalog_child.py'
WAIT = .025
STARTUP = 3.0
BUDGET_US = 10000000
DRAIN = 1.0
# An unresolved owner remains reachable across exceptions AND CLI return.
# This isn't a process-death/daemon recovery service.
_UNCONFIRMED_OWNERS = []
_A_CODES = frozenset(('CATALOG_INVALID_BYTES','CATALOG_INVALID_JSON','CATALOG_BOUNDS',
    'CATALOG_ENVELOPE_MISMATCH','CATALOG_PROFILE_UNSUPPORTED','CATALOG_EMPTY',
    'CATALOG_CLOCK_INVALID','CATALOG_EPOCH_MISMATCH','CATALOG_STALE'))


class CatalogProcessError(RuntimeError):
    def __init__(self, code, owner=None):
        super().__init__(code)
        self.owner = owner


def _fail(code='CATALOG_PROCESS_FAILED', owner=None):
    raise CatalogProcessError(code, owner)


def _us():
    return time.monotonic_ns() // 1000


def _int(value, minimum=0):
    return type(value) is int and minimum <= value <= 2**53


def _shape(value, names):
    if type(value) is not dict or set(value) != set(names.split()):
        _fail()


def _object(pairs):
    obj = {}
    for key, val in pairs:
        if key in obj:
            _fail()
        obj[key] = val
    return obj


def _constant(value):
    _fail()


def _json(raw):
    # Controls <=1024 bytes. String-aware container depth cap before decode.
    depth = 0
    inside = escaped = False
    for char in raw.decode('utf8'):
        if inside:
            if escaped: escaped = False
            elif char == '\\': escaped = True
            elif char == '"': inside = False
        elif char == '"': inside = True
        elif char in '[{':
            depth += 1
            if depth > 4: _fail()
        elif char in ']}': depth -= 1
    return json.loads(raw, object_pairs_hook=_object, parse_constant=_constant)


def _read(path, cap):
    before = path.lstat()
    if (not stat.S_ISREG(before.st_mode) or stat.S_ISLNK(before.st_mode)
            or before.st_size > cap or before.st_nlink != 1):
        _fail()
    fd = os.open(str(path), os.O_RDONLY | getattr(os,'O_NOFOLLOW',0) | getattr(os,'O_NONBLOCK',0))
    try:
        after = os.fstat(fd)
        if ((before.st_dev,before.st_ino,before.st_size) != (after.st_dev,after.st_ino,after.st_size)
                or not stat.S_ISREG(after.st_mode) or after.st_nlink != 1):
            _fail()
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(cap+1)
        if len(raw) > cap or len(raw) != after.st_size:
            _fail()
        return raw
    finally:
        os.close(fd)


def _publish(path, value, cap, *, staged=True):
    raw = json.dumps(value, sort_keys=True, separators=(',',':'), allow_nan=False).encode()
    if len(raw) > cap: _fail()
    part = path.with_suffix('.part') if staged else path
    fd = os.open(str(part), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as stream: stream.write(raw)
    if staged:
        if path.exists() or path.is_symlink(): _fail()
        os.rename(part, path)
    return value


def new_root(raw):
    if type(raw) is not str or not raw or '\x00' in raw: _fail('CATALOG_PROCESS_INPUT_REJECTED')
    path = Path(raw)
    if (not path.is_absolute() or raw != str(path) or path == Path(path.anchor) or path == CHECKOUT
            or '//' in raw.replace('\\','/')
            or any(x in ('.','..') for x in raw.replace('\\','/').split('/'))):
        _fail('CATALOG_PROCESS_INPUT_REJECTED')
    try:
        for parent in reversed(path.parents):
            mode = parent.lstat().st_mode
            if not stat.S_ISDIR(mode) or stat.S_ISLNK(mode): _fail('CATALOG_PROCESS_INPUT_REJECTED')
        try: path.lstat()
        except FileNotFoundError: pass
        else: _fail('CATALOG_PROCESS_INPUT_REJECTED')
        path.mkdir(mode=0o700)
    except (OSError,ValueError): _fail('CATALOG_PROCESS_INPUT_REJECTED')
    return path


def child_environment(root):
    env = {'WEBSOCKETS_MAX_FRAGMENTS':'64'}
    if os.name == 'nt':
        systemroot = os.environ.get('SystemRoot')
        if not systemroot: _fail()
        env.update(SystemRoot=systemroot, TEMP=str(root), TMP=str(root))
    return env


class CatalogProcessOwner:
    def __init__(self, root, *, _popen=subprocess.Popen, _clock=_us, _test_command=None,
                 _startup=None):
        self.root = root
        # janela de espera do READY do filho; None = STARTUP do modulo (3.0 em producao)
        self._startup = _startup
        self.session = uuid.uuid4().hex
        self.epoch = uuid.uuid4().hex
        self.proc = None
        self.reason = None
        self._used = False
        self._popen, self._clock = _popen, _clock
        self._test_command = _test_command
        self._reaped = False
        self._forced = False
        self._start_unconfirmed = False
        self.deadline = None

    def _now(self, previous=None):
        value = self._clock()
        if not _int(value) or (previous is not None and value < previous): _fail()
        return value

    def _request_stop(self, reason):
        if self.reason is None: self.reason = reason
        stop = self.root/'parent-stop.json'
        if not stop.exists():
            _publish(stop, dict(version=VERSION,session=self.session,reason=self.reason),256,staged=False)

    def _retain(self):
        if self not in _UNCONFIRMED_OWNERS: _UNCONFIRMED_OWNERS.append(self)

    def cleanup(self):
        """Retry only cleanup on this retained handle; never start another child."""
        if self.proc is None:
            return not self._start_unconfirmed
        try:
            if self.proc.poll() is None:
                try: self.proc.wait(timeout=DRAIN)
                except subprocess.TimeoutExpired: pass
            if self.proc.poll() is None:
                self._forced = True
                self.proc.terminate()
                try: self.proc.wait(timeout=DRAIN)
                except subprocess.TimeoutExpired: pass
            if self.proc.poll() is None:
                self._forced = True
                self.proc.kill()
                try: self.proc.wait(timeout=DRAIN)
                except subprocess.TimeoutExpired: pass
            if self.proc.poll() is None:
                self._retain()
                return False
            self.proc.wait(timeout=0)
            self._reaped = True
            if self in _UNCONFIRMED_OWNERS: _UNCONFIRMED_OWNERS.remove(self)
            return True
        except BaseException:
            self._retain()
            return False

    def _signal(self, flag):
        val = flag[0]
        if val == signal.SIGINT: return 'SIGINT'
        if val == signal.SIGTERM: return 'SIGTERM'
        return None

    def run(self, flag=None):
        if self._used or self._start_unconfirmed: _fail(owner=self)
        self._used = True
        flag = flag if flag is not None else [None]
        failed = None
        summary = None
        try:
            _publish(self.root/'parent-session.json',dict(version=VERSION,session=self.session,
                epoch=self.epoch),512,staged=False)
            before = self._now()
            command = self._test_command or [sys.executable,'-I','-B',str(CHILD),str(self.root)]
            if os.name == 'nt' and not self._test_command:
                import ntpath
                windowless = ntpath.join(ntpath.dirname(sys.executable), 'pythonw.exe')
                if os.path.isfile(windowless): command[0] = windowless
            options = dict(stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                cwd=str(self.root),env=child_environment(self.root),shell=False,close_fds=True)
            if os.name == 'nt':
                options['creationflags'] = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW)
            else: options['start_new_session'] = True
            try: self.proc = self._popen(command,**options)
            except BaseException:
                self._start_unconfirmed = True
                self._retain()
                _fail('CATALOG_PROCESS_START_UNCONFIRMED',self)
            start_end = time.monotonic()+(STARTUP if self._startup is None else self._startup)
            ready_path = self.root/'child-ready.json'
            while not ready_path.exists():
                reason = self._signal(flag)
                if reason:
                    self._request_stop(reason); _fail()
                if self.proc.poll() is not None or time.monotonic() >= start_end: _fail()
                time.sleep(WAIT)
            ready = _json(_read(ready_path,512))
            _shape(ready,'version session epoch child_us')
            observed = self._now(before)
            if (ready['version'] != VERSION or ready['session'] != self.session or ready['epoch'] != self.epoch
                    or not _int(ready['child_us']) or not before <= ready['child_us'] <= observed): _fail()
            # Cross-process comparison is checked BEFORE GO (therefore before network).
            if self._signal(flag):
                self._request_stop(self._signal(flag)); _fail()
            go_start = observed
            deadline = go_start+BUDGET_US
            self.deadline = deadline
            _publish(self.root/'parent-go.json',dict(version=VERSION,session=self.session,epoch=self.epoch,
                start_us=go_start,deadline_us=deadline),512)
            previous = observed
            native_end = time.monotonic()+BUDGET_US/1000000
            while self.proc.poll() is None:
                reason = self._signal(flag)
                if reason:
                    self._request_stop(reason); _fail()
                now = self._now(previous); previous = now
                if now >= deadline or time.monotonic() >= native_end:
                    self._request_stop('DEADLINE'); _fail('CATALOG_LATE_RESPONSE')
                time.sleep(WAIT)
            # Wait even when poll already reports exit: no payload read before reap.
            self.proc.wait(timeout=0)
            self._reaped = True
            if self._signal(flag):
                self._request_stop(self._signal(flag)); _fail()
            if self.proc.returncode != 0 or self._forced: _fail()
            result = _json(_read(self.root/'child-result.json',1024))
            _shape(result,'version session epoch code bytes sha256 received_us receipt_utc_ms closed_confirmed')
            if (result['version'] != VERSION or result['session'] != self.session or result['epoch'] != self.epoch
                    or result['code'] != 'OK' or result['closed_confirmed'] is not True
                    or not _int(result['bytes'],1) or result['bytes'] > 262144
                    or not _int(result['received_us']) or not _int(result['receipt_utc_ms'],1)
                    or type(result['sha256']) is not str): _fail()
            payload = _read(self.root/'catalog-response.bin',262144)
            if len(payload) != result['bytes'] or hashlib.sha256(payload).hexdigest() != result['sha256']: _fail()
            checked = self._now(previous)
            if not go_start <= result['received_us'] <= checked <= deadline: _fail('CATALOG_LATE_RESPONSE')
            evaluation = parse_catalog_receipt(payload,clock_epoch=self.epoch,received_us=result['received_us'],
                checked_us=checked,receipt_utc_ms=result['receipt_utc_ms'])
            # Final timestamp is AFTER all IPC decode/hash and parser A work.
            final = self._now(checked)
            evaluation = recheck_catalog_receipt(evaluation,clock_epoch=self.epoch,checked_us=final)
            # Include recheck validation itself before the final publication decision.
            final = self._now(final)
            if final > deadline: _fail('CATALOG_LATE_RESPONSE')
            if self._signal(flag):
                self._request_stop(self._signal(flag)); _fail()
            summary = self._summary(evaluation,final)
            return summary
        except CatalogReceiptError as error:
            failed = str(error) if str(error) in _A_CODES else 'CATALOG_PROCESS_FAILED'
        except CatalogProcessError as error:
            failed = str(error)
        except BaseException:
            failed = 'CATALOG_PROCESS_FAILED'
        finally:
            if failed is not None:
                try: self._request_stop(self.reason or 'ERROR')
                except BaseException: pass
                # Diagnosability without secrets: surface the child's exception
                # class and stage (never its message) for the operator.
                try:
                    diag = _json(_read(self.root/'child-error.json',256))
                    _shape(diag,'version stage error_class')
                    if (diag['version'] == VERSION
                            and type(diag['stage']) is str and diag['stage'] in _CHILD_STAGES
                            and type(diag['error_class']) is str and 1 <= len(diag['error_class']) <= 64):
                        _publish(self.root/'parent-diag.json',dict(version=VERSION,session=self.session,
                            error=failed,child_stage=diag['stage'],
                            child_error_class=diag['error_class']),512,staged=False)
                except BaseException: pass
            if not self.cleanup():
                self._retain()
                _fail('CATALOG_PROCESS_START_UNCONFIRMED' if self._start_unconfirmed else 'CATALOG_PROCESS_CLEANUP_UNCONFIRMED',self)
            if failed is None and summary is not None:
                last = self._now(summary['checked_us'])
                if last > self.deadline: _fail('CATALOG_LATE_RESPONSE',self)
                if self._signal(flag):
                    self._request_stop(self._signal(flag)); _fail(owner=self)
                summary['checked_us'] = last
        _fail(failed or 'CATALOG_PROCESS_FAILED',self)

    def _summary(self,evaluation,checked):
        receipt=evaluation.receipt
        return dict(version=VERSION,session=self.session,clock_epoch=self.epoch,
            endpoint=ENDPOINT,request_sha256=hashlib.sha256(REQUEST.encode()).hexdigest(),
            payload_sha256=receipt.payload_sha256,provenance='TEST_TRANSPORT_ONLY' if self._test_command else 'PUBLIC_SOCKET_RECEIPT',
            public_socket_observed=self._test_command is None,inner_provenance=receipt.provenance,
            forex_count=len(receipt.manifest.pairs),filtered_nonforex=receipt.manifest.filtered_nonforex,
            received_us=receipt.received_us,checked_us=checked,local_receipt_status=evaluation.status,
            child_reaped=self._reaped,child_closed=True,child_returncode=0,forced=False,
            source_ttl_verified=False,account_eligibility_verified=False,contract_900s_verified=False,
            provider_no_buy_verified=False,execution_allowed=False,purchase_gate=False,
            live_ready=False,windows_validated=False,calibrated=False,exposure='UNKNOWN',
            work_state='WAITING_FOR_VERIFIED_INPUT',price_status='UNAVAILABLE',votes_status='UNAVAILABLE',
            settlement_status='UNAVAILABLE')


def publish_summary(owner,summary,flag):
    # Signals captured during disk publication suppress stdout and success rc.
    if owner._signal(flag): _fail()
    now = owner._now(summary['checked_us'])
    if owner.deadline is None or now > owner.deadline: _fail('CATALOG_LATE_RESPONSE')
    _publish(owner.root/'acquisition-summary.json',summary,8192,staged=False)
    actual = _json(_read(owner.root/'acquisition-summary.json',8192))
    if (type(actual) is not dict or set(actual) != set(summary)
            or any(type(actual[k]) is not type(v) or actual[k] != v for k,v in summary.items())): _fail()
    if owner._signal(flag): _fail()
    if owner._now(now) > owner.deadline: _fail('CATALOG_LATE_RESPONSE')
    return actual
