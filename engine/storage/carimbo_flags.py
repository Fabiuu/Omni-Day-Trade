"""(a) Carimbo das flags ativas para o cycle-log. PURO: monta o dict que o
runner anexa ao registro do ciclo (wiring na F4, com diff ao dono). Le o
mesmo ambiente de engine.storage.flags_episodio (default LIGADA; valor
invalido recusa, fail-closed)."""
from __future__ import annotations

from typing import Dict, Mapping

from engine.storage.flags_episodio import (
    FLAG_PATTERN, FLAGS_DEFAULT_DESLIGADA, FLAGS_VALIDAS)

_VERDADE = ('true', '1', 'yes', 'on')
_FALSO = ('false', '0', 'no', 'off')


def carimbo_flags(env: Mapping[str, str]) -> Dict[str, bool]:
    flags = {f: f not in FLAGS_DEFAULT_DESLIGADA for f in FLAGS_VALIDAS}
    for k, v in env.items():
        if not FLAG_PATTERN.match(k):
            continue
        if k not in FLAGS_VALIDAS:
            raise ValueError('flag_desconhecida_' + k)
        s = str(v).lower()
        if s in _VERDADE:
            flags[k] = True
        elif s in _FALSO:
            flags[k] = False
        else:
            raise ValueError('flag_invalida_' + k)
    return dict(sorted(flags.items()))
