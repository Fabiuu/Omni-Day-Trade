"""Provider explícito DEMO, sem scheduler: FF limita HTTP a uma tentativa/hora."""
import inspect
from engine.data.ff_calendar import FFCalendarRuntime
from engine.agents.forex_context_roles import _is_finite_number
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112


async def collect_context_role_inputs(symbol, *, calendar_runtime, broker_status, usd_context_provider, max_age_s, extra_symbols=None):
    # Opt-in Driver v15 (ensaios em sintetico 24/7): extra_symbols ADITIVO
    # aceita ativos como R_100 com os MESMOS controles (runtime FF real,
    # providers explicitos, max_age finito). Eventos FF/Tokei nao casam com
    # sintetico (gate vacuamente livre, documentado no runner); default None
    # mantem a allowlist forex exata de antes.
    # v22x36t (dry d21 edge 22:15 falhou com 'invalid demo forex symbol'
    # nos 22 pares fora do trio): a allowlist base passa a ser o universo
    # autorizado de 12/11 (25 pares, MESMA fonte do feed); extra_symbols
    # segue ADITIVO e disjunto do universo (sinteticos opt-in); simbolos
    # fora do universo sem opt-in seguem rejeitados.
    if not (extra_symbols is None or (type(extra_symbols) is frozenset
            and all(type(s) is str
                    and s not in FOREX_UNIVERSE_20261112
                    for s in extra_symbols))):
        raise ValueError('invalid demo forex symbol')
    if (type(symbol) is not str
            or (symbol not in FOREX_UNIVERSE_20261112
                and not (type(extra_symbols) is frozenset
                         and symbol in extra_symbols))):
        raise ValueError('invalid demo forex symbol')
    if not isinstance(calendar_runtime, FFCalendarRuntime):
        raise ValueError('FF calendar runtime required')
    if not callable(broker_status) or not callable(usd_context_provider):
        raise ValueError('explicit providers required')
    if not _is_finite_number(max_age_s) or max_age_s <= 0:
        raise ValueError('positive finite max_age_s required')
    try:
        await calendar_runtime.refresh_wait()
    except Exception:
        pass
    try:
        market = broker_status(symbol)
        market = await market if inspect.isawaitable(market) else market
    except Exception:
        market = None
    try:
        usd = usd_context_provider()
        usd = await usd if inspect.isawaitable(usd) else usd
    except Exception:
        usd = None
    return dict(events=calendar_runtime.get(), broker_market_open=market,
                usd_context=usd, max_age_s=max_age_s)
