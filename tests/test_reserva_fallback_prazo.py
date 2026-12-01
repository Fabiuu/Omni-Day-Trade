"""Opt-in ODT_RESERVA_FALLBACK_PCT: a rota nao gasta mais que pct% do
restante do ciclo quando ha fallback depois; o fallback sempre tem prazo.
Groq passa na frente dos demais fallbacks (so sem cadeia do ModelPolicy)."""
import asyncio
import time

import scripts.aceite_1_live_demo as runner
from scripts.aceite_1_live_demo import prazo_com_reserva, reserva_fallback_pct


def test_env_ausente_ou_invalida_e_legado():
    assert reserva_fallback_pct({}) is None
    assert reserva_fallback_pct({'ODT_RESERVA_FALLBACK_PCT': 'x'}) is None
    assert reserva_fallback_pct({'ODT_RESERVA_FALLBACK_PCT': '95'}) is None
    assert reserva_fallback_pct({'ODT_RESERVA_FALLBACK_PCT': '60'}) == 60.0


def test_relogio_falso_fallback_sempre_tem_prazo():
    # varre restantes e pcts: a 1a rota nunca passa de pct% e sobra > 0
    for restante in [0.5, 1.0, 3.0, 8.0, 14.0, 60.0]:
        for pct in [10.0, 40.0, 60.0, 90.0]:
            to = prazo_com_reserva(restante, restante, pct, True)
            assert to <= restante * pct / 100.0 + 1e-9
            assert restante - to > 0
    # sem fallback depois, sem prazo do ciclo, ou sem opt-in: nada muda
    assert prazo_com_reserva(10.0, 10.0, 60.0, False) == 10.0
    assert prazo_com_reserva(None, 8.0, 60.0, True) == 8.0
    assert prazo_com_reserva(10.0, 10.0, None, True) == 10.0
    # teto proprio menor que a fatia continua valendo
    assert prazo_com_reserva(100.0, 8.0, 60.0, True) == 8.0


class _Lento:
    last_http_status = None

    async def complete(self, system, user, model):
        await asyncio.sleep(30)


class _Rapido:
    last_http_status = None

    async def complete(self, system, user, model):
        return 'ok-fallback'


def _cliente(monkeypatch, clientes, provs):
    monkeypatch.setattr(runner._FailoverLlmClient, '_MIN_CALL_S', 0.05)
    c = runner._FailoverLlmClient(clientes, ['m'], provider='nvidia',
                                  sleep=lambda s: asyncio.sleep(0))
    c.route_providers = provs
    return c


def test_primeira_rota_lenta_nao_come_o_prazo_do_fallback(monkeypatch):
    monkeypatch.setenv('ODT_RESERVA_FALLBACK_PCT', '50')
    c = _cliente(monkeypatch, [_Lento(), _Rapido()], ['nvidia', 'gemini'])
    c.set_deadline(time.monotonic() + 1.0)
    r = asyncio.run(c.complete('s', 'u', 'm'))
    assert r == 'ok-fallback'
    assert [e[4] for e in c.calls_log if e[3] == 'error'] == ['TimeoutError']


def test_sem_opt_in_a_primeira_rota_consome_o_prazo(monkeypatch):
    monkeypatch.delenv('ODT_RESERVA_FALLBACK_PCT', raising=False)
    c = _cliente(monkeypatch, [_Lento(), _Rapido()], ['nvidia', 'gemini'])
    c.set_deadline(time.monotonic() + 0.4)
    try:
        asyncio.run(c.complete('s', 'u', 'm'))
    except Exception:
        pass
    assert any(e[4] == 'DeadlineCiclo' for e in c.calls_log) or not any(
        e[3] == 'ok' for e in c.calls_log)


def test_groq_vem_antes_do_gemini_no_fallback_so_com_opt_in(monkeypatch):
    monkeypatch.delenv('ODT_RESERVA_FALLBACK_PCT', raising=False)
    c = _cliente(monkeypatch, [_Rapido(), _Rapido(), _Rapido()],
                 ['nvidia', 'gemini', 'groq'])
    assert c._ordem_ki('synthesis') == [0, 1, 2]
    monkeypatch.setenv('ODT_RESERVA_FALLBACK_PCT', '60')
    assert c._ordem_ki('synthesis') == [0, 2, 1]
