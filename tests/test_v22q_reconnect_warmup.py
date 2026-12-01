# v22q (decisão registrada): aquecimento M1 refeito a cada reconexao do feed.
# Arquivo NOVO (testes antigos byte-identicos); convencao do test_v22m.
import asyncio

import scripts.aceite_1_live_demo as runner


def _policy_deterministica(max_attempts=3):
    from engine.deriv.reconexao import ReconnectPolicy
    return ReconnectPolicy(base_delay=1.0, max_delay=4.0,
                           max_attempts=max_attempts, jitter='none')
def test_supervisor_refaz_aquecimento_a_cada_reconexao():
    # v22q (decisão registrada): tentativa >1 chama o hook de pre-aquecimento
    # ANTES do pump novo; a 1a tentativa NAO chama (o start ja aqueceu).
    ordem = []

    async def pump_falha_uma_vez(feeds, stop_flag, diag=None, **kw):
        ordem.append('pump')
        if ordem.count('pump') == 1:
            raise ConnectionError('queda')
        return 'ok'

    async def aquece():
        ordem.append('warmup')

    async def sleep_fake(s):
        pass

    out = asyncio.run(runner._feed_pump_supervised(
        {}, {'stop': False}, pump=pump_falha_uma_vez,
        policy=_policy_deterministica(), sleep=sleep_fake,
        pre_reconnect=aquece))
    assert out == 'ok'
    assert ordem == ['pump', 'warmup', 'pump']


def test_supervisor_sem_hook_nao_aquece():
    # default OFF: sem pre_reconnect o fluxo legado fica byte-identico.
    chamadas = {'n': 0}

    async def pump_falha_uma_vez(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] == 1:
            raise ConnectionError('queda')
        return 'ok'

    async def sleep_fake(s):
        pass

    out = asyncio.run(runner._feed_pump_supervised(
        {}, {'stop': False}, pump=pump_falha_uma_vez,
        policy=_policy_deterministica(), sleep=sleep_fake))
    assert out == 'ok'
    assert chamadas['n'] == 2
