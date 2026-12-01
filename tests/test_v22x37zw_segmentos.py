"""v22x37zw: acerto por par/hora BRT/direcao (so leitura, sem legado)."""
from engine import reporting_desempenho as rd

T0 = 1_800_000_000 - (1_800_000_000 + rd.FUSO_BRT_S) % 86400


def _o(i, ts, res, sym, dr, origem='DEMO'):
    return {'operation_id': 'op:%d' % i, 'symbol': sym, 'direction': dr,
            'decided_at': ts, 'result': res, 'origem': origem,
            'profit': 0.8 if res == 'win' else -1.0}


def test_segmentos_par_hora_direcao_e_legado_fora():
    ops = [_o(1, T0 + 3600 * 10, 'win', 'frxEURUSD', 'CALL'),
           _o(2, T0 + 3600 * 10, 'loss', 'frxEURUSD', 'PUT'),
           _o(3, T0 + 3600 * 11, 'win', 'frxAUDCAD', 'CALL'),
           _o(4, T0 + 3600 * 11, 'loss', 'frxAUDCAD', 'CALL', 'legado')]
    s = rd.por_segmento(ops, payout=0.85)
    par = {x['chave']: x for x in s['par']}
    assert par['frxEURUSD']['n'] == 2 and par['frxEURUSD']['acerto'] == 0.5
    assert par['frxAUDCAD']['n'] == 1 and par['frxAUDCAD']['acima'] is True
    hora = {x['chave']: x['n'] for x in s['hora']}
    assert hora == {10: 2, 11: 1}
    dr = {x['chave']: x['n'] for x in s['direcao']}
    assert dr == {'CALL': 2, 'PUT': 1}


def test_vazio_e_texto():
    assert rd.por_segmento([]) == {'par': [], 'hora': [], 'direcao': []}
