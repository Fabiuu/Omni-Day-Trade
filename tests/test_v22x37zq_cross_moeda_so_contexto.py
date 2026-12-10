"""v22x37zq (item 2, o dono): memoria cross-currency (incluir_moeda)
e so CONTEXTO de prompt: nunca escreve, nunca muda peso nem estatistica."""
import os

import pytest

from engine.agents.team import FOREX_V1_ROLE_NAMES

from engine.data.agent_learning import (
    agent_hit_stats, agent_hit_stats_par, learned_weights,
    pesos_agente_par, prompt_memoria_texto, similar_ops)
from test_v22x36f_learning import _loja, _rec

AG = ['favor']


def _registros():
    return [_rec(1, 'favor', 'CALL', 'CALL', 'win', settled=1800000100),
            _rec(2, 'favor', 'CALL', 'CALL', 'loss', settled=1800001100),
            _rec(3, 'favor', 'CALL', 'CALL', 'win', settled=1800002100,
                 symbol='frxGBPUSD'),
            _rec(4, 'favor', 'CALL', 'CALL', 'loss', settled=1800003100,
                 symbol='frxUSDJPY')]


def _snapshot(raiz):
    out = {}
    for d, _, fs in os.walk(raiz):
        for f in fs:
            p = os.path.join(d, f)
            out[p] = (os.path.getsize(p), os.path.getmtime_ns(p)
                      if hasattr(os.path, 'getmtime_ns') else os.stat(p).st_mtime_ns)
    return out


def test_incluir_moeda_nao_escreve_nem_muda_pesos(tmp_path):
    raiz = _loja(tmp_path, _registros())
    antes = _snapshot(raiz)
    w0 = learned_weights(raiz, AG)
    st0 = agent_hit_stats(raiz, AG)
    par0 = pesos_agente_par(raiz, AG, 'frxEURUSD')
    parstats0 = agent_hit_stats_par(raiz, AG, 'frxEURUSD')
    sim_sem = similar_ops(raiz, symbol='frxEURUSD', direction='CALL', limit=5)
    sim_com = similar_ops(raiz, symbol='frxEURUSD', direction='CALL',
                          limit=5, incluir_moeda=True)
    txt = prompt_memoria_texto(raiz, 'favor', symbol='frxEURUSD',
                               direction='CALL', incluir_moeda=True)
    assert isinstance(txt, str)
    assert len(sim_com) > len(sim_sem)  # a cruzada entra so no contexto
    assert learned_weights(raiz, AG) == w0
    assert agent_hit_stats(raiz, AG) == st0
    assert pesos_agente_par(raiz, AG, 'frxEURUSD') == par0
    assert agent_hit_stats_par(raiz, AG, 'frxEURUSD') == parstats0
    assert _snapshot(raiz) == antes  # leitura pura


def test_peso_do_par_so_conta_o_proprio_par(tmp_path):
    raiz = _loja(tmp_path, _registros())
    # EURUSD tem 1 acerto e 1 erro; GBPUSD/USDJPY (moeda USD em comum) nao entram
    assert agent_hit_stats_par(raiz, AG, 'frxEURUSD') == {'favor': (1, 1)}


def test_licao_eurusd_aparece_no_prompt_do_eurgbp_marcada_com_origem(tmp_path):
    from engine.data.agent_learning import append_lesson
    raiz = _loja(tmp_path, _registros())

    def lic(op, symbol, settled):
        return dict(operation_id='op:%d' % op, symbol=symbol,
                    direction='CALL', result='loss', profit=-1.0,
                    settled_at=settled, regime=None, votes_call=3,
                    votes_put=1, indicators={},
                    lesson='%s CALL errou -1.00; regime sem-regime' % symbol)
    append_lesson(raiz, lic(10, 'frxEURUSD', 1800005000))
    append_lesson(raiz, lic(11, 'frxAUDJPY', 1800006000))  # sem moeda comum
    antes = _snapshot(raiz)
    w0 = learned_weights(raiz, AG)
    com = prompt_memoria_texto(raiz, 'favor', symbol='frxEURGBP',
                               direction='CALL', incluir_moeda=True)
    assert ('licao cruzada (origem frxEURUSD, moeda EUR): '
            'frxEURUSD CALL errou') in com, com
    assert 'frxAUDJPY' not in com  # nenhuma moeda em comum com EURGBP
    sem = prompt_memoria_texto(raiz, 'favor', symbol='frxEURGBP',
                               direction='CALL')
    assert 'cruzada' not in sem and 'frxEURUSD' not in sem  # opt-in
    assert learned_weights(raiz, AG) == w0
    assert _snapshot(raiz) == antes


def test_reflexao_noturna_demo_onze_papeis_por_chave_compartilhada(tmp_path):
    import sqlite3
    from contextlib import closing
    from datetime import datetime, timezone

    from engine.agents.memory_ledger import MemoryLedger
    from engine.agents.memory_runtime import run_nightly_demo_reflection
    from engine.agents.team import build_team

    epoch = 1800000100
    dia = datetime.fromtimestamp(epoch, timezone.utc).date().isoformat()
    papeis = FOREX_V1_ROLE_NAMES
    assert len(set(papeis)) == 11
    assert set(papeis) == {a.name for a in build_team(None, 'fixture', profile='forex_v1')}
    rows = [_rec(1, papel, 'CALL', 'PUT', 'loss', settled=epoch) for papel in papeis]
    rows[0]['vote'].update(direction=None, status='abstain')
    rows[1].update(agent_kind='control', vote=None, control={'ok': True})
    rows.extend([_rec(2, papeis[0], 'CALL', 'CALL', 'win', settled=epoch+86400),
                 _rec(3, 'fora', 'CALL', 'CALL', 'win', settled=epoch)])
    real = _rec(4, papeis[0], 'CALL', 'CALL', 'win', settled=epoch)
    real.update(conta='REAL', provenance='real_verified')
    raiz = _loja(tmp_path, rows + [real])
    before = _snapshot(raiz)
    db = tmp_path / 'ledger.sqlite'
    with closing(sqlite3.connect(db)) as conn:
        ledger = MemoryLedger(conn)
        with pytest.raises(ValueError, match='demo_only'):
            run_nightly_demo_reflection(raiz, ledger, day=dia, environment='real')
        first = run_nightly_demo_reflection(raiz, ledger, day=dia, environment='demo')
        assert first['status'] == 'ok'
        assert first['roles'] == {p: dict(status='ok', lessons=1, errors=0) for p in papeis}
    with closing(sqlite3.connect(db)) as conn:
        ledger = MemoryLedger(conn)
        sql = []
        conn.set_trace_callback(sql.append)
        assert run_nightly_demo_reflection(raiz, ledger, day=dia, environment='demo') == first
        reads = [stmt for stmt in sql if 'SELECT agent, lesson_date, lesson_text' in stmt]
        assert len(reads) == 11 and all('WHERE lesson_id =' in stmt for stmt in reads)
        assert conn.execute('SELECT count(*) FROM nightly_lessons').fetchone()[0] == 11
        for papel in papeis:
            found = ledger.read_nightly_lesson(trade_id='op:1', agent=papel, lesson_date=dia)
            assert found in first['shared_context'] and found[:2] == (papel, dia)
            assert ledger.read_nightly_lesson(trade_id='op:4', agent=papel, lesson_date=dia) is None
        texts = {agent: text for agent, _, text in first['shared_context']}
        assert 'Abstenção' in texts[papeis[0]]
        assert 'controle sem voto' in texts[papeis[1]]
        assert 'divergiu da' in texts[papeis[2]]
        assert all('loss' in text for text in texts.values())
    assert _snapshot(raiz) == before


@pytest.mark.parametrize('fault_role', FOREX_V1_ROLE_NAMES)
def test_reflexao_noturna_falha_isolada_e_ciclo_degradado(tmp_path, fault_role):
    import sqlite3
    from contextlib import closing
    from datetime import datetime, timezone

    from engine.agents.memory_ledger import MemoryLedger
    from engine.agents.memory_runtime import run_nightly_demo_reflection

    epoch = 1800000100
    dia = datetime.fromtimestamp(epoch, timezone.utc).date().isoformat()
    raiz = _loja(tmp_path, [_rec(77, p, 'CALL', 'CALL', 'win', settled=epoch)
                            for p in FOREX_V1_ROLE_NAMES])
    antes = _snapshot(raiz)
    with closing(sqlite3.connect(tmp_path / 'ledger.sqlite')) as conn:
        class UmPapelFalha(MemoryLedger):
            def record_nightly_lesson(self, **kwargs):
                if kwargs['agent'] == fault_role:
                    raise RuntimeError('falha de reflexão simulada')
                return super().record_nightly_lesson(**kwargs)

        result = run_nightly_demo_reflection(raiz, UmPapelFalha(conn), day=dia, environment='demo')
        assert result['status'] == 'degradado'
        assert result['roles'][fault_role] == dict(status='degradado', lessons=0, errors=1)
        assert {r for r, state in result['roles'].items() if state['status'] == 'ok'} == (
            set(FOREX_V1_ROLE_NAMES) - {fault_role})
        assert len(result['shared_context']) == 10
        assert {r[0] for r in conn.execute('SELECT agent FROM nightly_lessons')} == (
            set(FOREX_V1_ROLE_NAMES) - {fault_role})
        assert _snapshot(raiz) == antes
