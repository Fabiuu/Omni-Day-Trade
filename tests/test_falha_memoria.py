"""Falha de writer/leitor de memoria nunca some em silencio: log de erro com
motivo + contador por writer. O comportamento fail-open continua o mesmo."""
import json
import logging
import time

import pytest

from engine.data import agent_learning as al
from engine.data import falha_memoria as fm


@pytest.fixture(autouse=True)
def _zera():
    fm.reinicia_para_teste()
    yield
    fm.reinicia_para_teste()


def _registro(agente, dia_ts):
    return {'agent_kind': 'vote', 'agent': agente, 'symbol': 'frxEURUSD',
            'direction': 'CALL', 'result': 'win', 'settled_at': dia_ts,
            'vote': {'direction': 'CALL'}}


def _com_registros(monkeypatch):
    from engine.agents.directional_contract import AGENT_IDS
    ts = time.time()
    recs = [_registro(sorted(AGENT_IDS)[0], ts)]
    monkeypatch.setattr(al, 'iter_settlement_records',
                        lambda *a, **k: iter(recs))


def test_consolidado_grava_com_a_flag_ligada(tmp_path, monkeypatch):
    """Reproduz o caminho do runner: flag ligada + registros liquidados
    => agents-memory/consolidado/<dia>.json existe."""
    from scripts.aceite_1_live_demo import _resumo_resultados_memoria
    _com_registros(monkeypatch)
    monkeypatch.setenv('ODT_MEMORIA_CONSOLIDADA', '1')
    res = _resumo_resultados_memoria(tmp_path, 'frxEURUSD')
    arqs = list((tmp_path / 'agents-memory' / 'consolidado').glob('*.json'))
    assert len(arqs) == 1, res
    assert fm.contadores() == {}


def test_consolidado_sem_a_flag_nao_grava(tmp_path, monkeypatch):
    from scripts.aceite_1_live_demo import _resumo_resultados_memoria
    _com_registros(monkeypatch)
    monkeypatch.delenv('ODT_MEMORIA_CONSOLIDADA', raising=False)
    _resumo_resultados_memoria(tmp_path, 'frxEURUSD')
    assert not (tmp_path / 'agents-memory' / 'consolidado').exists()


def test_falha_de_io_no_consolidado_conta_loga_e_segue_fail_open(
        tmp_path, monkeypatch, caplog):
    from scripts.aceite_1_live_demo import _resumo_resultados_memoria
    import engine.ops.durable_json as dj
    _com_registros(monkeypatch)
    monkeypatch.setenv('ODT_MEMORIA_CONSOLIDADA', '1')

    def _quebra(*a, **k):
        raise OSError('disco cheio simulado')
    monkeypatch.setattr(dj, 'write_text_durable', _quebra)
    antes = fm.contadores()
    with caplog.at_level(logging.ERROR, logger='omni.memoria'):
        res = _resumo_resultados_memoria(tmp_path, 'frxEURUSD')
    assert type(res) is dict  # fail-open: nao levantou
    assert fm.contadores().get('consolidado') == 1
    assert fm.subiram(antes) == {'consolidado': 1}
    msgs = [r.getMessage() for r in caplog.records]
    assert any('memoria_falha writer=consolidado' in m
               and 'OSError' in m and 'disco cheio simulado' in m
               for m in msgs), msgs


def test_leitura_de_memoria_no_prompt_falha_e_conta(monkeypatch, tmp_path):
    import scripts.aceite_1_live_demo as ac

    def _quebra(*a, **k):
        raise RuntimeError('leitura quebrada')
    monkeypatch.setattr(al, 'prompt_memoria_texto', _quebra)
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    ctx = {}
    ac._injeta_memoria_aprendizado(ctx, tmp_path, 'frxEURUSD')
    assert fm.contadores().get('memoria_no_prompt') == 1
    assert ctx == {}


def test_licao_corrompida_e_contada_e_pulada(tmp_path):
    pasta = tmp_path / 'licoes'
    pasta.mkdir(parents=True)
    (pasta / 'ruim.json').write_text('{nao e json', encoding='utf-8')
    (pasta / 'boa.json').write_text(json.dumps(
        {'symbol': 'frxEURUSD', 'settled_at': 1, 'result': 'win'}),
        encoding='utf-8')
    list(al.iter_lessons(tmp_path))
    assert fm.contadores().get('licao_leitura', 0) >= 1


def test_scoreboard_linha_corrompida_e_contada_sem_mudar_o_peso():
    from engine.agents.scoreboard import Scoreboard
    from engine.models import Regime
    from engine.storage.db import connect
    import sys
    import os
    sys.path.insert(0, os.path.dirname(__file__))
    from test_19_promocao_sombra import evidence
    conn = connect(':memory:')
    evidence(conn, count=30, correct=30)
    board = Scoreboard(conn)
    base = board.accuracy_stats('shadow:analyst', Regime.TREND)
    row = conn.execute("SELECT id FROM journal WHERE kind='result' "
                       "ORDER BY id LIMIT 1").fetchone()
    conn.execute("UPDATE journal SET payload='nao-json' WHERE id=?",
                 (row['id'],))
    conn.commit()
    apos = board.accuracy_stats('shadow:analyst', Regime.TREND)
    assert fm.contadores().get('scoreboard_linha', 0) >= 1
    assert apos[0] <= base[0]  # a linha ruim some do peso, agora com rastro
    conn.close()


def test_helper_limita_log_mas_conta_tudo(caplog):
    with caplog.at_level(logging.ERROR, logger='omni.memoria'):
        for i in range(5):
            fm.registra_falha('w', ValueError('x'), agora=100.0 + i)
        fm.registra_falha('w', ValueError('x'), agora=200.0)
    assert fm.contadores()['w'] == 6
    assert len([r for r in caplog.records
                if 'memoria_falha writer=w' in r.getMessage()]) == 2
    assert fm.ultimos_motivos()['w'].startswith('ValueError')


def test_helper_nunca_levanta():
    assert fm.registra_falha(None, object(), agora='x') == 0


def test_logger_quebrado_nao_levanta_e_o_contador_continua(monkeypatch):
    class _LoggerQuebrado:
        def error(self, *a, **k):
            raise RuntimeError('logger quebrado')
    monkeypatch.setattr(fm, '_LOG', _LoggerQuebrado())
    # nao levanta, mesmo com o logger falhando
    fm.registra_falha('w_log', ValueError('x'))
    fm.registra_falha('w_log', ValueError('x'), agora=1e9)
    assert fm.contadores()['w_log'] == 2


def test_excecao_com_str_quebrado_nao_levanta():
    class _Ruim(Exception):
        def __str__(self):
            raise RuntimeError('str quebrado')
    assert fm.registra_falha('w_str', _Ruim()) >= 0
