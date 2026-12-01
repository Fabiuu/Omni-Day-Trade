# v22k (decisão registrada): o teto de passos do runner e detector de
# relogio PARADO, nao contagem absoluta. O runner de producao roda
# dias: 10.000 iteracoes com o relogio andando NAO param; relogio
# parado falha rapido.
import itertools

import scripts.aceite_1_live_demo as runner


def test_relogio_andando_dez_mil_iteracoes_nao_para():
    relogio = (passo * 0.25 for passo in itertools.count())
    guarda = runner._RelogioParado()
    for _ in range(10000):
        assert guarda.passo(next(relogio)) is False


def test_relogio_parado_falha_rapido():
    guarda = runner._RelogioParado(limite=200)
    assert guarda.passo(1000.0) is False
    for _ in range(200):
        assert guarda.passo(1000.0) is False
    assert guarda.passo(1000.0) is True


def test_avanco_do_relogio_zera_a_contagem():
    guarda = runner._RelogioParado(limite=3)
    assert guarda.passo(5.0) is False
    assert guarda.passo(5.0) is False
    assert guarda.passo(5.0) is False
    assert guarda.passo(5.0) is False
    assert guarda.passo(5.0) is True
    assert guarda.passo(6.0) is False
    assert guarda.passo(6.0) is False
    assert guarda.passo(6.0) is False
    assert guarda.passo(6.0) is False
    assert guarda.passo(6.0) is True


def test_primeira_leitura_nunca_acusa():
    guarda = runner._RelogioParado(limite=0)
    assert guarda.passo(0.0) is False
    assert guarda.passo(0.0) is True
