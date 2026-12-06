"""update1 item 12: estabilidade da calibracao confianca x acerto.

Prova o que o checklist marcava como nao provado: com amostra
suficiente, o mapa isotonico e ESTAVEL (split-half fora da amostra)
e os valores calibrados batem com o acerto medido (medidor). Sem
amostra minima nao ha veredito. Telemetria: nada aqui muda decisao.
"""
import json

from engine import reporting_desempenho as rd
from engine.application import forex_demo_relay as relay
from engine.data.calibracao_estabilidade import (
    FAIXAS, valida_calibracao)


def _ops(padrao):
    """padrao: [(confianca, n, wins)] -> ops na ordem dada."""
    out = []
    for conf, n, wins in padrao:
        for i in range(n):
            out.append({'confidence': conf,
                        'result': 'win' if i < wins else 'loss'})
    return out


def test_faixas_iguais_as_do_medidor():
    assert FAIXAS == rd.FAIXAS


def test_sem_amostra_minima_sem_veredito():
    assert valida_calibracao(_ops([(0.7, 99, 70)])) is None
    assert valida_calibracao([]) is None
    assert valida_calibracao(None) is None


def test_estavel_amostra_grande_taxa_conhecida():
    # 200 ops: 0.6 -> 60%, 0.8 -> 80%, igual nas duas metades.
    ops = _ops([(0.6, 50, 30), (0.8, 50, 40),
                (0.6, 50, 30), (0.8, 50, 40)])
    v = valida_calibracao(ops)
    assert v is not None and v['n'] == 200
    assert v['desvio_split_half'] == 0.0
    assert v['desvio_medidor'] == 0.0
    assert v['estavel'] is True


def test_entre_100_e_199_so_medidor_split_half_none():
    ops = _ops([(0.7, 100, 70)])
    v = valida_calibracao(ops)
    assert v is not None and v['n'] == 100
    assert v['desvio_split_half'] is None
    assert v['desvio_medidor'] == 0.0
    assert v['estavel'] is True


def test_deriva_split_half_detecta_instavel():
    # primeira metade 100 wins em 0.7, segunda 100 losses em 0.7:
    # o medidor (amostra cheia) nao ve nada (0.5 = 0.5), mas o
    # split-half ve 1.0 de desvio -> instavel.
    ops = _ops([(0.7, 100, 100), (0.7, 100, 0)])
    v = valida_calibracao(ops)
    assert v is not None and v['n'] == 200
    assert v['desvio_split_half'] == 1.0
    assert v['desvio_medidor'] == 0.0
    assert v['estavel'] is False


def test_nao_monotono_medidor_detecta_instavel():
    # 0.6 -> 80%, 0.7 -> 50%: o PAV funde num degrau so (0.65) e o
    # medidor ve 0.15 de desvio nas duas faixas -> instavel. O
    # split-half nao ve nada (as metades sao iguais) -> 0.0.
    ops = _ops([(0.6, 50, 40), (0.7, 50, 25),
                (0.6, 50, 40), (0.7, 50, 25)])
    v = valida_calibracao(ops)
    assert v is not None and v['n'] == 200
    assert v['desvio_split_half'] == 0.0
    assert abs(v['desvio_medidor'] - 0.15) < 1e-9
    assert v['estavel'] is False


def test_lixo_ignorado_e_tolerancia_respeitada():
    ops = _ops([(0.7, 100, 70)]) + [
        {'confidence': 'x', 'result': 'win'},
        {'confidence': 0.9, 'result': 'push'},
        None, {}]
    v = valida_calibracao(ops)
    assert v is not None and v['n'] == 100
    assert v['estavel'] is True
    # tolerancia 0.0: qualquer desvio > 0 reprova (o medidor aqui e 0.0)
    assert valida_calibracao(ops, tolerancia=0.0)['estavel'] is True
    ops2 = _ops([(0.6, 50, 40), (0.7, 50, 25),
                 (0.6, 50, 40), (0.7, 50, 25)])
    assert valida_calibracao(ops2, tolerancia=0.20)['estavel'] is True
    assert valida_calibracao(ops2, tolerancia=0.10)['estavel'] is False


def _espelhos(tmp_path, ops):
    """Grava ops como espelhos JSON em ops/DEMO/ (fonte do medidor)."""
    d = tmp_path / 'ops' / 'DEMO'
    d.mkdir(parents=True)
    for i, op in enumerate(ops):
        (d / ('op%04d.json' % i)).write_text(json.dumps(dict(
            op, decided_at=1701388800 + i, conta='DEMO')),
            encoding='utf-8')


def test_relay_sem_ops_chave_none(tmp_path):
    relay._DESEMP_CACHE.clear()
    relay._CALIB_ESTAB_CACHE.clear()
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0)
    assert st['calibracao_estabilidade'] is None
    assert st['ts_epoch'] == 1795411200  # status segue montado


def test_relay_com_ops_publica_veredito(tmp_path):
    relay._DESEMP_CACHE.clear()
    relay._CALIB_ESTAB_CACHE.clear()
    _espelhos(tmp_path, _ops([(0.6, 50, 30), (0.8, 50, 40),
                              (0.6, 50, 30), (0.8, 50, 40)]))
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0)
    v = st['calibracao_estabilidade']
    assert v is not None and v['estavel'] is True and v['n'] == 200
    assert v['desvio_split_half'] == 0.0
    assert v['desvio_medidor'] == 0.0


def test_relay_com_ops_insuficientes_chave_none(tmp_path):
    relay._DESEMP_CACHE.clear()
    relay._CALIB_ESTAB_CACHE.clear()
    _espelhos(tmp_path, _ops([(0.7, 50, 35)]))
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0)
    assert st['calibracao_estabilidade'] is None
