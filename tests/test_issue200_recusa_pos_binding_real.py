"""issue 200: as 3 recusas do caminho REAL depois do binding da
order_intent (sem clique na sessao, confianca abaixo do limiar e guard
bloqueado) fecham a intent como resolved_no_buy na hora, sem ordem.

Broker 100% mockado pelo harness existente: nenhuma rede, nenhuma
ordem real. Antes do fix a intent ficava presa em 'intent' com
contract_id NULL e o startup-drain precisava resolver a orfa.
"""
import sqlite3

import pytest

import scripts.aceite_1_live_demo as ac
import test_v22x37zf_real_run_completo as zf
from engine.ops import real_config as rc


@pytest.fixture(autouse=True)
def _multi_par_off(monkeypatch):
    monkeypatch.setenv('ODT_MULTI_PAR', '0')


def _assert_sem_ordem_intent_terminal(tmp_path, work, mock, buy_at, out,
                                      motivo):
    assert out['orders_sent'] == 0, out
    assert buy_at == [] and mock.buys() == []
    clog = (work / 'cycle-log.jsonl').read_text()
    assert motivo in clog
    assert motivo + '_sem_resolucao' not in clog
    con = sqlite3.connect(str(tmp_path / 'a-real.sqlite'))
    rows = con.execute(
        'SELECT state, contract_id FROM order_intents').fetchall()
    con.close()
    assert rows, 'esperava ao menos uma intent reservada'
    assert all(state == 'resolved_no_buy' for state, _ in rows), rows
    assert all(contract_id is None for _, contract_id in rows), rows


@pytest.mark.asyncio
async def test_sem_clique_pos_binding_fecha_intent_sem_ordem(
        tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    zf._prepara(work, 'pc', '1', '1.00', '1')
    # Clique valido na abertura da sessao, perdido ate a borda: so o
    # branch pos-binding enxerga a ausencia (mock, sem ordem real).
    monkeypatch.setattr(ac.RealExecutor, 'clique_na_sessao',
                        lambda self: False)
    mock = zf._Mock([(zf.PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=1.0)
    code, buy_at, out = await zf._run(tmp_path, monkeypatch, capsys, mock)
    _assert_sem_ordem_intent_terminal(
        tmp_path, work, mock, buy_at, out, 'real_sem_clique_na_sessao')


@pytest.mark.asyncio
async def test_confianca_baixa_pos_binding_fecha_intent_sem_ordem(
        tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    zf._prepara(work, 'pc', '1', '1.00', '1')
    rc.conf_min_gravar(1.0, work)
    mock = zf._Mock([(zf.PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=1.0)
    code, buy_at, out = await zf._run(tmp_path, monkeypatch, capsys, mock)
    _assert_sem_ordem_intent_terminal(
        tmp_path, work, mock, buy_at, out, 'real_confianca_baixa')


@pytest.mark.asyncio
async def test_guard_bloqueado_pos_binding_fecha_intent_sem_ordem(
        tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    zf._prepara(work, 'site', '1', '1.00', '1', limite='1')
    monkeypatch.setattr(ac, '_perda_real_hoje', lambda conn, ref: 1.0)
    mock = zf._Mock([(zf.PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=1.0)
    code, buy_at, out = await zf._run(tmp_path, monkeypatch, capsys, mock)
    _assert_sem_ordem_intent_terminal(
        tmp_path, work, mock, buy_at, out, 'real_guard_blocked')
