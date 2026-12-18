"""issue 61 item 11: selecao pura do melhor contrato 15min por EV."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.data.plano_borda import seleciona_contrato_15min


def _c(symbol='frxEURUSD', direction='CALL', duration_s=900,
       payout=1.8, confianca=0.6, **kw):
    return dict(symbol=symbol, direction=direction,
                duration_s=duration_s, payout=payout,
                confianca=confianca, **kw)


def test_melhor_ev_vence_maior_payout_sozinho():
    r = seleciona_contrato_15min([
        _c(symbol='frxEURUSD', payout=1.95, confianca=0.55),
        _c(symbol='frxGBPUSD', direction='PUT', payout=1.8,
           confianca=0.65)])
    assert r['motivo'] == 'melhor_ev'
    assert r['selecionado']['symbol'] == 'frxGBPUSD'
    assert abs(r['selecionado']['ev'] - (0.65 * 1.8 - 1)) < 1e-12
    assert abs(r['selecionado']['breakeven'] - 1 / 1.8) < 1e-12
    assert [x['symbol'] for x in r['ranking']] == [
        'frxGBPUSD', 'frxEURUSD']


def test_empate_deterministico():
    candidatos = [_c(symbol='frxGBPUSD'), _c(symbol='frxEURUSD')]
    a = seleciona_contrato_15min(candidatos)
    b = seleciona_contrato_15min(list(reversed(candidatos)))
    assert a == b
    assert a['selecionado']['symbol'] == 'frxEURUSD'


def test_so_15min_exato():
    for duracao in (300, 901, 900.0, True, '900', None):
        r = seleciona_contrato_15min([_c(duration_s=duracao)])
        assert r['selecionado'] is None, duracao
        assert r['recusados'][0]['motivo'] == 'duracao_nao_15min'


def test_invalidos_recusados():
    casos = [
        (_c(payout=0.8), 'payout_invalido'),
        (_c(payout='1.8'), 'payout_invalido'),
        (_c(payout=float('nan')), 'payout_invalido'),
        (_c(confianca=1.1), 'confianca_invalida'),
        (_c(confianca=-0.1), 'confianca_invalida'),
        (_c(confianca=True), 'confianca_invalida'),
        (_c(direction='HOLD'), 'direction_invalida'),
        (_c(symbol=''), 'symbol_invalido'),
    ]
    for candidato, motivo in casos:
        r = seleciona_contrato_15min([candidato])
        assert r['selecionado'] is None, candidato
        assert r['recusados'][0]['motivo'] == motivo, candidato
    assert seleciona_contrato_15min([])['motivo'] == \
        'sem_candidato_valido'
    assert seleciona_contrato_15min(None)['selecionado'] is None


def test_ev_nao_positivo_nao_seleciona():
    # confianca no breakeven exato: EV = 0, sem vantagem.
    r = seleciona_contrato_15min([_c(payout=2.0, confianca=0.5)])
    assert r['selecionado'] is None
    assert r['motivo'] == 'ev_nao_positivo'
    assert len(r['ranking']) == 1
    r = seleciona_contrato_15min([_c(payout=2.0, confianca=0.51)])
    assert r['selecionado'] is not None
