"""Medicao offline das issues 372 e 432 (scripts/medicao_issues_372_432)."""
import json
import sqlite3

from scripts.medicao_issues_372_432 import (
    conta_372, ordem_432_cycle, ordem_432_journal)


def _linhas(*eventos):
    return [json.dumps(e) for e in eventos]


def test_372_conta_afetados_e_breakeven():
    linhas = _linhas(
        {'gate_reason': 'payout_conf_ausente', 'symbol': 'frxEURUSD',
         'payout': 2.0, 'confianca_exigida': 0.5, 'sombra_vetaria': True},
        {'gate_reason': 'payout_conf_ausente', 'symbol': 'frxEURUSD',
         'payout': 1.25, 'confianca_exigida': 0.8, 'sombra_vetaria': True},
        {'gate_reason': 'payout_conf_insuficiente', 'symbol': 'frxGBPUSD'},
        {'gate_reason': 'outro_motivo'},
    ) + ['linha quebrada']
    out = conta_372(linhas)
    assert out['payout_conf_ausente'] == 2
    assert out['payout_conf_insuficiente'] == 1
    assert out['pct_ausente_sobre_gate'] == 66.67
    assert out['ausente_por_simbolo'] == {'frxEURUSD': 2}
    assert out['payout_medio_ausente'] == 1.625
    # media de 1/2.0 e 1/1.25
    assert out['breakeven_medio_ausente'] == 0.65
    assert out['confianca_exigida_media'] == 0.65
    amostra = out['amostra_criterio_proposto']
    assert amostra == {'alvo': 100, 'afetados': 2,
                       'atingido': False, 'adotado': False}


def test_372_sem_eventos_nao_inventa():
    out = conta_372([])
    assert out['payout_conf_ausente'] == 0
    assert out['pct_ausente_sobre_gate'] is None
    assert out['breakeven_medio_ausente'] is None


def test_432_cycle_ordem_e_inversao():
    linhas = _linhas(
        {'gate_reason': 'recibo_compra', 'symbol': 'frxEURUSD',
         'mono_ns': 30},
        {'gate_reason': 'resumo_ciclo', 'mono_ns': 10},
        {'gate_reason': 'stop_dono', 'mono_ns': 20},
        {'gate_reason': 'sem_mono'},
    )
    out = ordem_432_cycle(linhas)
    assert out['linhas_com_mono_ns'] == 3
    assert out['linhas_sem_mono_ns'] == 1
    assert out['inversoes_adjacentes'] == 1
    assert [r['gate_reason'] for r in out['sequencia_relevante']] == [
        'stop_dono', 'recibo_compra']


def test_432_journal_somente_leitura(tmp_path):
    db = tmp_path / 'omni.db'
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE journal (id INTEGER PRIMARY KEY, '
                 'ts INTEGER NOT NULL, kind TEXT NOT NULL, '
                 'payload TEXT NOT NULL)')
    conn.executemany(
        'INSERT INTO journal VALUES (?, ?, ?, ?)',
        [(1, 1, 'liquidacao', json.dumps({'_mono_ns': 50})),
         (2, 2, 'stop', json.dumps({'_mono_ns': 40})),
         (3, 3, 'revisao_semanal', json.dumps({}))])
    conn.commit()
    conn.close()
    out = ordem_432_journal(str(db))
    assert out['linhas_journal'] == 3
    assert out['com_mono_ns'] == 2
    assert out['sem_mono_ns'] == 1
    assert out['inversoes_adjacentes'] == 1
    assert [r['kind'] for r in out['sequencia_relevante']] == [
        'stop', 'liquidacao']


def test_372_criterio_sem_desfecho_inventado():
    linhas = _linhas(
        {'gate_reason': 'payout_conf_ausente', 'symbol': 'frxEURUSD',
         'payout': 1.85, 'confianca_exigida': 0.54, 'sombra_vetaria': True})
    criterio = conta_372(linhas)['criterio']
    assert criterio['adotado'] is False
    assert criterio['amostra_minima_atingida'] is False
    assert criterio['pct_afetados_medido'] is True
    assert criterio['breakeven_medido'] is True
    # sem chave evento->liquidacao: None declarado, nunca numero
    assert criterio['desfecho_dos_que_seriam_vetados'] is None
    assert criterio['decisao_pendente_do_dono'] is True


def test_432_prova_campo_completa_e_incompleta():
    completa = ordem_432_cycle(_linhas(
        {'gate_reason': 'recibo_compra', 'mono_ns': 10},
        {'gate_reason': 'stop_dono', 'mono_ns': 20},
        {'gate_reason': 'liquidacao', 'mono_ns': 30}))
    assert completa['prova_campo'] == {
        'tem_recibo': True, 'tem_stop': True, 'tem_liquidacao': True,
        'ordem_monotonica': True, 'completa': True}
    # sem STOP a corrida nao foi provada; inversao tambem reprova
    sem_stop = ordem_432_cycle(_linhas(
        {'gate_reason': 'recibo_compra', 'mono_ns': 10},
        {'gate_reason': 'liquidacao', 'mono_ns': 20}))
    assert sem_stop['prova_campo']['completa'] is False
    invertida = ordem_432_cycle(_linhas(
        {'gate_reason': 'recibo_compra', 'mono_ns': 30},
        {'gate_reason': 'stop_dono', 'mono_ns': 20},
        {'gate_reason': 'liquidacao', 'mono_ns': 10}))
    assert invertida['prova_campo']['ordem_monotonica'] is False
    assert invertida['prova_campo']['completa'] is False
