"""v22x36f item 7: Atlas forca por moeda (25 pares) - contexto puro +
ajuste aditivo em pares sem USD; legado byte-identico sem o kwarg."""
import math

from engine.data.currency_strength import (MIN_PARES,
                                           currency_strength_context)
from engine.agents.forex_context_roles import atlas_context

E = 1800000000


def _snap(pairs, epoch, fator=1.001):
    return {p: {'epoch': epoch, 'close': 100.0 * fator} for p in pairs}


PARES = ('frxEURUSD', 'frxUSDJPY', 'frxGBPUSD', 'frxUSDCAD', 'frxEURJPY')


def test_strength_context_basico():
    prev = _snap(PARES, E, fator=1.0)
    curr = _snap(PARES, E + 60, fator=1.001)
    ctx = currency_strength_context(prev, curr)
    assert ctx['available'] is True and ctx['pairs'] == len(PARES)
    s = ctx['strengths']
    # EUR e base em EURUSD e EURJPY: forca positiva
    assert s['EUR'] > 0
    # USD e quote em EURUSD/GBPUSD e base em USDJPY/USDCAD: anula
    assert abs(s['USD']) < 1e-12
    # JPY quote nos dois pares: forca negativa
    assert s['JPY'] < 0


def test_strength_context_fail_closed():
    # poucos pares
    assert currency_strength_context(_snap(PARES[:3], E),
                                     _snap(PARES[:3], E + 60)) is None
    # 1 par com epoch divergente: grupo majoritario (4) segue valido
    prev = _snap(PARES, E)
    prev['frxEURUSD'] = {'epoch': E - 60, 'close': 100.0}
    assert currency_strength_context(prev, _snap(PARES, E + 60))['pairs'] == 4
    # menos de MIN_PARES alinhados = sem dado
    prev['frxUSDJPY'] = {'epoch': E - 60, 'close': 100.0}
    assert currency_strength_context(prev, _snap(PARES, E + 60)) is None
    # preco invalido no atual: o par e PULADO, os 4 validos seguem
    curr = _snap(PARES, E + 60)
    curr['frxEURUSD'] = {'epoch': E + 60, 'close': -1}
    assert currency_strength_context(_snap(PARES, E), curr)['pairs'] == 4
    # 2 pares invalidos: restam 3 < MIN_PARES = sem dado
    curr['frxUSDJPY'] = {'epoch': E + 60, 'close': float('nan')}
    assert currency_strength_context(_snap(PARES, E), curr) is None
    # curr nao avanca
    assert currency_strength_context(_snap(PARES, E), _snap(PARES, E)) is None


def _usd_indisponivel():
    return None


def test_atlas_par_sem_usd_legado_e_moeda():
    base_args = dict(enabled=True, usd_context=_usd_indisponivel(),
                     symbol='frxEURJPY', proposed_direction='CALL',
                     confidence=0.6, max_adjustment=0.05,
                     as_of_epoch=E + 120, max_age_s=300)
    # legado (sem currency_context): par sem USD = sem ajuste
    r = atlas_context(**base_args)
    assert r['reason'] == 'usd_not_in_pair' and r['adjustment'] == 0.0
    assert r['available'] is False
    # com forca por moeda: EUR forte (base) alinha com CALL
    ccy = {'available': True, 'as_of_epoch': E + 60,
           'previous_epoch': E,
           'strengths': {'EUR': 0.001, 'JPY': -0.001}}
    r = atlas_context(currency_context=ccy, **base_args)
    assert r['reason'] == 'currency_aligned'
    assert r['adjusted_confidence'] == 0.65
    # direcao oposta = ajuste negativo
    r = atlas_context(currency_context=ccy,
                      **dict(base_args, proposed_direction='PUT'))
    assert r['reason'] == 'currency_opposed'
    assert abs(r['adjusted_confidence'] - 0.55) < 1e-9
    # contexto obsoleto = legado sem ajuste
    velho = dict(ccy, as_of_epoch=E - 1000, previous_epoch=E - 1060)
    r = atlas_context(currency_context=velho, **base_args)
    assert r['reason'] == 'usd_not_in_pair' and r['adjustment'] == 0.0


def test_atlas_par_usd_inalterado_com_moeda():
    # par COM USD segue o caminho do proxy USD mesmo com currency_context
    usd = {'available': True, 'label': 'PROXY', 'return': 0.001,
           'as_of_epoch': E + 60, 'previous_epoch': E}
    ccy = {'available': True, 'as_of_epoch': E + 60,
           'previous_epoch': E,
           'strengths': {'USD': -0.01, 'JPY': 0.01}}
    r = atlas_context(enabled=True, usd_context=usd, symbol='frxUSDJPY',
                      proposed_direction='CALL', confidence=0.6,
                      max_adjustment=0.05, as_of_epoch=E + 120,
                      max_age_s=300, currency_context=ccy)
    assert r['reason'] == 'aligned' and r['adjusted_confidence'] == 0.65
