"""decisão registrada: restart < 900 s apos a reserva = a prova ainda nao vale.
NAO marca manual_review definitivo: agenda EXATAMENTE 1 retentativa quando
completar 900 s (sem loop) e so depois cai em manual_review. Relogio falso.
Opt-in ODT_RECONCILIA_UNKNOWN=1; desligado = nada."""
import asyncio

import pytest

import scripts.aceite_1_live_demo as runner
from test_e2e_unknown_reconcilia_runner import (SessaoFixture, _estado,
                                                _unknown)
from test_forex_decision_evidence import NOW

ON = {'ODT_RECONCILIA_UNKNOWN': '1'}


class Relogio:
    def __init__(self, ms, avanca=True):
        self.ms = ms
        self.avanca = avanca
        self.sleeps = []

    def now(self):
        return self.ms

    async def sleep(self, s):
        self.sleeps.append(s)
        if self.avanca:
            self.ms += int(s * 1000)
        await asyncio.sleep(0)


async def _passa(con, ref, sessao, rel, tarefas, env=ON, usa_sleep=True):
    return await runner._reconcilia_unknowns_startup(
        conn=con, session=sessao, ref=ref, now_ms=rel.now, env=env,
        sleep=rel.sleep if usa_sleep else None, tarefas=tarefas)


@pytest.mark.asyncio
async def test_antes_do_prazo_nao_le_e_retenta_uma_vez_e_resolve(tmp_path):
    con, ref = await _unknown(tmp_path)
    rel = Relogio(NOW + 300000)       # 300 s depois da reserva
    s = SessaoFixture()
    tarefas = []
    out = await _passa(con, ref, s, rel, tarefas)
    assert out[0]['result'] == 'aguardando_prazo'
    assert s.chamadas == [] and _estado(con) == 'unknown'
    assert len(tarefas) == 1
    await tarefas[0]
    assert len(rel.sleeps) == 1
    assert 600 <= rel.sleeps[0] <= 602   # falta 600 s (+1 s de folga)
    assert _estado(con) == 'resolved_no_buy'
    assert s.chamadas == ['portfolio', 'profit_table']   # 1 leitura de cada
    con.close()


@pytest.mark.asyncio
async def test_retentativa_com_contrato_cai_em_manual_review(tmp_path):
    con, ref = await _unknown(tmp_path)
    rel = Relogio(NOW + 10000)
    s = SessaoFixture(contratos=[{'contract_id': 9,
                                  'purchase_time': NOW // 1000}])
    tarefas = []
    await _passa(con, ref, s, rel, tarefas)
    await tarefas[0]
    assert _estado(con) == 'unknown'
    assert s.chamadas == ['portfolio', 'profit_table']
    assert len(rel.sleeps) == 1 and len(tarefas) == 1   # nada de loop
    con.close()


@pytest.mark.asyncio
async def test_retentativa_com_prazo_ainda_nao_cumprido_e_definitiva(tmp_path):
    con, ref = await _unknown(tmp_path)
    rel = Relogio(NOW + 300000, avanca=False)   # relogio nao andou
    s = SessaoFixture()
    tarefas = []
    await _passa(con, ref, s, rel, tarefas)
    await tarefas[0]
    assert s.chamadas == [] and _estado(con) == 'unknown'
    assert len(rel.sleeps) == 1 and len(tarefas) == 1   # sem 2a retentativa
    con.close()


@pytest.mark.asyncio
async def test_no_prazo_exato_nao_agenda_nada(tmp_path):
    con, ref = await _unknown(tmp_path)
    rel = Relogio(NOW + 900000)
    s = SessaoFixture()
    tarefas = []
    out = await _passa(con, ref, s, rel, tarefas)
    assert out[0]['result'] == 'resolved_no_buy'
    assert tarefas == [] and rel.sleeps == []
    con.close()


@pytest.mark.asyncio
async def test_sem_sleep_ou_desligado_nao_agenda(tmp_path):
    con, ref = await _unknown(tmp_path)
    rel = Relogio(NOW + 300000)
    tarefas = []
    s = SessaoFixture()
    out = await _passa(con, ref, s, rel, tarefas, usa_sleep=False)
    assert out[0]['result'] == 'manual_review' and tarefas == []
    out = await _passa(con, ref, s, rel, tarefas, env={})
    assert out == [] and tarefas == [] and s.chamadas == []
    assert _estado(con) == 'unknown'
    con.close()
