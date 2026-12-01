"""anti_overfit fase 1: encolhe pesos para 1.0 quando o recente diverge do
historico; so modula; OFF por padrao; registro de cada encolhimento."""
import itertools

import pytest

from engine.application import forex_demo_anti_overfitting as ao
from engine.data.numeric_learning import (
    confidence_ajustada, feature_hit_stats, pesos_features_tecnicas)
from test_v22x36f_numeric_learning import _rec, _loja


def _p(w, h, m):
    return {'weight': w, 'hits': h, 'misses': m}


def test_sem_divergencia_pesos_iguais():
    pesos = {'ema_cross': _p(1.5, 60, 40)}
    assert ao.encolhimentos(pesos, {'ema_cross': (30, 20)}) == []
    assert ao.modula_pesos(pesos, {'ema_cross': (30, 20)}) == pesos


def test_divergencia_encolhe_para_1_e_registra_z():
    pesos = {'ema_cross': _p(1.6, 70, 30)}
    rec = {'ema_cross': (10, 40)}
    reg = ao.encolhimentos(pesos, rec)
    assert len(reg) == 1 and reg[0]['feature'] == 'ema_cross'
    assert reg[0]['w_antes'] == 1.6 and reg[0]['w_depois'] == 1.3
    assert reg[0]['z'] < -1.64
    novo = ao.modula_pesos(pesos, rec)
    assert novo['ema_cross']['weight'] == 1.3
    assert novo['ema_cross']['hits'] == 70 and pesos['ema_cross']['weight'] == 1.6


def test_amostra_pequena_nao_encolhe():
    pesos = {'f': _p(1.8, 10, 5)}
    assert ao.encolhimentos(pesos, {'f': (0, 30)}) == []
    pesos = {'f': _p(1.8, 70, 30)}
    assert ao.encolhimentos(pesos, {'f': (0, 10)}) == []


def test_piso_teto_grade_nunca_cruza_1_e_confianca_presa():
    for w, (h, m), (hr, mr) in itertools.product(
            (0.5, 0.8, 1.0, 1.4, 2.0), ((70, 30), (30, 70), (50, 50)),
            ((5, 45), (45, 5), (25, 25))):
        pesos = {'ema_cross': _p(w, h, m)}
        novo = ao.modula_pesos(pesos, {'ema_cross': (hr, mr)})
        w2 = novo['ema_cross']['weight']
        assert min(w, 1.0) <= w2 <= max(w, 1.0)
        assert 0.5 <= w2 <= 2.0
        c = confidence_ajustada(0.8, {'ema_cross': 1}, novo)
        assert 0.3 <= c <= 0.9


def test_entrada_invalida_devolve_vazio_e_pesos():
    assert ao.encolhimentos(None, {}) == []
    assert ao.encolhimentos({'f': _p(1.5, 60, 40)}, {'f': 'x'}) == []
    assert ao.modula_pesos(None, {}) is None


def test_ultimas_n_conta_so_as_mais_novas_e_none_e_legado(tmp_path):
    antigos = [_rec(1000 + i, 'CALL', 'win', settled=1800000000 + i) for i in range(30)]
    novos = [_rec(2000 + i, 'CALL', 'loss', settled=1800100000 + i) for i in range(25)]
    raiz = _loja(tmp_path, antigos + novos)
    todos = feature_hit_stats(raiz)
    assert feature_hit_stats(raiz, ultimas_n=None) == todos
    rec = feature_hit_stats(raiz, ultimas_n=25)
    assert rec['ema_cross'] == (0, 25)
    assert todos['ema_cross'] == (30, 25)


def test_flag_off_nao_chama_modula_e_on_chama(tmp_path, monkeypatch):
    from scripts.aceite_1_live_demo import _wrap_numeric_learning
    chamadas = []
    real = ao.modula_pesos
    monkeypatch.setattr(ao, 'modula_pesos', lambda *a, **k: (chamadas.append(1), real(*a, **k))[1])
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    monkeypatch.delenv('ODT_ANTI_OVERFIT', raising=False)
    _wrap_numeric_learning([], tmp_path)
    assert chamadas == []
    monkeypatch.setenv('ODT_ANTI_OVERFIT', '1')
    _wrap_numeric_learning([], tmp_path)
    assert chamadas == [1]


def test_falha_no_modula_mantem_pesos_originais(tmp_path, monkeypatch):
    from scripts.aceite_1_live_demo import _wrap_numeric_learning
    monkeypatch.setattr(ao, 'modula_pesos', lambda *a, **k: 1 / 0)
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    monkeypatch.setenv('ODT_ANTI_OVERFIT', '1')
    assert _wrap_numeric_learning([], tmp_path) == []
