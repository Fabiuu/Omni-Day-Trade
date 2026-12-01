"""Pacote 7: reserva de TPM no medidor (ODT_MEDIDOR_RESERVA) e pulo do
medidor fora da contagem de chamadas (ODT_MEDIDOR_SKIP_SEM_HTTP). OFF =
legado."""
import asyncio

import scripts.aceite_1_live_demo as runner
from engine.agents import medidor_cota as mc

M20 = 'openai/gpt-oss-20b'


class _Rel:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class _Cli:
    _max_tokens = 3000

    def __init__(self, gate=None, fail=None):
        self.calls = 0
        self.gate = gate
        self.fail = fail
        self.last_uso = {'prompt_tokens': 300, 'completion_tokens': 200}
        self.last_ratelimit = None

    async def complete(self, system, user, model):
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise self.fail
        return '{"direction":"CALL"}'


def _fc(k1, k2, med):
    c = runner._FailoverLlmClient(
        [k1, k2], [M20, 'm2'], provider='groq',
        models_per_client=[[M20], ['m2']],
        sleep=lambda s: asyncio.sleep(0))
    c.route_providers = ['groq', 'nvidia']
    c.medidor = med
    return c


def test_pode_reserva_conta_pendentes_e_libera():
    rel = _Rel()
    m = mc.MedidorCota(clock=rel)
    assert m.pode_reserva(M20, 4000) == (True, None)
    r1 = m.reserva(M20, 4000)
    assert m.pode_reserva(M20, 4000) == (False, 'tpm')   # 8000 x 0,95
    assert m.pode(M20, 4000) == (True, None)             # legado nao ve
    m.libera(r1)
    assert m.pode_reserva(M20, 4000) == (True, None)
    r2 = m.reserva(M20, 4000)
    rel.t += 61
    assert m.pode_reserva(M20, 4000) == (True, None)     # expira em 60 s
    m.libera(r2)
    m.libera(None)


async def _dois(c):
    return await asyncio.gather(c.complete('s', 'u', M20),
                                c.complete('s', 'u', M20))


def test_flag_on_segunda_chamada_concorrente_vai_ao_vizinho(monkeypatch):
    monkeypatch.setenv('ODT_MEDIDOR_RESERVA', '1')
    # est = 1 + 3000 por chamada; 2 x 3001 = 6002 < 7600 -> ambas cabem
    med = mc.MedidorCota(clock=_Rel())
    med.registra(M20, 2000)          # 2000 + 3001 + 3001 > 7600
    k1, k2 = _Cli(), _Cli()
    c = _fc(k1, k2, med)

    async def run():
        gate = asyncio.Event()
        k1.gate = gate
        t = asyncio.ensure_future(_dois(c))
        await asyncio.sleep(0.05)
        gate.set()
        return await t
    asyncio.run(run())
    assert k1.calls == 1 and k2.calls == 1 and c.medidor_pulos == 1
    assert med._res == {} or not med._res


def test_flag_off_legado_deixa_as_duas_passarem(monkeypatch):
    monkeypatch.delenv('ODT_MEDIDOR_RESERVA', raising=False)
    med = mc.MedidorCota(clock=_Rel())
    med.registra(M20, 2000)
    k1, k2 = _Cli(), _Cli()
    c = _fc(k1, k2, med)

    async def run():
        gate = asyncio.Event()
        k1.gate = gate
        t = asyncio.ensure_future(_dois(c))
        await asyncio.sleep(0.05)
        gate.set()
        return await t
    asyncio.run(run())
    assert k1.calls == 2 and k2.calls == 0 and c.medidor_pulos == 0
    assert not getattr(med, '_res', None)


def test_flag_on_erro_libera_reserva(monkeypatch):
    monkeypatch.setenv('ODT_MEDIDOR_RESERVA', '1')
    med = mc.MedidorCota(clock=_Rel())
    k1, k2 = _Cli(fail=ValueError('schema')), _Cli()
    c = _fc(k1, k2, med)
    try:
        asyncio.run(c.complete('s', 'u', M20))
    except Exception:
        pass
    assert not med._res


def _log_com_pulo(c):
    c.calls_log.append((0, M20, 0.0, 'error', 'MedidorCota:tpm', None))
    c.calls_meta.append(('favor', 10, 0, M20, 'error'))
    c.calls_log.append((1, 'm2', 1.0, 'ok', None, None))
    c.calls_meta.append(('favor', 10, 1, 'm2', 'ok'))


def test_telemetria_pulo_so_fora_da_contagem_com_flag(monkeypatch):
    med = mc.MedidorCota(clock=_Rel())
    c = _fc(_Cli(), _Cli(), med)
    _log_com_pulo(c)
    monkeypatch.delenv('ODT_MEDIDOR_SKIP_SEM_HTTP', raising=False)
    off = c.telemetria_por_papel()['favor']['groq']
    assert off['chamadas'] == 1 and off['sem_http'] == 0
    monkeypatch.setenv('ODT_MEDIDOR_SKIP_SEM_HTTP', '1')
    on = c.telemetria_por_papel()['favor']['groq']
    assert on['chamadas'] == 0 and on['sem_http'] == 1
    assert c.calls_log[0][3] == 'error'      # tupla do log intacta
