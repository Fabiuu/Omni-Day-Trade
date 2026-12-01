"""Read a bounded halt reason code only, never free-form exception details."""
import json
import re
from pathlib import Path
from engine.ops.linkguard import is_link


def halt_reason(work_root):
    path = Path(work_root) / 'HALT_SISTEMA'
    try:
        if any(is_link(p) for p in (path, *path.parents)) or not path.is_file():
            return None
        with path.open('rb') as fh:
            raw = fh.read(8193)
        if len(raw) > 8192:
            return None
        obj = json.loads(raw)
        code = obj.get('motivo') if type(obj) is dict else None
        return code if type(code) is str and re.fullmatch(r'[a-z_]{1,80}', code) else None
    except (OSError, ValueError):
        return None
