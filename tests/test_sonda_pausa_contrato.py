"""ODT_SONDA_PAUSA_CONTRATO (opt-in, default OFF): nao reabre a sessao
da sonda com contrato aberto. Ausente = identico ao 1cf8c26a."""
import asyncio

import pytest

from tests.test_v22x37zz28i_sessao_propria import _Dedic, _Feed, _Sess
import scripts.aceite_1_live_demo as m


def _roda(main, fab, passos, aberto, epoch0=900 * 100 + 20):
    t = {'now': epoch0}
    stop = {'stop': False}
    logs = []
    n = [passos]

    async def sleep(s):
        t['now'] += s
        n[0] -= 1
        if n[0] <= 0:
            stop['stop'] = True
        await asyncio.sleep(0)

    asyncio.run(m._rodizio_payout_loop(
        main, {'A': _Feed()}, ['A'], stop, utc=lambda: t['now'],
        monotonic=lambda: t['now'], sleep=sleep, comprando=lambda: False,
        work_root='/nonexistent', log_cycle=lambda **k: logs.append(k),
        espera_inicial_s=0.0, sonda_factory=fab, contrato_aberto=aberto))
    return logs


def test_ligado_com_contrato_aberto_nao_reabre(monkeypatch):
    monkeypatch.setenv('ODT_SONDA_PAUSA_CONTRATO', '1')
    _Dedic.instancias.clear()
    logs = _roda(_Sess(), lambda: _Dedic(), 200, lambda: True)
    assert _Dedic.instancias == []
    g = [l.get('gate_reason') for l in logs]
    assert 'sonda_reabertura_pulada_contrato_aberto' in g
    assert 'sonda_sessao_abriu' not in g


def test_ligado_sem_contrato_aberto_reabre(monkeypatch):
    monkeypatch.setenv('ODT_SONDA_PAUSA_CONTRATO', '1')
    _Dedic.instancias.clear()
    logs = _roda(_Sess(), lambda: _Dedic(), 200, lambda: False)
    assert _Dedic.instancias and _Dedic.instancias[0].calls
    assert 'sonda_reabertura_pulada_contrato_aberto' not in [
        l.get('gate_reason') for l in logs]


def test_ligado_leitura_falha_conta_como_aberto(monkeypatch):
    monkeypatch.setenv('ODT_SONDA_PAUSA_CONTRATO', '1')
    _Dedic.instancias.clear()

    def quebra():
        raise RuntimeError('x')
    _roda(_Sess(), lambda: _Dedic(), 200, quebra)
    assert _Dedic.instancias == []


def test_desligado_ignora_contrato_aberto_identico_ao_legado(monkeypatch):
    monkeypatch.delenv('ODT_SONDA_PAUSA_CONTRATO', raising=False)
    _Dedic.instancias.clear()
    logs = _roda(_Sess(), lambda: _Dedic(), 200, lambda: True)
    assert _Dedic.instancias and _Dedic.instancias[0].calls
    assert 'sonda_reabertura_pulada_contrato_aberto' not in [
        l.get('gate_reason') for l in logs]


def test_sessao_ja_aberta_segue_sondando_com_contrato_aberto(monkeypatch):
    monkeypatch.setenv('ODT_SONDA_PAUSA_CONTRATO', '1')
    _Dedic.instancias.clear()
    estado = {'aberto': False}
    logs = []
    # abre sem contrato; depois marca contrato aberto: a sessao saudavel
    # continua propondo (so a REABERTURA e pulada).
    t = {'now': 900 * 100 + 20}
    stop = {'stop': False}
    n = [120]

    async def sleep(s):
        t['now'] += s
        n[0] -= 1
        if n[0] == 60:
            estado['aberto'] = True
        if n[0] <= 0:
            stop['stop'] = True
        await asyncio.sleep(0)
    asyncio.run(m._rodizio_payout_loop(
        _Sess(), {'A': _Feed()}, ['A'], stop, utc=lambda: t['now'],
        monotonic=lambda: t['now'], sleep=sleep, comprando=lambda: False,
        work_root='/nonexistent', log_cycle=lambda **k: logs.append(k),
        espera_inicial_s=0.0, sonda_factory=lambda: _Dedic(),
        contrato_aberto=lambda: estado['aberto']))
    assert len(_Dedic.instancias) == 1
    assert len(_Dedic.instancias[0].calls) >= 2
