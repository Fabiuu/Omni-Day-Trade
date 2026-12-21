"""Sem limite de operacoes simultaneas: qualquer direcao/par."""
from engine.data.multi_par_politica import seleciona
from engine.application.reserva_plano import reservas_do_plano
from engine.execution.executor import slot_intent_key

def _c(s,d,conf=0.9): return {'symbol':s,'direction':d,'confianca':conf}

def test_muitas_opostas_mesmo_par_e_pares_diferentes():
    cand=[_c('frxEURUSD','CALL'),_c('frxEURUSD','PUT',0.89),
          _c('frxEURUSD','CALL',0.88),_c('frxEURUSD','PUT',0.87)]
    r=seleciona(cand,[{'symbol':'frxEURUSD','direction':'CALL'},
                      {'symbol':'frxEURUSD','direction':'PUT'}])
    assert len(r['aprovados'])==4 and r['recusados']==[]

def test_reservas_opostas_mesma_borda():
    planos=[{'symbol':'frxEURUSD','direction':d,'stake':1.0,'motivos':[]}
            for d in ('CALL','PUT','CALL','PUT')]
    r=reservas_do_plano(planos,cycle_id='c1')
    assert len(r['reservas'])==4
    assert len({q['proposal_id'] for q in r['reservas']})==4

def test_chave_por_decisao_sem_cadencia():
    a=slot_intent_key('eur',87300,900,1); b=slot_intent_key('eur',87300,900,2)
    assert a!=b and a==slot_intent_key('eur',87300,900,1)

def test_perna_repetida_mesma_moeda_liberada():
    cand=[_c('frxEURUSD','CALL'),_c('frxGBPUSD','CALL',0.89),_c('frxAUDUSD','CALL',0.88)]
    r=seleciona(cand,[])
    assert len(r['aprovados'])==3 and r['recusados']==[]
