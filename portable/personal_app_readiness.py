"""Pure caller-claim diagnostic, not release acceptance or permission.
No I/O, artifact verification, Windows observation, clock or runtime imports.
All PASS records are unverified assertions; global status is always BLOCKED.
"""
import json
import re

VERSION = 'PERSONAL_APP_RELEASE_READINESS_V1'
GATE_IDS = (
    'full_app_source', 'dependency_runtime_lock', 'windows_runtime_acceptance',
    'manual_lifecycle', 'resource_budget', 'backup_restore',
    'private_panel_access', 'display_receiver_wiring',
    'offline_operational_guards', 'package_inventory',
)
WINDOWS_REQUIRED_GATES = frozenset(GATE_IDS[2:8])
IDENTITY_KEYS = frozenset(('commit', 'tree', 'target_id'))
RECORD_KEYS = IDENTITY_KEYS | {'gate', 'profile', 'artifact_sha256', 'outcome', 'execution_platform'}
ROW_KEYS = frozenset(('gate', 'status', 'reason', 'artifact_sha256'))
FLAGS = dict(release_ready=False, install_allowed=False, build_allowed=False,
             deploy_allowed=False, execution_allowed=False, purchase_gate=False,
             actions_enabled=False, calibrated=False, read_only=True, display_only=True)
PAIRS = frozenset((
    ('UNKNOWN', 'NO_EVIDENCE'), ('UNKNOWN', 'REPORTED_UNKNOWN'),
    ('BLOCKED', 'WRONG_PRODUCT_SCOPE'), ('BLOCKED', 'IDENTITY_MISMATCH'),
    ('BLOCKED', 'WINDOWS_NOT_OBSERVED'), ('BLOCKED', 'REPORTED_FAILURE'),
    ('REPORTED_ONLY', 'UNVERIFIED_PASS_CLAIM'),
))
REPORT_KEYS = frozenset(('v', 'expected_identity', 'gates', 'status', 'reason', 'verification')) | FLAGS.keys()
HEX = {n: re.compile('[0-9a-f]{%d}' % n) for n in (40, 64)}
MAX_BYTES, MAX_DEPTH, MAX_NODES = 8192, 4, 512

class ReadinessError(ValueError):
    """Fixed code, never caller data."""

def _fail(code='INVALID_INPUT'):
    raise ReadinessError(code)

def _bounded(value):
    """Check exact types and key-inclusive budget BEFORE JSON encoding."""
    nodes = 0
    def visit(item, depth, parents):
        nonlocal nodes
        nodes += 1
        if nodes > MAX_NODES or depth > MAX_DEPTH:
            _fail('LIMIT_EXCEEDED')
        typ = type(item)
        if typ in (dict, list):
            if id(item) in parents:
                _fail()
            if len(item) > MAX_NODES:
                _fail('LIMIT_EXCEEDED')
            parents = parents | {id(item)}
            if typ is dict:
                for key, child in item.items():
                    if type(key) is not str:
                        _fail()
                    visit(key, depth + 1, parents)
                    visit(child, depth + 1, parents)
            else:
                for child in item:
                    visit(child, depth + 1, parents)
        elif typ is str:
            if len(item) > MAX_BYTES:
                _fail('LIMIT_EXCEEDED')
            try:
                if len(item.encode('utf8')) > MAX_BYTES:
                    _fail('LIMIT_EXCEEDED')
            except UnicodeError:
                _fail()
        elif typ not in (bool, type(None)):
            _fail()
    visit(value, 0, frozenset())
    size = 0
    for chunk in json.JSONEncoder(ensure_ascii=False, separators=(',', ':')).iterencode(value):
        size += len(chunk.encode('utf8'))
        if size > MAX_BYTES:
            _fail('LIMIT_EXCEEDED')

def _hex(value, size):
    return type(value) is str and HEX[size].fullmatch(value) is not None

def _identity(value):
    if type(value) is not dict or set(value) != IDENTITY_KEYS:
        _fail()
    if not all(_hex(value[k], 64 if k == 'target_id' else 40) for k in IDENTITY_KEYS):
        _fail()

def _choice(value, allowed):
    if type(value) is not str or value not in allowed:
        _fail()

def _classify(expected, record):
    if record is None:
        return 'UNKNOWN', 'NO_EVIDENCE', None
    reason = (
        'WRONG_PRODUCT_SCOPE' if record['profile'] == 'LEGACY_LIGHTWEIGHT_COLLECTOR' else
        'IDENTITY_MISMATCH' if any(record[k] != expected[k] for k in IDENTITY_KEYS) else
        'WINDOWS_NOT_OBSERVED' if record['gate'] in WINDOWS_REQUIRED_GATES and record['execution_platform'] != 'WINDOWS' else
        'REPORTED_FAILURE' if record['outcome'] == 'FAIL' else
        'REPORTED_UNKNOWN' if record['outcome'] == 'UNKNOWN' else
        'UNVERIFIED_PASS_CLAIM'
    )
    status = 'UNKNOWN' if reason == 'REPORTED_UNKNOWN' else 'REPORTED_ONLY' if reason == 'UNVERIFIED_PASS_CLAIM' else 'BLOCKED'
    return status, reason, record['artifact_sha256']

def assess_personal_app_release(expected_identity, evidence_records):
    """Classify bounded unverified claims. Never grants permission."""
    _bounded(dict(expected_identity=expected_identity, evidence_records=evidence_records))
    _identity(expected_identity)
    if type(evidence_records) is not list:
        _fail()
    if len(evidence_records) > 10:
        _fail('LIMIT_EXCEEDED')
    records = {}
    for row in evidence_records:
        if type(row) is not dict or set(row) != RECORD_KEYS:
            _fail()
        _choice(row['gate'], GATE_IDS)
        _choice(row['profile'], ('PERSONAL_FULL_APP', 'LEGACY_LIGHTWEIGHT_COLLECTOR'))
        _choice(row['outcome'], ('PASS', 'FAIL', 'UNKNOWN'))
        _choice(row['execution_platform'], ('WINDOWS', 'OFFLINE_STATIC'))
        _identity({k: row[k] for k in IDENTITY_KEYS})
        if not _hex(row['artifact_sha256'], 64) or row['gate'] in records:
            _fail()
        records[row['gate']] = row
    gates = []
    for gate in GATE_IDS:
        status, reason, digest = _classify(expected_identity, records.get(gate))
        gates.append(dict(gate=gate, status=status, reason=reason, artifact_sha256=digest))
    # All accepted values are immutable strings; no mutable input aliases remain.
    report = dict(v=VERSION, expected_identity=dict(expected_identity), gates=gates,
                  status='BLOCKED', reason='NO_INDEPENDENT_ACCEPTANCE',
                  verification='CALLER_ASSERTIONS_ONLY', **FLAGS)
    _bounded(report)
    return report

def validate_report_structure(report):
    """Structure/pairs only. Cannot establish a row's cause or assess equivalence.
    No source profile/platform/outcome or artifact is available here. A caller
    can invent a valid report. Never use this result as evidence or permission.
    """
    try:
        _bounded(report)
        if type(report) is not dict or set(report) != REPORT_KEYS:
            return False
        for key, value in dict(v=VERSION, status='BLOCKED', reason='NO_INDEPENDENT_ACCEPTANCE', verification='CALLER_ASSERTIONS_ONLY').items():
            if type(report[key]) is not str or report[key] != value:
                return False
        if any(report[key] is not value for key, value in FLAGS.items()):
            return False
        _identity(report['expected_identity'])
        rows = report['gates']
        if type(rows) is not list or len(rows) != len(GATE_IDS):
            return False
        for gate, row in zip(GATE_IDS, rows):
            if type(row) is not dict or set(row) != ROW_KEYS:
                return False
            if any(type(row[k]) is not str for k in ('gate', 'status', 'reason')):
                return False
            if row['gate'] != gate or (row['status'], row['reason']) not in PAIRS:
                return False
            if row['reason'] == 'NO_EVIDENCE':
                if row['artifact_sha256'] is not None:
                    return False
            elif not _hex(row['artifact_sha256'], 64):
                return False
        return True
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return False
