"""v22x36g: backoff curto na janela critica da borda (log/gate intactos)."""
import asyncio

import scripts.aceite_1_live_demo as runner
from engine.deriv.reconexao import ReconnectPolicy


def _rodar(ate_borda, critica, diag_http=None, falhas=2):
    chamadas = {'n': 0}

    async def pump(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] <= falhas:
            if diag is not None and diag_http is not None:
                diag['http_status'] = diag_http
            raise ConnectionError('queda')
        return 'ok'

    esperas = []

    async def sleep_fake(s):
        esperas.append(s)

    agora = 1700000000.0
    policy = ReconnectPolicy(base_delay=5.0, max_delay=60.0,
                             max_attempts=0, max_total_s=None,
                             jitter='none')
    real = runner.time.time
    runner.time.time = lambda: agora
    try:
        out = asyncio.run(runner._feed_pump_supervised(
            {}, {'stop': False}, pump=pump, policy=policy,
            sleep=sleep_fake, diag={} if diag_http else None,
            borda_fn=lambda: agora + ate_borda, borda_margem_s=60.0,
            espera_critica_s=critica))
    finally:
        runner.time.time = real
    assert out == 'ok'
    return esperas


def test_na_janela_critica_espera_vira_curta():
    assert _rodar(40.0, 3.0) == [3.0, 3.0]
    assert _rodar(105.0, 3.0) == [3.0, 3.0]
    # logo apos a borda (proxima borda a ~895s)
    assert _rodar(895.0, 3.0) == [3.0, 3.0]


def test_fora_da_janela_mantem_backoff():
    assert _rodar(500.0, 3.0) == [5.0, 10.0]


def test_default_none_e_legado():
    assert _rodar(40.0, None) == [5.0, 10.0]


def test_http_429_nao_e_encurtado():
    assert _rodar(40.0, 3.0, diag_http=429) == [5.0, 10.0]
