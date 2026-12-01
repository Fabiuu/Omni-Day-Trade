"""
Convenção de sessões de forex (não horários oficiais de mercado/broker).

Quatro sessões com janelas locais convencionais, segunda a sexta no horário LOCAL de cada sessão:
- sydney: 07:00–16:00 Australia/Sydney
- tokyo:  09:00–18:00 Asia/Tokyo
- london: 08:00–17:00 Europe/London
- new_york: 08:00–17:00 America/New_York

Isto é contexto de convenção, NÃO garante disponibilidade de instrumentos na Deriv.
Feriados não são verificados. Disponibilidade de broker é desconhecida.
DST do Reino Unido/EUA e semanas de desfasamento funcionam via zoneinfo.
Não há regra genérica de "fim de semana UTC"; cada sessão usa seu próprio dia da semana local.
"""
from __future__ import annotations

import math
from datetime import datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


# Sessões em ordem estável: (nome, timezone_iana, hora_inicio_inclusive, hora_fim_exclusive)
_SESSIONS = (
    ("sydney", "Australia/Sydney", time(7, 0), time(16, 0)),
    ("tokyo", "Asia/Tokyo", time(9, 0), time(18, 0)),
    ("london", "Europe/London", time(8, 0), time(17, 0)),
    ("new_york", "America/New_York", time(8, 0), time(17, 0)),
)


def _validate_epoch(epoch) -> int | float | None:
    """Valida epoch. Retorna o valor original (int ou float finito) se válido, None caso contrário."""
    # Rejeita bool explicitamente (bool é subclass de int em Python)
    if isinstance(epoch, bool):
        return None
    # Rejeita não-numéricos
    if not isinstance(epoch, (int, float)):
        return None
    # Rejeita NaN e infinitos
    if isinstance(epoch, float) and not math.isfinite(epoch):
        return None
    # Rejeita inteiros oversized (fora do range representável por datetime)
    if isinstance(epoch, int) and (epoch < -2**63 or epoch > 2**63 - 1):
        return None
    return epoch


def _is_session_active(local_dt: datetime, start: time, end: time) -> bool:
    """Verifica se o datetime local está na janela da sessão (inclusive start, exclusive end)."""
    local_time = local_dt.time()
    return start <= local_time < end


def _is_weekday(local_dt: datetime) -> bool:
    """Verifica se é segunda a sexta (0=segunda, 4=sexta) no horário local."""
    return local_dt.weekday() <= 4


def forex_session_context(epoch) -> dict | None:
    """
    Retorna contexto de sessões de forex para o epoch UTC dado.

    Args:
        epoch: Timestamp Unix (segundos desde 1970-01-01 UTC). Aceita int ou float finito.

    Returns:
        None se entrada inválida ou dados de timezone indisponíveis.
        Caso contrário, dict com:
        - as_of_epoch: o epoch de entrada validado (int ou float finito)
        - active_sessions: tupla imutável de nomes de sessões ativas (ordem estável)
        - overlaps: tupla imutável de tuplas (sessao1, sessao2) para sobreposições ativas
        - london_new_york_overlap: bool indicando sobreposição Londres–Nova York
        - meta: dict com metadados explicativos
    """
    epoch_validated = _validate_epoch(epoch)
    if epoch_validated is None:
        return None

    # Converte epoch para UTC datetime
    try:
        utc_dt = datetime.fromtimestamp(epoch_validated, tz=ZoneInfo("UTC"))
    except (OverflowError, OSError, ValueError, ZoneInfoNotFoundError):
        return None

    active = []

    # Verifica cada sessão
    for name, tz_name, start, end in _SESSIONS:
        try:
            tz = ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            return None

        try:
            local_dt = utc_dt.astimezone(tz)
        except (OverflowError, OSError, ValueError):
            return None

        # Sessão só ativa segunda-sexta no horário LOCAL
        if _is_weekday(local_dt) and _is_session_active(local_dt, start, end):
            active.append(name)

    active_tuple = tuple(active)

    # Calcula sobreposições (pares ordenados pela ordem em _SESSIONS)
    overlaps = []
    session_order = {name: i for i, (name, _, _, _) in enumerate(_SESSIONS)}

    for i, name1 in enumerate(active):
        for name2 in active[i + 1:]:
            # Mantém ordem estável baseada na ordem das sessões
            if session_order[name1] < session_order[name2]:
                overlaps.append((name1, name2))
            else:
                overlaps.append((name2, name1))

    overlaps_tuple = tuple(overlaps)

    # Verifica especificamente sobreposição Londres–Nova York
    london_new_york_overlap = "london" in active and "new_york" in active

    return {
        "as_of_epoch": epoch_validated,
        "active_sessions": active_tuple,
        "overlaps": overlaps_tuple,
        "london_new_york_overlap": london_new_york_overlap,
        "meta": {
            "note": "Convenção de janelas locais; não horários oficiais de mercado/broker. "
                    "Feriados não verificados. Disponibilidade de broker desconhecida. "
                    "Não implica permissão para operar, sinal CALL/PUT, ou score de timing."
        },
    }
