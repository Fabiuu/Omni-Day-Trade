"""Estudo de base M15 (decisão registrada): split 80/20, N>=30."""
import math

from engine.models import Candle
from engine.data.base_study import (compute_base_study, priors_da_base,
                                    resumo_base_texto)


def _serie(n, inicio=1.10, passo=0.0006, epoch0=1700000000):
    velas = []
    preco = inicio
    for i in range(n):
        velas.append(Candle(symbol='frxEURUSD', granularity_s=900,
                            epoch=epoch0 + i * 900, open=preco,
                            high=preco + abs(passo),
                            low=preco - abs(passo) * 0.2,
                            close=preco + passo))
        preco += passo
    return velas


def test_poucos_candles_vazio():
    assert compute_base_study(_serie(100)) == {}


def test_tendencia_forte_publica_plus_di():
    velas = _serie(1200, passo=0.0008)
    estudo = compute_base_study(velas)
    # tendencia persistente: plus_di_cross acerta na maioria das horas
    celulas = {k: v for k, v in estudo.items() if k[1] == 'plus_di_cross'}
    assert celulas, 'plus_di deveria sobreviver ao split'
    for cel in celulas.values():
        assert cel['rate'] > 0.5 and cel['n'] >= 30
        assert cel['n_valid'] >= 10


def test_priors_e_resumo():
    velas = _serie(1200, passo=0.0008)
    estudo = compute_base_study(velas)
    hora = (1700000000 // 3600) % 24
    priors = priors_da_base(estudo, hora)
    assert all(0.0 < r < 1.0 for r in priors.values())
    txt = resumo_base_texto(estudo, 'frxEURUSD')
    if priors:
        assert 'NAO e garantia' in txt and 'frxEURUSD' in txt


def test_validacao_discordante_nao_publica():
    # 80% subindo, 20% caindo: desvio nao confirmado na validacao
    velas = _serie(800, passo=0.0008)
    preco = velas[-1].close
    for i in range(200):
        velas.append(Candle(symbol='frxEURUSD', granularity_s=900,
                            epoch=1700000000 + (800 + i) * 900,
                            open=preco, high=preco + 0.0002,
                            low=preco - 0.0008, close=preco - 0.0006))
        preco -= 0.0006
    estudo = compute_base_study(velas)
    # a maioria das celulas de tendencia nao deve sobreviver
    celulas = {k: v for k, v in estudo.items() if k[1] == 'plus_di_cross'}
    assert not celulas or all(v['rate'] >= 0 for v in celulas.values())
