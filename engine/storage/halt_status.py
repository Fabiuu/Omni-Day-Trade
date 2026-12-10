"""Read bounded HALT diagnostics, never free-form exception details."""
import json
import re
from pathlib import Path
from engine.ops.linkguard import is_link


_RULE_UNITS = {
    'pares_bloqueados_limite': 'pares',
    'par_bloqueado_2x_dia': 'bloqueios_no_dia',
    'rate_limited': 'quedas_na_janela',
    'stake_divergente': 'recusas_consecutivas',
}


def halt_diagnostics(work_root, *, demo_details=True):
    path = Path(work_root) / 'HALT_SISTEMA'
    try:
        if any(is_link(p) for p in (path, *path.parents)) or not path.is_file():
            return None, None
        with path.open('rb') as fh:
            raw = fh.read(8193)
        if len(raw) > 8192:
            return None, None
        obj = json.loads(raw)
        code = obj.get('motivo') if type(obj) is dict else None
        if demo_details and code == 'stake divergente: confira a engrenagem' and obj.get('regra') == 'stake_divergente':
            code = 'stake_divergente'
        if type(code) is not str or ((not demo_details or code not in _RULE_UNITS)
                                     and re.fullmatch(r'[a-z_]{1,80}', code) is None):
            return None, None
        if not demo_details:
            return code, None
        detail = obj.get('medicao')
        unit = _RULE_UNITS.get(code)
        if unit is None or type(detail) is not dict or detail.get('unidade') != unit:
            return code, None
        clean = {'unidade': unit}
        for key in ('valor', 'limite'):
            value = detail.get(key)
            if type(value) is int and 0 <= value <= 1000000:
                clean[key] = value
        return code, clean if len(clean) > 1 else None
    except (OSError, ValueError):
        return None, None


def halt_reason(work_root):
    return halt_diagnostics(work_root, demo_details=False)[0]
