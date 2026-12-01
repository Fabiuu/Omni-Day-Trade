"""v22x37h: llm_anel no cycle-log (telemetria por papel)."""
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner
import tests.test_aceite1_live_dry_run as f
from tests.test_v22x3_piso_demo import _responder_payout


@pytest.mark.asyncio
async def test_cycle_log_telemetria_por_papel_do_anel(
        tmp_path, monkeypatch, capsys):
    """decisão registrada: cada linha de ciclo carrega as rotas LLM tentadas
    desde a linha anterior — provider/model/outcome/error/status, sem
    chave nem prompt."""

    class _LlmComRotas(f.FakeLlm):
        def __init__(self):
            self.calls_log = []
            self.route_providers = ['nvidia', 'groq']
            self.calls_meta = []
            self._anel_papeis = True
            self._chamadas = 0

        async def complete(self, system, user, model):
            self._chamadas += 1
            if system == 'ping':
                self.calls_log.append(
                    (0, model, 0.1, 'ok', None, None))
                self.calls_meta.append(('favor', 10, 0, model, 'ok'))
                return 'ok'
            self.calls_log.append(
                (0, model, 0.2, 'error', 'RateLimit', 429))
            self.calls_meta.append(('favor', 10, 0, model, 'error'))
            self.calls_log.append(
                (1, model, 0.3, 'ok', None, None))
            self.calls_meta.append(('favor', 10, 1, model, 'ok'))
            return await super().complete(system, user, model)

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
    responder = asyncio.create_task(
        _responder_payout(holder, flag, clock, 1.69))
    work = tmp_path / 'work'
    db = tmp_path / 'run.sqlite'
    try:
        code = await runner.run(
            session_factory=f._session_factory_with(holder),
            llm_factory=lambda a: _LlmComRotas(),
            calendar_factory=lambda: None,
            sleep=sleep, feed_pump=pump,
            monotonic=lambda: clock['t'],
            utc=lambda: clock['t'],
            now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=lambda: {s: f.FakeFeed() for s in runner.PAIRS},
            argv=['--aceite1-live-demo', '--service', 'svc',
                  '--username', 'usr', '--pin', 'DOT_TEST',
                  '--llm-service', 'lsvc', '--llm-username', 'lusr',
                  '--db-path', str(db), '--work-root', str(work),
                  '--max-minutes', '1'])
    finally:
        flag['stop'] = True
        responder.cancel()
    capsys.readouterr()
    linhas = [json.loads(l) for l in
              (work / 'cycle-log.jsonl').read_text().splitlines()]
    com_anel = [l for l in linhas if l.get('llm_anel')]
    assert com_anel, 'nenhuma linha de ciclo com llm_anel'
    tel = {}
    for l in com_anel:
        for papel, provs in l['llm_anel'].items():
            for prov, d in provs.items():
                assert set(d) == {'chamadas', 'ok', 'n429', 'lat_s'}
                acc = tel.setdefault(papel, {}).setdefault(
                    prov, dict(chamadas=0, ok=0, n429=0))
                for k in acc:
                    acc[k] += d[k]
    assert tel['favor']['nvidia']['n429'] >= 1
    assert tel['favor']['groq']['ok'] >= 1
    assert 'lusr' not in json.dumps(com_anel) and 'DOT_TEST' not in json.dumps(com_anel)
