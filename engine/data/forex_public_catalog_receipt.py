"""Pure OFFLINE_TEST_BYTES receipt. No transport, source freshness or account authority.
Recheck chains caller clock facts; it is not an antitamper or persistence protocol.
Non-forex rows are classified only by market:string, not validated against all S8 fields.
"""
from dataclasses import dataclass, field
import hashlib
import json
import re

from engine.data.forex_universe_contract import (
    ForexUniverseError, ForexUniverseManifest, build_forex_universe_manifest,
)

VERSION = 'PERSONAL_FOREX_PUBLIC_CATALOG_RECEIPT_V1'
SCHEMA_PIN = '707875a0224442198f769e63ec1787f589450dfd'
REQUEST_SHA256 = '72cc70c556e48f1cea442bc411d47337257167463b004ab5e9867b550f06bf6c'
RESPONSE_SHA256 = '91367694bbcad7af20088ce3a6463d4bfaf7b2bd6aba12df78a5ba95ee20e49f'
MAX_BYTES, MAX_DEPTH, MAX_NODES = 262144, 8, 20000
TTL_US = 60000000
WITHIN_WINDOW = 'WITHIN_LOCAL_RECEIPT_WINDOW'
STALE = 'CATALOG_STALE'


class CatalogReceiptError(ValueError):
    pass


def _fail(code):
    raise CatalogReceiptError(code)


def _integer(value, minimum=0):
    return type(value) is int and minimum <= value <= 2**53


def _epoch(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{32}', value) is not None


def _precheck_depth(text):
    depth = 0
    inside = escaped = False
    for char in text:
        if inside:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                inside = False
        elif char == '"':
            inside = True
        elif char in '[{':
            depth += 1
            if depth > MAX_DEPTH:
                _fail('CATALOG_BOUNDS')
        elif char in ']}':
            depth -= 1
    # Syntax/balance/escaping are validated by the JSON decoder, not this scan.


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _fail('CATALOG_INVALID_JSON')
        result[key] = value
    return result


def _constant(_value):
    _fail('CATALOG_INVALID_JSON')


def _bounded(value):
    stack = [value]
    count = 0
    while stack:
        item = stack.pop()
        count += 1
        if count > MAX_NODES:
            _fail('CATALOG_BOUNDS')
        kind = type(item)
        if kind is dict:
            for key, child in item.items():
                stack.extend((key, child))
        elif kind is list:
            stack.extend(item)
        elif kind is str:
            # Reject unpaired surrogate escapes, even if JSON decoder accepts them.
            try:
                item.encode('utf-8')
            except UnicodeError:
                _fail('CATALOG_INVALID_JSON')
        elif kind is int:
            if not -2**53 <= item <= 2**53:
                _fail('CATALOG_INVALID_JSON')
        elif kind is float:
            if item != item or item in (float('inf'), float('-inf')):
                _fail('CATALOG_INVALID_JSON')
        elif kind not in (bool, type(None)):
            _fail('CATALOG_INVALID_JSON')


@dataclass(frozen=True)
class CatalogReceipt:
    manifest: ForexUniverseManifest
    clock_epoch: str
    received_us: int
    receipt_utc_ms: int
    payload_sha256: str
    version: str = field(default=VERSION, init=False)
    schema_pin: str = field(default=SCHEMA_PIN, init=False)
    provenance: str = field(default='OFFLINE_TEST_BYTES', init=False)
    source_ttl_verified: bool = field(default=False, init=False)
    account_eligibility_verified: bool = field(default=False, init=False)
    contract_900s_verified: bool = field(default=False, init=False)
    execution_allowed: bool = field(default=False, init=False)
    purchase_gate: bool = field(default=False, init=False)
    live_ready: bool = field(default=False, init=False)
    windows_validated: bool = field(default=False, init=False)
    calibrated: bool = field(default=False, init=False)
    exposure: str = field(default='UNKNOWN', init=False)
    work_state: str = field(default='WAITING_FOR_VERIFIED_INPUT', init=False)
    price_status: str = field(default='UNAVAILABLE', init=False)
    votes_status: str = field(default='UNAVAILABLE', init=False)
    settlement_status: str = field(default='UNAVAILABLE', init=False)


@dataclass(frozen=True)
class CatalogEvaluation:
    receipt: CatalogReceipt
    checked_us: int
    status: str

    @property
    def usable_pairs(self):
        """Informational only, never trade eligibility; stale data stays historical."""
        return self.receipt.manifest.pairs if self.status == WITHIN_WINDOW else ()


def parse_catalog_receipt(raw_bytes, *, clock_epoch, received_us, checked_us, receipt_utc_ms):
    """Constructs offline provenance only. Context is caller evidence, not trusted auth.
    Empty/unsupported profiles fail closed; no partial manifest escapes on errors.
    """
    if (not _epoch(clock_epoch) or not _integer(received_us)
            or not _integer(checked_us) or checked_us < received_us
            or not _integer(receipt_utc_ms, 1)):
        _fail('CATALOG_CLOCK_INVALID')
    if type(raw_bytes) is not bytes:
        _fail('CATALOG_INVALID_BYTES')
    if not 1 <= len(raw_bytes) <= MAX_BYTES:
        _fail('CATALOG_BOUNDS')
    try:
        text = raw_bytes.decode('utf-8', errors='strict')
    except UnicodeError:
        _fail('CATALOG_INVALID_BYTES')
    _precheck_depth(text)
    try:
        envelope = json.loads(text, object_pairs_hook=_object, parse_constant=_constant)
    except CatalogReceiptError:
        raise
    except (ValueError, RecursionError):
        _fail('CATALOG_INVALID_JSON')
    _bounded(envelope)
    if (type(envelope) is not dict
            or set(envelope) != {'active_symbols', 'echo_req', 'msg_type', 'req_id'}
            or envelope['msg_type'] != 'active_symbols'
            or type(envelope['msg_type']) is not str
            or type(envelope['req_id']) is not int or envelope['req_id'] != 1):
        _fail('CATALOG_ENVELOPE_MISMATCH')
    echo = envelope['echo_req']
    if (type(echo) is not dict or set(echo) != {'active_symbols', 'req_id'}
            or type(echo['active_symbols']) is not str or echo['active_symbols'] != 'full'
            or type(echo['req_id']) is not int or echo['req_id'] != 1
            or type(envelope['active_symbols']) is not list):
        _fail('CATALOG_ENVELOPE_MISMATCH')
    try:
        manifest = build_forex_universe_manifest(envelope['active_symbols'],
            receipt_utc_s=receipt_utc_ms / 1000, received_mono=received_us / 1000000,
            checked_mono=checked_us / 1000000)
    except ForexUniverseError:
        _fail('CATALOG_PROFILE_UNSUPPORTED')
    if not manifest.pairs:
        _fail('CATALOG_EMPTY')
    receipt = CatalogReceipt(manifest, clock_epoch, received_us, receipt_utc_ms,
        hashlib.sha256(raw_bytes).hexdigest())
    return CatalogEvaluation(receipt, checked_us,
        WITHIN_WINDOW if checked_us - received_us <= TTL_US else STALE)


def recheck_catalog_receipt(previous, *, clock_epoch, checked_us):
    """Requires the prior evaluation, carrying its checked_us high-water forward.
    Callers must preserve that chain. Reusing an older evaluation or forging a
    dataclass is outside this API's evidence guarantees; no antitamper claim.
    """
    if (type(previous) is not CatalogEvaluation or type(previous.receipt) is not CatalogReceipt
            or not _integer(previous.checked_us) or not _integer(previous.receipt.received_us)
            or previous.checked_us < previous.receipt.received_us
            or previous.status != (WITHIN_WINDOW if previous.checked_us - previous.receipt.received_us <= TTL_US else STALE)):
        _fail('CATALOG_CLOCK_INVALID')
    if not _epoch(clock_epoch) or clock_epoch != previous.receipt.clock_epoch:
        _fail('CATALOG_EPOCH_MISMATCH')
    if not _integer(checked_us) or checked_us < previous.checked_us:
        _fail('CATALOG_CLOCK_INVALID')
    return CatalogEvaluation(previous.receipt, checked_us,
        WITHIN_WINDOW if checked_us - previous.receipt.received_us <= TTL_US else STALE)
