"""Guardas do item 1+16 rev4 (multi-par por borda + regra de pernas)."""
import pytest

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.data.multi_par_politica import (MAX_PARES_BORDA,
                                            conflito_pernas, pernas,
                                            seleciona)


def _c(sim, direcao, conf=0.7):
    return {'symbol': sim, 'direction': direcao, 'confianca': conf}


def test_pernas_forex():
    assert pernas('frxEURUSD', 'CALL') == {'EUR': 1, 'USD': -1}
    assert pernas('EURUSD', 'PUT') == {'EUR': -1, 'USD': 1}
    assert pernas('frxUSDJPY', 'CALL') == {'USD': 1, 'JPY': -1}


def test_pernas_helper_puro():
    # pernas() e helper puro de formato; a PROIBICAO do sintetico e
    # aplicada em seleciona() (15:16), testada abaixo
    assert pernas('R_100', 'CALL') is None
    assert pernas('EURUS', 'CALL') is None
    assert pernas('frxEURUSD', 'call') is None
    assert conflito_pernas(None, {'EUR': 1}) is None


def test_sintetico_proibido_recusado_nunca_aprovado_nunca_teto():
    # (o dono via assistente): R_100/sintetico PROIBIDO no Omni
    r = seleciona([_c('R_100', 'CALL', 0.99), _c('frxEURUSD', 'CALL'),
                   _c('frxAUDNZD', 'CALL'), _c('frxGBPCHF', 'CALL')], [])
    aprov = [c['symbol'] for c in r['aprovados']]
    assert 'R_100' not in aprov
    assert len(aprov) == 3  # os 3 forex reais entram; R_100 nunca entra
    sint = [x for x in r['recusados'] if x.get('symbol') == 'R_100']
    assert sint and sint[0]['motivo'] == 'sintetico_proibido'


def test_fora_do_universo_recusado():
    r = seleciona([_c('frxEURBTC', 'CALL'), _c('EURUSD', 'CALL')], [])
    motivos = {(x.get('symbol'), x['motivo']) for x in r['recusados']}
    assert ('frxEURBTC', 'simbolo_fora_do_universo') in motivos
    assert ('EURUSD', 'sintetico_proibido') in motivos  # sem prefixo = fora
    assert r['aprovados'] == []


def test_mesma_moeda_mesmo_sinal_bloqueia():
    # EURUSD CALL (+EUR,-USD) x GBPUSD CALL (+GBP,-USD): USD- repetido
    r = seleciona([_c('frxGBPUSD', 'CALL'), _c('frxEURUSD', 'CALL')], [])
    assert len(r['aprovados']) == 1
    assert r['recusados'][0]['motivo'] == 'perna_repetida'
    assert r['recusados'][0]['moeda'] == 'USD'


def test_sinais_opostos_na_moeda_nao_bloqueia():
    # EURUSD CALL (+EUR,-USD) x USDJPY PUT (-USD,+JPY): USD aparece - e -
    # -> conflito; EURUSD CALL x USDJPY CALL: -USD x +USD = ok
    r = seleciona([_c('frxEURUSD', 'CALL'), _c('frxUSDJPY', 'CALL')], [])
    assert len(r['aprovados']) == 2


def test_empilha_mesma_direcao_no_mesmo_par():
    # 2+ compras mesma direcao no mesmo par: permitidas, sem teto.
    r = seleciona([_c('frxEURUSD', 'CALL'), _c('frxEURUSD', 'CALL', 0.9),
                   _c('frxEURUSD', 'CALL', 0.8)],
                  [{'symbol': 'frxEURUSD', 'direction': 'CALL'}])
    assert len(r['aprovados']) == 3
    assert r['recusados'] == []


def test_direcao_oposta_no_mesmo_par_bloqueia():
    r = seleciona([_c('frxEURUSD', 'PUT')],
                  [{'symbol': 'frxEURUSD', 'direction': 'CALL'}])
    assert r['aprovados'] == []
    assert r['recusados'][0]['motivo'] == 'direcao_oposta_par'
    # Na mesma borda: CALL aprovado bloqueia PUT seguinte do par.
    r = seleciona([_c('frxEURUSD', 'CALL'), _c('frxEURUSD', 'PUT', 0.9)],
                  [])
    assert len(r['aprovados']) == 1
    assert r['recusados'][0]['motivo'] == 'direcao_oposta_par'


def test_sem_teto_contando_ativos_aprova_todos():
    # Sem teto numerico: 1 ativo + 3 candidatos de pernas compativeis
    # = 4 posicoes; nenhum recusado por quantidade.
    ativos = [{'symbol': 'frxEURUSD', 'direction': 'CALL'}]
    cand = [_c('frxAUDNZD', 'CALL'), _c('frxGBPCHF', 'CALL'),
            _c('frxUSDMXN', 'CALL')]
    r = seleciona(cand, ativos)
    assert len(r['aprovados']) == 3
    assert r['recusados'] == []


def test_default_e_o_universo_inteiro_sem_corte_por_quantidade():
    assert MAX_PARES_BORDA == len(FOREX_UNIVERSE_20261112)
    ativos = [{'symbol': 'frxUSDPLN', 'direction': 'CALL'}]
    cand = [_c('frxEURCHF', 'CALL', 0.95), _c('frxGBPJPY', 'CALL', 0.9),
            _c('frxAUDCAD', 'CALL', 0.85), _c('frxNZDUSD', 'CALL', 0.8)]
    r = seleciona(cand, ativos)
    assert len(r['aprovados']) == 4  # 4 novos + 1 ativo, acima do teto antigo
    assert r['recusados'] == []


def test_prioridade_confianca():
    r = seleciona([_c('frxAUDNZD', 'CALL', 0.6),
                   _c('frxGBPCHF', 'CALL', 0.9)], [])
    assert [c['symbol'] for c in r['aprovados']] == ['frxGBPCHF',
                                                     'frxAUDNZD']


def test_conflito_com_ativo():
    ativos = [{'symbol': 'frxEURUSD', 'direction': 'CALL'}]
    r = seleciona([_c('frxGBPUSD', 'CALL')], ativos)
    assert r['aprovados'] == []
    assert r['recusados'][0]['moeda'] == 'USD'


def test_invalidos_auditados_sem_derrubar():
    r = seleciona([_c('frxEURUSD', 'CALL'), None, {'symbol': 'x'},
                   _c('frxEURUSD', 'LADO'), 'lixo'], None)
    assert len(r['aprovados']) == 1
    motivos = [x['motivo'] for x in r['recusados']]
    assert motivos.count('candidato_invalido') == 3   # None, 'lixo', direcao LADO
    assert motivos.count('sintetico_proibido') == 1   # {'symbol': 'x'}


def test_max_pares_invalido_fail_closed():
    with pytest.raises(ValueError):
        seleciona([], [], max_pares=0)
    with pytest.raises(ValueError):
        seleciona([], [], max_pares=3.5)
