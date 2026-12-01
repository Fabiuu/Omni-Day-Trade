"""Origens CORTADAS do Omni Day Trade (decisão registrada).

Nenhuma evidencia, contexto, memoria ou prompt pode carregar dado vindo
dessas ferramentas. O teste e textual e conservador: normaliza (minusculas,
so letras e digitos) e recusa qualquer ocorrencia, em qualquer campo.
"""
from __future__ import annotations
import json
import re

_FORBIDDEN = ("timesfm", "mirofish")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def is_forbidden_text(text) -> bool:
    n = _norm(str(text))
    return any(tok in n for tok in _FORBIDDEN)


def is_forbidden(obj) -> bool:
    """True se QUALQUER chave/valor aninhado citar uma origem cortada."""
    try:
        encoded = json.dumps(obj, ensure_ascii=False, default=str, sort_keys=True)
    except (TypeError, ValueError):
        return True  # nao serializavel: nunca entra
    return is_forbidden_text(encoded)
