# v22x36f (registro, aprovado literal: "A >= 7 OU
# (A >= 6 e A+B >= 8). Segue no pacote."). A = votos direcionais
# disponiveis com conf>0 entre os 8 de direcao (9 votantes menos o
# Raiden/analyst_volatility, filtro que nunca vota direcao);
# B = abstencoes registradas (presenca, nunca voto). Tabela pinada
# aprovada (R = abstencao do Raiden; B conta TODAS as abstencoes):
# 1) 6 votos + R + 1 abstencao extra -> PASSA; 2) 6 votos + so R ->
# REPROVA; 3) 7 votos + R -> PASSA; 4) 7 votos sem R (falha) -> PASSA;
# 5) 8 votos sem abstencao -> PASSA; 6) 5 votos + R + 2 abst -> REPROVA;
# 7) 4 votos + 3 abst -> REPROVA (com o quorum 7 antigo PASSAVA).
import pytest
from engine.agents import directional_selection as ds
from engine.agents.directional_contract import AGENT_IDS
from test_directional_selection import S, W, record
from test_v22t_abstencao_quorum import _forex, _unav

RAIDEN = 'analyst_volatility'
# Roster real de direcao: os 9 VOTERS (inclui os 2 sombras, EXCLUI
# Tokei/entry_timer e Atlas/analyst_context_score) menos o Raiden = 8.
DIRECIONAIS = [a for a in AGENT_IDS
               if a not in (RAIDEN, 'entry_timer', 'analyst_context_score')]
assert len(DIRECIONAIS) == 8


def _cenario(votos, abstencoes=(), falhas=()):
    fora = {a for a, _ in list(abstencoes) + list(falhas)}
    livres = [a for a in DIRECIONAIS if a not in fora]
    entries = {a: record('CALL') for a in livres[:votos]}
    for a, code in abstencoes:
        entries[a] = _unav(code)
    for a, code in falhas:
        entries[a] = _unav(code)
    return _forex(entries)


R = (RAIDEN, 'abstain')


def test_caso1_seis_votos_mais_raiden_mais_uma_abstencao_passa():
    view = _cenario(6, abstencoes=[R, ('analyst_news', 'no_fresh_news')])
    assert view.result == 'CALL'
    assert dict(view.scores) == {'CALL': '6', 'PUT': '0'}


def test_caso2_seis_votos_mais_so_raiden_reprova():
    # Raiden sozinho NUNCA completa o quorum (o ponto ddecisão registrada).
    view = _cenario(6, abstencoes=[R])
    assert view.result == 'NO_TRADE_QUORUM'


def test_caso3_sete_votos_mais_raiden_passa():
    view = _cenario(7, abstencoes=[R])
    assert view.result == 'CALL'


def test_caso4_sete_votos_sem_raiden_passa():
    # piso puro A>=7 preserva a regra original de 18/11 mesmo sem
    # nenhuma abstencao registrada (Raiden falhou de verdade).
    view = _cenario(7, falhas=[(RAIDEN, 'timeout')])
    assert view.result == 'CALL'


def test_caso5_oito_votos_sem_abstencao_passa():
    view = _cenario(8, falhas=[(RAIDEN, 'timeout')])
    assert view.result == 'CALL'


def test_caso6_cinco_votos_mais_tres_abstencoes_reprova():
    view = _cenario(5, abstencoes=[R, ('analyst_news', 'no_fresh_news'),
                                   ('multiround_debate', 'collect_timeout')])
    assert view.result == 'NO_TRADE_QUORUM'


def test_caso7_quatro_votos_mais_tres_abstencoes_reprova():
    # caso patologico que a mudanca elimina: com o quorum 7 antigo,
    # 4 votos + 3 presencas = 7 PASSAVA com menos da metade dos
    # direcionais votando.
    view = _cenario(4, abstencoes=[R, ('analyst_news', 'no_fresh_news'),
                                   ('multiround_debate', 'collect_timeout')])
    assert view.result == 'NO_TRADE_QUORUM'
