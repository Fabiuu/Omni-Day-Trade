"""Pure optional diagnostic roles: Tokei/Atlas — NEVER call/put. Default production untouched, no I/O."""

from engine.data.ff_calendar import high_impact_window
from engine.data.forex_sessions import forex_session_context
import math


def tokei_context(*, enabled, events, symbol, as_of_epoch, broker_market_open, before_min, after_min, extra_symbols=None):
    """High window explicit params fail closed/source unknown blocked, session labels NOT broker hours/no fixed new time blackout."""
    if not isinstance(enabled, bool):
        raise ValueError("enabled deve ser bool")

    if not enabled:
        return {
            "agent": "entry_timer",
            "role": "guard",
            "enabled": False,
            "block_new_entries": False,
            "reason_code": "disabled",
            "direction": None,
            "calibrated": False,
        }

    if broker_market_open is not None and type(broker_market_open) is not bool:
        return {
            "agent": "entry_timer",
            "role": "guard",
            "enabled": True,
            "block_new_entries": True,
            "reason_code": "inconclusive",
            "direction": None,
            "calibrated": False,
            "rationale": "broker_market_open inválido: deve ser True, False ou None",
        }

    if broker_market_open is False:
        return {
            "agent": "entry_timer",
            "role": "guard",
            "enabled": True,
            "block_new_entries": True,
            "reason_code": "market_closed",
            "direction": None,
            "calibrated": False,
            "rationale": "Mercado fechado pelo broker",
        }

    if broker_market_open is None:
        return {
            "agent": "entry_timer",
            "role": "guard",
            "enabled": True,
            "block_new_entries": True,
            "reason_code": "broker_unknown",
            "direction": None,
            "calibrated": False,
            "rationale": "Estado do mercado desconhecido pelo broker",
        }

    session = forex_session_context(as_of_epoch)
    # Cached events remain diagnostic data, never a current safety clearance.
    stale = isinstance(events,list) and any(isinstance(e,dict) and e.get('source')=='stale_cache' for e in events)
    # Opt-in Driver v15 (sintetico 24/7): indice sintetico NAO tem moedas —
    # a janela de noticias de alto impacto nao tem jurisdicao sobre ele. Com o
    # opt-in (e so com ele), a abstencao por calendario e "sem exposicao";
    # TODOS os demais gates (broker aberto/desconhecido, cache stale, sessao)
    # seguem identicos. Default None: comportamento forex byte-intacto.
    synthetic = (type(extra_symbols) is frozenset and type(symbol) is str
                 and symbol in extra_symbols and not symbol.startswith('frx'))
    if stale:
        window = None
    elif synthetic:
        window = {"abstain": False, "matching_events": []}
    else:
        window = high_impact_window(events, symbol, as_of_epoch, before_min=before_min, after_min=after_min)

    if window is None:
        return {
            "agent": "entry_timer",
            "role": "guard",
            "enabled": True,
            "block_new_entries": True,
            "reason_code": "calendar_unknown",
            "direction": None,
            "calibrated": False,
            "rationale": "Calendário indisponível ou inválido para validação",
            "session_labels": session.get("active_sessions", ()) if session else (),
            "matching_event_count": 0,
        }

    if window.get("abstain") is True:
        matching_events = window.get("matching_events", [])
        matching_count = len(matching_events)
        # v22x36d (decisão registrada): fim previsto do bloqueio = maior fim de
        # janela entre os eventos que casam; o painel mostra 'volta em X
        # min' a partir dele (None = painel mostra so o motivo).
        fins = [int(e.get('epoch')) + int(after_min) * 60
                for e in matching_events
                if isinstance(e, dict) and isinstance(e.get('epoch'), (int, float))]
        return {
            "agent": "entry_timer",
            "role": "guard",
            "enabled": True,
            "block_new_entries": True,
            "reason_code": "high_impact_news",
            "direction": None,
            "calibrated": False,
            "rationale": f"Janela de alto impacto ativa: {matching_count} evento(s) na janela",
            "session_labels": session.get("active_sessions", ()) if session else (),
            "matching_event_count": matching_count,
            "until_epoch": max(fins) if fins else None,
        }

    matching_count = len(window.get("matching_events", []))
    session_labels = session.get("active_sessions", ()) if session else ()
    session_str = "/".join(session_labels) if session_labels else "desconhecida"
    return {
        "agent": "entry_timer",
        "role": "guard",
        "enabled": True,
        "block_new_entries": False,
        "reason_code": "clear",
        "direction": None,
        "calibrated": False,
        "rationale": f"Sem bloqueios: {matching_count} evento(s) na janela, sessão {session_str}",
        "session_labels": session_labels,
        "matching_event_count": matching_count,
    }


def _is_finite_number(value) -> bool:
    """Return True if value is a finite int/float (not bool), without raising OverflowError."""
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_symbol(symbol: str) -> tuple[str, str] | None:
    """Validate frx symbol format and return (base, quote) currencies.
    Returns None if invalid.
    Strict ASCII A-Z only.
    """
    if not isinstance(symbol, str):
        return None
    if not symbol.startswith("frx"):
        return None
    if len(symbol) != 9:
        return None
    base = symbol[3:6]
    quote = symbol[6:9]
    # Strict ASCII A-Z check
    if not all('A' <= ch <= 'Z' for ch in base):
        return None
    if not all('A' <= ch <= 'Z' for ch in quote):
        return None
    if base == quote:
        return None
    return base, quote


def _validate_usd_context(usd_context, as_of_epoch, max_age_s) -> dict | None:
    """Validate USD context dict. Returns validated context or None if invalid/stale."""
    if not isinstance(usd_context, dict):
        return None

    # Check required keys
    required_keys = ("available", "label", "return", "as_of_epoch", "previous_epoch")
    for key in required_keys:
        if key not in usd_context:
            return None

    available = usd_context["available"]
    label = usd_context["label"]
    usd_return = usd_context["return"]
    usd_as_of = usd_context["as_of_epoch"]
    usd_previous = usd_context["previous_epoch"]

    # available must be True
    if available is not True:
        return None

    # label must be non-empty string
    if not isinstance(label, str) or not label:
        return None

    # return must be finite number > -1
    if not _is_finite_number(usd_return) or usd_return <= -1:
        return None

    # as_of_epoch and previous_epoch must be finite non-bool numbers
    if not _is_finite_number(usd_as_of) or not _is_finite_number(usd_previous):
        return None

    # Validate caller as_of_epoch and max_age_s BEFORE comparing with source epoch
    # Invalid => neutral not raise
    if not _is_finite_number(as_of_epoch) or as_of_epoch < 0:
        return None

    # max_age_s must be finite > 0
    if not _is_finite_number(max_age_s) or max_age_s <= 0:
        return None

    # 0 <= previous < current <= caller as_of_epoch
    if not (0 <= usd_previous < usd_as_of <= as_of_epoch):
        return None

    # age check
    age = as_of_epoch - usd_as_of
    if age > max_age_s:
        return None

    return usd_context


def _validate_currency_context(currency_context, as_of_epoch, max_age_s) -> dict | None:
    """Valida o contexto de forca por moeda (currency_strength.py).
    Retorna o contexto validado ou None (invalido/obsoleto)."""
    if not isinstance(currency_context, dict):
        return None
    required = ("available", "strengths", "as_of_epoch", "previous_epoch")
    for key in required:
        if key not in currency_context:
            return None
    if currency_context["available"] is not True:
        return None
    strengths = currency_context["strengths"]
    if not isinstance(strengths, dict) or not strengths:
        return None
    for ccy, val in strengths.items():
        if type(ccy) is not str or len(ccy) != 3 or not _is_finite_number(val):
            return None
    as_of = currency_context["as_of_epoch"]
    prev = currency_context["previous_epoch"]
    if not _is_finite_number(as_of) or not _is_finite_number(prev):
        return None
    if not _is_finite_number(as_of_epoch) or as_of_epoch < 0:
        return None
    if not _is_finite_number(max_age_s) or max_age_s <= 0:
        return None
    if not (0 <= prev < as_of <= as_of_epoch):
        return None
    if as_of_epoch - as_of > max_age_s:
        return None
    return currency_context


def atlas_context(*, enabled, usd_context, symbol, proposed_direction, confidence, max_adjustment, as_of_epoch, max_age_s, currency_context=None, indices_context=None, indices_peso=None):
    """USD proxy confidence adjustment explicit bounded parameter NOT calibrated, no own vote.
    Kwarg ADITIVO currency_context (v22x36f item 7, decisão registrada):
    forca por moeda dos 25 pares para pares SEM USD; default None =
    comportamento legado byte-identico.
    Kwargs ADITIVOS indices_context/indices_peso (v22x36f, assistente
    14:11): {'score': [-1,1]} risk-on/off dos indices Stooq SOMADO ao
    ajuste USD com peso aprendido baixo (default None = 0.15 neutro),
    SEMPRE clampado junto dentro de max_adjustment (teto 0.05
    inalterado); so no caminho com USD no par; default None = legado
    byte-identico."""
    # Validate enabled - strict bool
    if type(enabled) is not bool:
        raise ValueError("enabled deve ser bool estrito")

    # Validate confidence - finite real in [0,1], excluding bool and overflow
    if not _is_finite_number(confidence) or not (0 <= confidence <= 1):
        raise ValueError("confidence deve ser número real finito em [0,1]")

    # Validate max_adjustment - finite in [0, 0.05], excluding bool and overflow
    if not _is_finite_number(max_adjustment) or not (0 <= max_adjustment <= 0.05):
        raise ValueError("max_adjustment deve ser número real finito em [0, 0.05]")

    # Disabled returns unchanged confidence, adjustment 0, reason disabled, without using USD
    if not enabled:
        return {
            "agent": "analyst_context_score",
            "role": "confidence_modifier",
            "enabled": enabled,
            "direction": None,
            "calibrated": False,
            "confidence": confidence,
            "adjustment": 0.0,
            "requested_adjustment": 0.0,
            "reason": "disabled",
            "available": False,
            "rationale": "Proxy USD não-oficial e não calibrado; atlas_context desativado",
            "proposed_direction": proposed_direction,
            "adjusted_confidence": confidence,
        }

    # Validate symbol - strict frx followed by six uppercase ASCII letters, distinct currencies
    symbol_validated = _validate_symbol(symbol)
    if symbol_validated is None:
        return {
            "agent": "analyst_context_score",
            "role": "confidence_modifier",
            "enabled": enabled,
            "direction": None,
            "calibrated": False,
            "confidence": confidence,
            "adjustment": 0.0,
            "requested_adjustment": 0.0,
            "reason": "invalid_symbol",
            "available": False,
            "rationale": "Proxy USD não-oficial e não calibrado; símbolo inválido",
            "proposed_direction": proposed_direction,
            "adjusted_confidence": confidence,
        }

    base_ccy, quote_ccy = symbol_validated

    # Non-USD EURGBP/EURJPY and synthetic R_100 return unchanged confidence adjustment 0
    # Never derive indirect USD effect
    # v22x36f item 7 (decisão registrada): com currency_context valido o par
    # sem USD passa a ajustar pela forca por moeda (base vs quote),
    # mesmo teto max_adjustment; sem ele o legado segue inalterado.
    if (base_ccy != "USD" and quote_ccy != "USD") or symbol.startswith("R_"):
        validated_ccy = _validate_currency_context(
            currency_context, as_of_epoch, max_age_s)
        if (validated_ccy is not None
                and proposed_direction in ("CALL", "PUT")
                and base_ccy in validated_ccy["strengths"]
                and quote_ccy in validated_ccy["strengths"]):
            diff = (validated_ccy["strengths"][base_ccy]
                    - validated_ccy["strengths"][quote_ccy])
            if diff == 0:
                requested_adjustment = 0.0
                reason = "currency_flat"
            else:
                aligned = "CALL" if diff > 0 else "PUT"
                if proposed_direction == aligned:
                    requested_adjustment = max_adjustment
                    reason = "currency_aligned"
                else:
                    requested_adjustment = -max_adjustment
                    reason = "currency_opposed"
            adjusted_confidence = max(0.0, min(1.0, confidence + requested_adjustment))
            return {
                "agent": "analyst_context_score",
                "role": "confidence_modifier",
                "enabled": enabled,
                "direction": None,
                "calibrated": False,
                "confidence": confidence,
                "adjustment": adjusted_confidence - confidence,
                "requested_adjustment": requested_adjustment,
                "reason": reason,
                "available": True,
                "rationale": "Forca por moeda nao-oficial e nao calibrada; %s" % reason,
                "proposed_direction": proposed_direction,
                "adjusted_confidence": adjusted_confidence,
            }
        return {
            "agent": "analyst_context_score",
            "role": "confidence_modifier",
            "enabled": enabled,
            "direction": None,
            "calibrated": False,
            "confidence": confidence,
            "adjustment": 0.0,
            "requested_adjustment": 0.0,
            "reason": "usd_not_in_pair",
            "available": False,
            "rationale": "Proxy USD não-oficial e não calibrado; par sem USD",
            "proposed_direction": proposed_direction,
            "adjusted_confidence": confidence,
        }

    # Validate proposed_direction - only CALL or PUT accepted, else neutral
    if proposed_direction not in ("CALL", "PUT"):
        return {
            "agent": "analyst_context_score",
            "role": "confidence_modifier",
            "enabled": enabled,
            "direction": None,
            "calibrated": False,
            "confidence": confidence,
            "adjustment": 0.0,
            "requested_adjustment": 0.0,
            "reason": "invalid_direction",
            "available": False,
            "rationale": "Proxy USD não-oficial e não calibrado; direção proposta inválida",
            "proposed_direction": proposed_direction,
            "adjusted_confidence": confidence,
        }

    # Validate USD context
    validated_usd = _validate_usd_context(usd_context, as_of_epoch, max_age_s)
    if validated_usd is None:
        return {
            "agent": "analyst_context_score",
            "role": "confidence_modifier",
            "enabled": enabled,
            "direction": None,
            "calibrated": False,
            "confidence": confidence,
            "adjustment": 0.0,
            "requested_adjustment": 0.0,
            "reason": "usd_unavailable",
            "available": False,
            "rationale": "Proxy USD não-oficial e não calibrado; contexto USD indisponível/obsoleto",
            "proposed_direction": proposed_direction,
            "adjusted_confidence": confidence,
        }

    usd_return = validated_usd["return"]

    # Determine alignment with NEGATIVE USD return REVERSING aligned_direction
    # USD base (frxUSDJPY): positive USD return = USD strengthening = CALL aligns
    # USD quote (frxEURUSD): positive USD return = USD weakening = PUT aligns
    # NEGATIVE USD return REVERSES: positive USD base -> CALL, negative USD base -> PUT
    # positive USD quote -> PUT, negative USD quote -> CALL
    if base_ccy == "USD":
        # USD is base: positive return = USD strengthening = CALL aligns
        # NEGATIVE return reverses: USD weakening = PUT aligns
        aligned_direction = "CALL" if usd_return > 0 else "PUT"
    else:
        # USD is quote: positive return = USD weakening = PUT aligns
        # NEGATIVE return reverses: USD strengthening = CALL aligns
        aligned_direction = "PUT" if usd_return > 0 else "CALL"

    # Zero return = neutral
    if usd_return == 0:
        requested_adjustment = 0.0
        reason = "usd_flat"
    elif proposed_direction == aligned_direction:
        requested_adjustment = max_adjustment
        reason = "aligned"
    else:
        requested_adjustment = -max_adjustment
        reason = "opposed"

    # v22x36f (assistente): indices globais (risk-on/off Stooq)
    # SOMADOS ao ajuste USD com peso aprendido baixo; o total segue
    # clampado em [-max_adjustment, +max_adjustment] (teto 0.05
    # inalterado, NUNCA afrouxa). score>0 = risk-on = dolar fraco:
    # par com USD na base alinha PUT, USD na ponta alinha CALL.
    indices_ajuste = 0.0
    if type(indices_context) is dict:
        score = indices_context.get('score')
        if (type(score) in (int, float) and not isinstance(score, bool)
                and math.isfinite(score) and -1.0 <= score <= 1.0
                and score != 0):
            if (type(indices_peso) not in (int, float)
                    or isinstance(indices_peso, bool)
                    or not math.isfinite(indices_peso)
                    or not 0.0 <= indices_peso <= 0.3):
                indices_peso = 0.15
            if base_ccy == 'USD':
                indices_dir = 'PUT' if score > 0 else 'CALL'
            else:
                indices_dir = 'CALL' if score > 0 else 'PUT'
            mag = abs(float(score)) * float(indices_peso) * max_adjustment
            indices_ajuste = (mag if proposed_direction == indices_dir
                              else -mag)
            if abs(indices_ajuste) >= abs(requested_adjustment):
                reason = ('indices_aligned' if indices_ajuste > 0
                          else 'indices_opposed')
    total = max(-max_adjustment,
                min(max_adjustment, requested_adjustment + indices_ajuste))
    requested_adjustment = total

    # Adjust confidence and clamp to [0, 1]
    adjusted_confidence = confidence + requested_adjustment
    adjusted_confidence = max(0.0, min(1.0, adjusted_confidence))
    actual_adjustment = adjusted_confidence - confidence

    # Available is True since we have valid USD context
    available = True
    rationale = f"Proxy USD não-oficial e não calibrado; {reason}"

    return {
        "agent": "analyst_context_score",
        "role": "confidence_modifier",
        "enabled": enabled,
        "direction": None,
        "calibrated": False,
        "confidence": adjusted_confidence,
        "adjustment": actual_adjustment,
        "requested_adjustment": requested_adjustment,
        "reason": reason,
        "available": available,
        "rationale": rationale,
        "proposed_direction": proposed_direction,
        "adjusted_confidence": adjusted_confidence,
    }

