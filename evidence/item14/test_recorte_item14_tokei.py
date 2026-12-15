from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from engine.agents.forex_context_roles import tokei_context
from engine.data.ff_calendar import FF_CALENDAR_URL
from test_recorte_item14 import play, signal


@pytest.mark.asyncio
@pytest.mark.parametrize(('sessao','offset','broker','currency','expected'), [
    ('fim-antes', -1, True, 'JPY', 'clear'),
    ('fim-exato', 0, True, 'JPY', 'clear'),
    ('broker-fechado', 0, False, 'JPY', 'market_closed'),
    ('noticia-relevante', -1, True, 'USD', 'high_impact_news'),
    ('noticia-mais-fechamento', 0, False, 'USD', 'market_closed'),
    ('calendario-ausente', -1, True, None, 'calendar_unknown'),
])
async def test_sombra_e_tokei_em_fim_de_sessao(sessao, offset, broker, currency, expected):
    # Fim convencional de New York; broker_open é uma entrada independente.
    cutoff = datetime(2026, 11, 19, 17, 0, tzinfo=ZoneInfo('America/New_York')).timestamp()
    now = cutoff + offset
    events = None if currency is None else [dict(title='CPI fixture', currency=currency,
        impact='High', forecast='2', previous='1', sourceURL=FF_CALENDAR_URL,
        source='forex_factory', epoch=now+60)]
    verdict = tokei_context(enabled=True, events=events, symbol='frxEURUSD',
        as_of_epoch=now, broker_market_open=broker, before_min=15, after_min=30)
    assert verdict['reason_code'] == expected, sessao
    if broker and events is not None:
        assert ('new_york' in verdict['session_labels']) is (offset < 0)
    for regime in ('sideways','trend'):
        # Explicit composition of the real guard and 3B engine boundary.
        # The versioned runner has an upstream continue on block_new_entries.
        entry = signal('EURUSD', .60, regime)
        selected = [] if verdict['block_new_entries'] else [entry]
        row = await play(selected)
        n_sombras, n_applies = len(row['sombras']),len(row['reservas'])
        assert (n_sombras,n_applies) == ((0,0) if expected != 'clear' else
            (1,0) if regime == 'sideways' else (0,1)), sessao
