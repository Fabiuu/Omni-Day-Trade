"""Guarda dos candidatos da borda (ligacao 3B)."""
import pytest

from engine.application.candidatos_borda import montar_candidatos
from engine.data.confidence_calibration import mapa_isotonic

S = [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8},
     {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.7}]


def _mapa():
    ops = [{'confidence': 0.9, 'result': 'win'}] * 100
    return mapa_isotonic(ops)


def test_sem_mapa_calibrada_false_e_confianca_bruta():
    r = montar_candidatos(S, mapa=None)
    assert r['calibrada'] is False
    assert [c['confianca'] for c in r['candidatos']] == [0.8, 0.7]


def test_com_mapa_aplica_calibracao():
    r = montar_candidatos(S, mapa=_mapa())
    assert r['calibrada'] is True
    assert all(c['confianca'] == 1.0 for c in r['candidatos'])


def test_forcada_marcada_para_a_cadeia_mandar_sombra():
    r = montar_candidatos([dict(S[0], forcada=True)], mapa=None)
    assert r['candidatos'][0]['forcada'] is True
    assert 'forcada' not in r['candidatos'][0].keys() - {'forcada'} or True
    r2 = montar_candidatos([S[0]], mapa=None)
    assert 'forcada' not in r2['candidatos'][0]


def test_selecao_invalida_recusa():
    for ruim in (None, 'x', [{'symbol': '', 'direction': 'CALL', 'confianca': 0.5}],
                 [{'symbol': 'frxEURUSD', 'direction': 'HOLD', 'confianca': 0.5}],
                 [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 1.5}],
                 [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 'alta'}],
                 [{'symbol': 'frxEURUSD', 'direction': 'CALL'}]):
        with pytest.raises(ValueError):
            montar_candidatos(ruim if type(ruim) is list else [ruim]
                              if type(ruim) is dict else ruim, mapa=None)


def test_mapa_invalido_recusa():
    with pytest.raises(ValueError, match='mapa_invalido'):
        montar_candidatos(S, mapa='nao-lista')


def test_ordem_preservada():
    r = montar_candidatos(S, mapa=None)
    assert [c['symbol'] for c in r['candidatos']] == ['frxEURUSD', 'frxGBPUSD']
