"""Read bounded HALT diagnostics, never free-form exception details."""
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from engine.ops.linkguard import is_link


_RULE_UNITS = {
    'pares_bloqueados_limite': 'pares',
    'par_bloqueado_2x_dia': 'bloqueios_no_dia',
    'rate_limited': 'quedas_na_janela',
    'stake_divergente': 'recusas_consecutivas',
}


_DETAIL_FILE = 'HALT_SISTEMA.medicao.json'


def _signature(raw, stat):
    return [hashlib.sha256(raw).hexdigest(), stat.st_ino, stat.st_mtime_ns]


def _read_measurement(root, signature):
    path = root / _DETAIL_FILE
    if is_link(path) or not path.is_file():
        return None
    with path.open('rb') as fh:
        raw = fh.read(2049)
    if len(raw) > 2048:
        return None
    doc = json.loads(raw)
    if type(doc) is dict and doc.get('sentinela') == signature:
        return doc
    return None


def write_halt_measurement(path, sentinel_text, measurement, *, rule=None):
    """Separate best-effort detail, bound to the exact durable sentinel."""
    from engine.ops.durable_json import OwnerLease, StatusOwnerBusy

    raw = sentinel_text.encode('utf-8')
    with path.open('rb') as fh:
        if fh.read(len(raw) + 1) != raw:
            return
        signature = _signature(raw, os.fstat(fh.fileno()))
    doc = {'sentinela': signature, 'medicao': measurement, 'regra': rule}
    destination = path.with_name(_DETAIL_FILE)
    data = json.dumps(doc, sort_keys=True).encode('utf-8')
    # One OS lock attempt; no shared writer, local queue, fsync or retry.
    # POSIX uses LOCK_NB and Windows uses one LK_NBLCK attempt.
    try:
        with OwnerLease(destination):
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fh:
                    tmp = Path(fh.name)
                    fh.write(data)
                os.replace(tmp, destination)
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
    except StatusOwnerBusy:
        return  # Missing telemetry is preferable to waiting on a HALT path.


def halt_diagnostics(work_root, *, demo_details=True):
    path = Path(work_root) / 'HALT_SISTEMA'
    try:
        if any(is_link(p) for p in (path, *path.parents)) or not path.is_file():
            return None, None
        with path.open('rb') as fh:
            raw = fh.read(8193)
            signature = _signature(raw, os.fstat(fh.fileno())) if demo_details else None
        if len(raw) > 8192:
            return None, None
        obj = json.loads(raw)
    except (OSError, ValueError):
        return None, None
    code = obj.get('motivo') if type(obj) is dict else None
    detail = None
    if demo_details:
        try:
            doc = _read_measurement(path.parent, signature)
        except (OSError, ValueError, RecursionError):
            doc = None
        if doc is not None:
            if code == 'stake divergente: confira a engrenagem' and doc.get('regra') == 'stake_divergente':
                code = 'stake_divergente'
            detail = doc.get('medicao')
    if type(code) is not str or ((not demo_details or code not in _RULE_UNITS)
                                 and re.fullmatch(r'[a-z_]{1,80}', code) is None):
        return None, None
    unit = _RULE_UNITS.get(code)
    if unit is None or type(detail) is not dict or detail.get('unidade') != unit:
        return code, None
    clean = {'unidade': unit}
    for key in ('valor', 'limite'):
        value = detail.get(key)
        if type(value) is int and 0 <= value <= 1000000:
            clean[key] = value
    return code, clean if len(clean) > 1 else None


def halt_reason(work_root):
    return halt_diagnostics(work_root, demo_details=False)[0]
