"""Testes do relatorio de calibracao da confianca (item 12).

Fixture SINTETICA: 4 decisoes liquidadas com confianca (D1 win 0.70,
D2 loss 0.725, D3 win 0.7167, D4 win 0.65) -> amostra insuficiente
para o mapa isotonico (exige 100). O caminho n>=100 e testado com
ops em memoria (deterministicas).
"""
import pytest

from analysis import calibracao_confianca as cc
from analysis import journal_leitura as jl
from engine.storage.medidor_estatistica import wilson as wilson_motor
from tests.analysis.fixtures.journal_sintetico_1_11_12 import (
    cria_journal_sintetico)


@pytest.fixture
def db(tmp_path):
    return cria_journal_sintetico(tmp_path / 'journal-sintetico.db')


def _carrega(db):
    conn = jl.abre_journal(db)
    try:
        return cc.carrega_ops(conn)
    finally:
        conn.close()


def test_carrega_ops(db):
    ops_decisao, ops_agente, ignoradas = _carrega(db)
    assert len(ops_decisao) == 4
    assert ignoradas == 0
    por_conf = sorted(o['confidence'] for o in ops_decisao)
    assert por_conf == pytest.approx([0.65, 0.70, 0.7166666666666667, 0.725])
    assert sorted(o['result'] for o in ops_decisao) == [
        'loss', 'win', 'win', 'win']
    # 12 votos nas 4 decisoes liquidadas (D7 sem lucro e D6 nao
    # liquidada ficam fora)
    assert len(ops_agente) == 12


def test_amostra_insuficiente_e_faixas(db):
    ops_decisao, ops_agente, ignoradas = _carrega(db)
    rel = cc.relatorio_calibracao(ops_decisao, ops_agente, ignoradas)
    assert rel['n_decisoes'] == 4
    assert rel['amostra_insuficiente'] is True
    assert rel['mapa_isotonico'] is None
    assert rel['estabilidade'] is None
    faixas = {tuple(f['faixa']): f for f in rel['por_faixa']}
    f70 = faixas[(0.7, 0.8)]
    assert f70['n'] == 3
    assert f70['acerto'] == pytest.approx(2 / 3)
    assert f70['conf_media'] == pytest.approx(0.7138888888888889)
    lo, hi = wilson_motor(2, 3)
    assert f70['ic_inf'] == pytest.approx(lo)
    assert f70['ic_sup'] == pytest.approx(hi)
    f60 = faixas[(0.6, 0.7)]
    assert f60['n'] == 1 and f60['acerto'] == pytest.approx(1.0)
    assert faixas[(0.0, 0.5)]['n'] == 0
    assert faixas[(0.0, 0.5)]['acerto'] is None


def test_por_agente(db):
    ops_decisao, ops_agente, ignoradas = _carrega(db)
    rel = cc.relatorio_calibracao(ops_decisao, ops_agente, ignoradas)
    por_agente = rel['por_agente']
    favor = por_agente['favor']
    assert favor['n'] == 4 and favor['wins'] == 3
    assert favor['acerto'] == pytest.approx(0.75)
    assert favor['conf_media'] == pytest.approx(0.8625)
    assert por_agente['analyst_technical']['n'] == 4
    assert por_agente['contra']['n'] == 2
    assert por_agente['contra']['acerto'] == pytest.approx(0.5)
    assert por_agente['analyst_news']['n'] == 1
    assert por_agente['timemachine']['n'] == 1
    # agente sem voto em decisao liquidada nao aparece (sem dados)
    assert 'analyst_volatility' not in por_agente
    assert 'risk_debate' not in por_agente
    assert rel['agentes_sem_dados'] == [
        'analyst_volatility', 'entry_timer', 'analyst_context_score',
        'synthesis', 'multiround_debate', 'risk_debate']


def _ops_grandes(n=120):
    ops = []
    for i in range(n):
        conf = 0.5 + (i % 5) * 0.1
        ops.append({'confidence': conf,
                    'result': 'win' if i % 2 == 0 else 'loss'})
    return ops


def test_ece_brier_por_faixa_valores_conhecidos(db):
    """ECE/Brier por faixa calculados a mao na fixture (4 decisoes:
    0.70 win, 0.725 loss, 0.7166667 win, 0.65 win)."""
    ops_decisao, ops_agente, ignoradas = _carrega(db)
    rel = cc.relatorio_calibracao(ops_decisao, ops_agente, ignoradas)
    faixas = {tuple(f['faixa']): f for f in rel['por_faixa']}
    f70 = faixas[(0.7, 0.8)]
    conf70 = (0.70 + 0.725 + 0.7166666666666667) / 3
    assert f70['ece'] == pytest.approx(abs(conf70 - 2 / 3) * 3 / 4)
    assert f70['brier'] == pytest.approx(
        ((0.70 - 1) ** 2 + (0.725 - 0) ** 2
         + (0.7166666666666667 - 1) ** 2) / 3)
    f60 = faixas[(0.6, 0.7)]
    assert f60['ece'] == pytest.approx(abs(0.65 - 1.0) * 1 / 4)
    assert f60['brier'] == pytest.approx((0.65 - 1) ** 2)
    assert faixas[(0.0, 0.5)]['ece'] is None
    assert faixas[(0.0, 0.5)]['brier'] is None
    # globais: ECE = soma das faixas; Brier = media sobre as 4 ops
    assert rel['ece_global'] == pytest.approx(f70['ece'] + f60['ece'])
    assert rel['brier_global'] == pytest.approx(
        ((0.70 - 1) ** 2 + (0.725 - 0) ** 2
         + (0.7166666666666667 - 1) ** 2 + (0.65 - 1) ** 2) / 4)


def test_avisos_amostra_minima_distinguem_limiares(db):
    """n=4: aviso de mapa (<100) E de split-half (<200); sem
    mapa/veredicto."""
    ops_decisao, ops_agente, ignoradas = _carrega(db)
    rel = cc.relatorio_calibracao(ops_decisao, ops_agente, ignoradas)
    assert rel['amostra_insuficiente'] is True
    assert rel['split_half_insuficiente'] is True
    codigos = [a['codigo'] for a in rel['avisos_amostra']]
    assert codigos == ['amostra_insuficiente_mapa',
                       'amostra_insuficiente_split_half']
    limites = {a['codigo']: a['limite'] for a in rel['avisos_amostra']}
    assert limites == {'amostra_insuficiente_mapa': 100,
                       'amostra_insuficiente_split_half': 200}
    assert all(a['n'] == 4 for a in rel['avisos_amostra'])
    assert rel['mapa_isotonico'] is None
    assert rel['estabilidade'] is None


def test_faixa_insuficiente_menor_que_30_e_exibida(db):
    """n=3 e n=1: faixa marcada insuficiente, mas continua exibida
    com n, ECE/Brier (nada escondido nem descartado)."""
    ops_decisao, ops_agente, ignoradas = _carrega(db)
    rel = cc.relatorio_calibracao(ops_decisao, ops_agente, ignoradas)
    faixas = {tuple(f['faixa']): f for f in rel['por_faixa']}
    assert len(rel['por_faixa']) == 5
    f70 = faixas[(0.7, 0.8)]
    assert f70['n'] == 3
    assert f70['amostra_insuficiente_faixa'] is True
    assert f70['ece'] is not None and f70['brier'] is not None
    f60 = faixas[(0.6, 0.7)]
    assert f60['n'] == 1
    assert f60['amostra_insuficiente_faixa'] is True
    assert f60['ece'] is not None and f60['brier'] is not None
    # md mostra a faixa e a marca
    md = cc._md(rel)
    assert '| 0.7000-0.8000 | 3 |' in md
    assert 'insuficiente' in md


def test_faixa_n30_limite_nao_marcada():
    """n=30 (limite): faixa NAO marcada insuficiente."""
    ops = [{'confidence': 0.65,
            'result': 'win' if i % 2 == 0 else 'loss'}
           for i in range(30)]
    rel = cc.relatorio_calibracao(ops, [], 0)
    faixas = {tuple(f['faixa']): f for f in rel['por_faixa']}
    f60 = faixas[(0.6, 0.7)]
    assert f60['n'] == 30
    assert f60['amostra_insuficiente_faixa'] is False
    assert f60['ece'] is not None and f60['brier'] is not None
    # as demais faixas (n=0) seguem marcadas
    assert faixas[(0.0, 0.5)]['amostra_insuficiente_faixa'] is True
    assert faixas[(0.8, 1.0)]['amostra_insuficiente_faixa'] is True


def test_faixa_n0_marcada_e_exibida(db):
    """n=0: faixa vazia marcada insuficiente e exibida (ECE/Brier
    None, como antes)."""
    ops_decisao, ops_agente, ignoradas = _carrega(db)
    rel = cc.relatorio_calibracao(ops_decisao, ops_agente, ignoradas)
    faixas = {tuple(f['faixa']): f for f in rel['por_faixa']}
    f00 = faixas[(0.0, 0.5)]
    assert f00['n'] == 0
    assert f00['amostra_insuficiente_faixa'] is True
    assert f00['ece'] is None and f00['brier'] is None
    assert len(rel['por_faixa']) == 5


def test_limites_globais_100_200_intactos():
    """O flag por faixa (30) nao muda os limites globais: mapa/
    veredito exigem 100, split-half exige 200. Com n=120 total e
    faixas de n=24, o global nao marca insuficiente, mas as faixas
    de n<30 sao marcadas."""
    from engine.data.calibracao_estabilidade import MIN_OPS_SPLIT
    from engine.data.confidence_calibration import MIN_OPS
    assert MIN_OPS == 100
    assert MIN_OPS_SPLIT == 200
    assert cc.MIN_OPS == 100
    assert cc.MIN_OPS_SPLIT == 200
    ops = _ops_grandes(120)
    rel = cc.relatorio_calibracao(ops, [], 0)
    assert rel['amostra_insuficiente'] is False
    assert rel['split_half_insuficiente'] is True
    assert [a['codigo'] for a in rel['avisos_amostra']] == [
        'amostra_insuficiente_split_half']
    assert rel['mapa_isotonico'] is not None
    faixas = {tuple(f['faixa']): f for f in rel['por_faixa']}
    assert faixas[(0.5, 0.6)]['n'] == 24
    assert faixas[(0.5, 0.6)]['amostra_insuficiente_faixa'] is True
    assert faixas[(0.8, 1.0)]['n'] == 48
    assert faixas[(0.8, 1.0)]['amostra_insuficiente_faixa'] is False
    assert faixas[(0.0, 0.5)]['n'] == 0
    assert faixas[(0.0, 0.5)]['amostra_insuficiente_faixa'] is True


def test_aviso_so_split_half_entre_100_e_200():
    """n=120: mapa/veredicto existem, mas so o aviso de split-half."""
    ops = _ops_grandes(120)
    rel = cc.relatorio_calibracao(ops, [], 0)
    assert rel['amostra_insuficiente'] is False
    assert rel['split_half_insuficiente'] is True
    assert [a['codigo'] for a in rel['avisos_amostra']] == [
        'amostra_insuficiente_split_half']
    assert rel['mapa_isotonico'] is not None
    assert rel['estabilidade'] is not None


def test_sem_avisos_com_amostra_grande():
    ops = _ops_grandes(250)
    rel = cc.relatorio_calibracao(ops, [], 0)
    assert rel['avisos_amostra'] == []
    assert rel['amostra_insuficiente'] is False
    assert rel['split_half_insuficiente'] is False
    assert rel['estabilidade']['desvio_split_half'] is not None
    assert rel['ece_global'] is not None
    assert rel['brier_global'] is not None


def test_md_traz_avisos_e_ece_brier(db, tmp_path):
    out = tmp_path / 's'
    assert cc.main(['--journal', str(db), '--saida', str(out)]) == 0
    md = (out / 'relatorio.md').read_text(encoding='utf-8')
    assert 'AVISO [amostra_insuficiente_mapa]' in md
    assert 'AVISO [amostra_insuficiente_split_half]' in md
    assert 'nao pode ser lida com N pequeno' in md
    assert 'ECE' in md and 'Brier' in md
    # md de amostra grande nao traz AVISO
    md_grande = cc._md(cc.relatorio_calibracao(_ops_grandes(250), [], 0))
    assert 'AVISO' not in md_grande
    assert 'Nenhum aviso' in md_grande


def test_mapa_isotonico_com_amostra():
    ops = _ops_grandes()
    rel = cc.relatorio_calibracao(ops, [], 0)
    assert rel['n_decisoes'] == 120
    assert rel['amostra_insuficiente'] is False
    assert rel['mapa_isotonico'] is not None
    assert rel['estabilidade'] is not None
    assert rel['estabilidade']['n'] == 120
    # n<200: split-half nao se aplica
    assert rel['estabilidade']['desvio_split_half'] is None


def test_cli_e_determinismo(db, tmp_path):
    out1, out2 = tmp_path / 's1', tmp_path / 's2'
    assert cc.main(['--journal', str(db), '--saida', str(out1)]) == 0
    assert cc.main(['--journal', str(db), '--saida', str(out2)]) == 0
    assert (out1 / 'relatorio.json').read_bytes() == (
        out2 / 'relatorio.json').read_bytes()
    assert (out1 / 'relatorio.md').read_bytes() == (
        out2 / 'relatorio.md').read_bytes()


def test_journal_ausente(tmp_path):
    assert cc.main(['--journal', str(tmp_path / 'nao-existe.db'),
                    '--saida', str(tmp_path / 's')]) == 1
