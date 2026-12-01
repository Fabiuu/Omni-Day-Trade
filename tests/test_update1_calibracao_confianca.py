"""update1 3B item 12: mapa isotonico de calibracao da confianca
(telemetria; nada muda decisao). PAV deterministico, amostra minima,
aplica() devolve bruta sem mapa e NUNCA inventa."""
from engine.data.confidence_calibration import aplica, mapa_isotonic


def _ops(pares):
    return [{'confidence': c, 'result': ('win' if y else 'loss')}
            for c, y in pares]


def test_amostra_insuficiente_sem_mapa():
    ops = _ops([(0.7, 1)] * 99)
    assert mapa_isotonic(ops) is None
    assert mapa_isotonic(ops, min_ops=99) is not None


def test_mapa_monotonico_e_cobre_intervalo():
    # 200 ops: conf 0.4 -> 40% acerto, conf 0.8 -> 80% acerto
    ops = _ops([(0.4, i % 10 < 4) for i in range(100)]
               + [(0.8, i % 10 < 8) for i in range(100)])
    m = mapa_isotonic(ops)
    assert m is not None and sum(d['n'] for d in m) == 200
    taxas = [d['taxa'] for d in m]
    assert taxas == sorted(taxas)
    assert abs(aplica(m, 0.4) - 0.4) < 1e-9
    assert abs(aplica(m, 0.8) - 0.8) < 1e-9
    for d in m:
        assert 0.0 <= d['conf_ini'] <= d['conf_fim'] <= 1.0


def test_pav_funde_violacao():
    # sequencia decrescente: tudo vira um degrau so na media global
    ops = _ops([(0.3, 1)] * 60 + [(0.9, 0)] * 60)
    m = mapa_isotonic(ops)
    assert len(m) == 1
    assert abs(m[0]['taxa'] - 0.5) < 1e-9
    assert m[0]['n'] == 120
    assert abs(aplica(m, 0.5) - 0.5) < 1e-9


def test_aplica_sem_mapa_devolve_bruta():
    assert aplica(None, 0.7) == 0.7
    assert aplica(None, 0.0) == 0.0


def test_aplica_nunca_inventa():
    for ruim in ('0.7', True, None, float('nan'), float('inf'), -0.1, 1.1):
        assert aplica(None, ruim) is None
        m = mapa_isotonic(_ops([(0.5, 1)] * 120))
        assert aplica(m, ruim) is None


def test_aplica_presa_em_zero_um():
    ops = _ops([(0.5, 1)] * 120)
    m = mapa_isotonic(ops)
    assert aplica(m, 0.5) == 1.0
    assert aplica(m, 0.01) == 1.0  # abaixo da amostra: degrau extremo
    ops0 = _ops([(0.5, 0)] * 120)
    m0 = mapa_isotonic(ops0)
    assert aplica(m0, 0.99) == 0.0


def test_lixo_nos_registros_ignorado():
    ops = _ops([(0.6, 1)] * 100) + [
        {'confidence': 'x', 'result': 'win'},
        {'confidence': True, 'result': 'win'},
        {'confidence': 0.9, 'result': 'push'},
        {'confidence': 2.0, 'result': 'win'},
        None, {}]
    m = mapa_isotonic(ops)
    assert sum(d['n'] for d in m) == 100
