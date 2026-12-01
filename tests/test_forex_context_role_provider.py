import pytest
from test_ff_calendar import runtime
from engine.data.forex_context_role_provider import collect_context_role_inputs
from engine.agents.forex_role_pipeline import prepare_role_readings


@pytest.mark.asyncio
async def test_provider_hour_throttle_and_independent_failure():
    calendar, clock, http = runtime()
    usd = {'available': True, 'label': 'PROXY', 'return': 0.01,
           'as_of_epoch': clock.utc, 'previous_epoch': clock.utc-60}
    async def broker(symbol):
        assert symbol == 'frxEURUSD'
        return True
    args = dict(calendar_runtime=calendar, broker_status=broker,
                usd_context_provider=lambda: usd, max_age_s=120)
    first = await collect_context_role_inputs('frxEURUSD', **args)
    assert len(http.calls) == 1
    assert first['events'][0]['source'] == 'forex_factory'
    assert first['broker_market_open'] is True
    assert first['usd_context'] == usd
    await collect_context_role_inputs('frxEURUSD', **args)
    clock.advance(3599.999)
    await collect_context_role_inputs('frxEURUSD', **args)
    assert len(http.calls) == 1
    clock.advance(.001)
    http.error = RuntimeError('offline')
    stale = await collect_context_role_inputs('frxEURUSD', **args)
    assert len(http.calls) == 2
    assert stale['events'][0]['source'] == 'stale_cache'
    await collect_context_role_inputs('frxEURUSD', **args)
    assert len(http.calls) == 2
    def broken(*args):
        raise RuntimeError('offline')
    failed = await collect_context_role_inputs('frxEURUSD', **(args | {
        'broker_status': broken, 'usd_context_provider': broken}))
    assert failed['broker_market_open'] is None
    assert failed['usd_context'] is None
    view = prepare_role_readings(enabled=True, symbol='frxEURUSD',
                                 as_of_epoch=clock.utc, **failed)
    assert view['block_new_entries'] is True
    assert view['readings']['entry_timer']['reason_code'] == 'broker_unknown'


@pytest.mark.asyncio
async def test_provider_aceita_os_25_do_universo_e_rejeita_fora():
    # v22x36t (dry d21 edge 22:15): allowlist base = universo autorizado
    # de 12/11 (25 pares, mesma fonte do feed). Ciclo de contexto dos 25
    # sem rede e sem ValueError; fora do universo segue rejeitado;
    # extra_symbols disjunto do universo (sintetico opt-in) segue valendo.
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    calendar, clock, http = runtime()
    async def broker(symbol):
        return True
    usd = {'available': True, 'label': 'PROXY', 'return': 0.01,
           'as_of_epoch': clock.utc, 'previous_epoch': clock.utc - 60}
    args = dict(calendar_runtime=calendar, broker_status=broker,
                usd_context_provider=lambda: usd, max_age_s=120)
    for s in sorted(FOREX_UNIVERSE_20261112):
        out = await collect_context_role_inputs(s, **args)
        assert out['broker_market_open'] is True
        view = prepare_role_readings(enabled=True, symbol=s,
                                     as_of_epoch=clock.utc, **out)
        assert type(view) is dict
    with pytest.raises(ValueError, match='invalid demo forex symbol'):
        await collect_context_role_inputs('frxNOTREAL', **args)
    with pytest.raises(ValueError, match='invalid demo forex symbol'):
        await collect_context_role_inputs(
            'R_100', **(args | {'extra_symbols': frozenset({'frxAUDUSD'})}))
    ok = await collect_context_role_inputs(
        'R_100', **(args | {'extra_symbols': frozenset({'R_100'})}))
    assert ok['broker_market_open'] is True
