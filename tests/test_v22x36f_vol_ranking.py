# -*- coding: utf-8 -*-
"""v22x36f calibracao de volatilidade no ranking (decisão registrada, fila
13:48): fator REDUTOR [0.5,1.0] pela vol realizada da janela longa,
encolhido com meia forca; default None = ranking byte-identico."""
import math

import pytest

from engine.data.forex_pair_ranking import (fator_vol_ranking,
                                            rank_candidates)


def _returns(n=3000, amp=0.0005, amp_recente=None, recentes=1440):
    base = [amp if i % 2 else -amp for i in range(n)]
    if amp_recente is not None:
        base = base[:-recentes] + [
            amp_recente if i % 2 else -amp_recente
            for i in range(recentes)]
    return base


def test_fator_vol_neutro_quando_recente_menor_ou_igual():
    assert fator_vol_ranking(_returns()) == 1.0
    # vol recente MENOR = 1.0 (nunca promove)
    assert fator_vol_ranking(_returns(amp_recente=0.0001)) == 1.0


def test_fator_vol_reduz_com_meia_forca():
    import statistics
    r = _returns(amp_recente=0.002)
    vb = statistics.pstdev(r)
    vr = statistics.pstdev(r[-1440:])
    assert vr > vb  # recente mais volatil que a janela inteira
    f = fator_vol_ranking(r)
    assert f == pytest.approx(1.0 - 0.5 * (1.0 - vb / vr), abs=1e-9)
    # monotono: mais vol recente = fator menor
    f_menor = fator_vol_ranking(_returns(amp_recente=0.001))
    f_maior = fator_vol_ranking(_returns(amp_recente=0.004))
    assert f_maior < f < f_menor < 1.0
    # piso 0.5 em razao extrema
    f2 = fator_vol_ranking(_returns(amp_recente=0.05))
    assert 0.5 <= f2 < f_maior


def test_fator_vol_fail_closed_neutro():
    assert fator_vol_ranking(None) == 1.0
    assert fator_vol_ranking('lixo') == 1.0
    assert fator_vol_ranking([0.001] * 10) == 1.0
    assert fator_vol_ranking([0.0] * 3000) == 1.0  # base zero
    misto = [0.001, 'x', None, float('nan')] * 40
    assert fator_vol_ranking(misto) == 1.0
    assert fator_vol_ranking(_returns(), recentes='x') == 1.0


def test_rank_candidates_vol_aditivo_redutor():
    cands = [{'symbol': 'frxEURUSD', 'payout': 1.9, 'feed_ok': True},
             {'symbol': 'frxGBPUSD', 'payout': 1.9, 'feed_ok': True}]
    sem = rank_candidates(cands)
    com = rank_candidates(cands, vol={'frxEURUSD': 0.6})
    # default None = byte-identico
    assert rank_candidates(cands) == rank_candidates(cands, vol=None)
    assert rank_candidates(cands) == rank_candidates(cands, vol='lixo')
    # fator reduz so o par citado
    assert com[0]['symbol'] == 'frxGBPUSD'
    assert com[1]['score'] == pytest.approx(sem[0]['score'] * 0.6)
    # fator >= 1 NUNCA sobe o score (redutor-only)
    igual = rank_candidates(cands, vol={'frxEURUSD': 1.5})
    assert igual == sem
    igual2 = rank_candidates(cands, vol={'frxEURUSD': 1.0})
    assert igual2 == sem
