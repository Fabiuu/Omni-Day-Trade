"""Guarda COMPORTAMENTAL do --dry-dispatch: o runner real roda offline com
os doubles de tests/test_aceite1_live_dry_run.py e um kernel espiao; o
dispatch_once do kernel NUNCA pode ser chamado (so olhar o texto do codigo
e guarda fraca). O mutante (um desvio que chama dispatch_once) tem de ser
detectado pelo mesmo espiao."""
import asyncio
import json

import pytest

import test_aceite1_live_dry_run as f


class _Espiao:
    """Proxy do kernel real: delega tudo e conta dispatch_once."""

    def __init__(self, real, chamadas):
        self._real = real
        self._chamadas = chamadas

    def __getattr__(self, nome):
        return getattr(self._real, nome)

    def dispatch_once(self, *a, **k):
        self._chamadas.append(1)

        async def _nada():
            return None
        return _nada()


async def _roda(tmp_path, monkeypatch, capsys, mutante):
    runner = f.runner
    chamadas = []
    kernels = []
    real_create = runner.create_demo_dispatch_kernel

    def create(*a, **k):
        esp = _Espiao(real_create(*a, **k), chamadas)
        kernels.append(esp)
        return esp
    monkeypatch.setattr(runner, 'create_demo_dispatch_kernel', create)
    if mutante:
        real_persist = runner.persist_demo_dry_no_buy

        def persist_mutante(*a, **k):
            r = real_persist(*a, **k)
            kernels[-1].dispatch_once().close()   # o desvio errado: compra
            return r
        monkeypatch.setattr(runner, 'persist_demo_dry_no_buy', persist_mutante)
    monkeypatch.setattr(runner, '_feed_contexts', f._fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        f._make_role_inputs(clock))

    async def sleep(d):
        if d != 1:
            clock['t'] += max(d, .001)
        await asyncio.sleep(0)

    async def pump(feeds, sf):
        return None

    holder = {}
    flag = {'stop': False}
    responder = asyncio.create_task(f._responder(holder, flag, clock))
    try:
        code = await runner.run(
            session_factory=f._session_factory_with(holder),
            llm_factory=lambda a: f.FakeLlm(),
            calendar_factory=lambda: None,
            sleep=sleep, feed_pump=pump,
            utc=lambda: clock['t'],
            now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=lambda: {s: f.FakeFeed() for s in runner.PAIRS},
            argv=['--aceite1-live-demo', '--service', 'svc',
                  '--username', 'usr', '--pin', 'DOT_TEST',
                  '--llm-service', 'lsvc', '--llm-username', 'lusr',
                  '--db-path', str(tmp_path / 'run.sqlite'),
                  '--work-root', str(tmp_path / 'work'),
                  '--max-minutes', '5', '--dry-dispatch'])
    finally:
        flag['stop'] = True
        responder.cancel()
    j = json.loads(capsys.readouterr().out)
    return code, j, chamadas, kernels


@pytest.mark.asyncio
async def test_dry_dispatch_nunca_chama_dispatch_once(tmp_path, monkeypatch, capsys):
    code, j, chamadas, kernels = await _roda(tmp_path, monkeypatch, capsys, False)
    assert kernels, 'o runner nao criou o kernel: o teste nao exercitou o caminho'
    assert code == 0 and j['status'] == 'dry_dispatch_validated' \
        and j['orders_sent'] == 0, j
    assert chamadas == []


@pytest.mark.asyncio
async def test_mutante_desvio_que_chama_dispatch_once_e_detectado(tmp_path, monkeypatch, capsys):
    code, j, chamadas, kernels = await _roda(tmp_path, monkeypatch, capsys, True)
    assert len(chamadas) >= 1
