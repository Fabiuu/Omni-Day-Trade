"""decisão registrada: (1) unknown em aguardando_prazo mantem o bloqueio de novas
compras IGUAL ao de hoje (nada liberado antes da hora); (2) a task da
retentativa e cancelada limpa no shutdown (e nos retornos antecipados)."""
import asyncio
import pathlib

import pytest

import scripts.aceite_1_live_demo as runner
from test_e2e_unknown_reconcilia_runner import (SessaoFixture, _estado,
                                                _unknown)
from test_forex_decision_evidence import NOW
from test_unknown_reconcilia_retentativa_prazo import Relogio

ON = {'ODT_RECONCILIA_UNKNOWN': '1'}


def _dump(con):
    return {t: con.execute('SELECT * FROM %s' % t).fetchall()
            for (t,) in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
                " ORDER BY name").fetchall()}


@pytest.mark.asyncio
async def test_aguardando_prazo_mantem_o_bloqueio_de_hoje(tmp_path):
    con, ref = await _unknown(tmp_path)
    antes = _dump(con)
    gate_antes = await runner._post_reconnect_gate(con, SessaoFixture())
    rel = Relogio(NOW + 300000)
    tarefas = []
    out = await runner._reconcilia_unknowns_startup(
        conn=con, session=SessaoFixture(), ref=ref, now_ms=rel.now, env=ON,
        sleep=rel.sleep, tarefas=tarefas)
    assert out[0]['result'] == 'aguardando_prazo'
    # banco byte-identico: nenhum estado liberado, nenhuma tabela nova
    assert _dump(con) == antes and _estado(con) == 'unknown'
    # o bloqueio de hoje (gate pos-reconnect) segue o mesmo
    assert gate_antes == 'diverged'
    assert await runner._post_reconnect_gate(con, SessaoFixture()) == 'diverged'
    await runner._cancela_tarefas(tarefas)
    con.close()


@pytest.mark.asyncio
async def test_task_e_cancelada_limpa_sem_ler_nem_gravar(tmp_path):
    con, ref = await _unknown(tmp_path)
    antes = _dump(con)
    ev = asyncio.Event()

    class RelogioPreso(Relogio):
        async def sleep(self, s):
            self.sleeps.append(s)
            await ev.wait()          # fica dormindo ate ser cancelada

    rel = RelogioPreso(NOW + 300000)
    s = SessaoFixture()
    tarefas = []
    await runner._reconcilia_unknowns_startup(
        conn=con, session=s, ref=ref, now_ms=rel.now, env=ON,
        sleep=rel.sleep, tarefas=tarefas)
    await asyncio.sleep(0)
    assert len(tarefas) == 1 and not tarefas[0].done()
    await runner._cancela_tarefas(tarefas)
    assert tarefas[0].cancelled()
    assert s.chamadas == [] and _dump(con) == antes
    assert _estado(con) == 'unknown'
    await runner._cancela_tarefas(tarefas)      # idempotente
    await runner._cancela_tarefas([])
    await runner._cancela_tarefas(None)
    con.close()


@pytest.mark.asyncio
async def test_cancela_ignora_task_concluida(tmp_path):
    async def pronto():
        return 1
    t = asyncio.ensure_future(pronto())
    await t
    await runner._cancela_tarefas([t])
    assert t.result() == 1 and not t.cancelled()


def test_runner_cancela_nos_retornos_antecipados_e_no_finally():
    raiz = pathlib.Path(runner.__file__).resolve().parents[1]
    src = (raiz / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    # reconcile_only, drain bloqueado e finally do shutdown
    assert src.count('await _cancela_tarefas(_tarefas_unknown)') == 3
    i = src.index('await _cancela_tarefas(_tarefas_unknown)',
                  src.index('retentativa do unknown (opt-in)'))
    assert src.index('retentativa do unknown (opt-in)') < i < src.index(
        'await session.close()', i - 200)
    # em leitura REAL nao reconcilia nem agenda
    assert "if not getattr(args, 'real_somente_leitura', False):\n" \
        "            await _reconcilia_unknowns_startup(" in src
