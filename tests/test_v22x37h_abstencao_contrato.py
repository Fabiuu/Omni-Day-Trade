"""Contrato a3f93e8c (aprovado peldecisão registrada): excecao de agente
vira abstencao registrada. Prova: classe e fase logadas, alerta de
maioria, e nenhum gate pulado por causa da abstencao."""
import json
from pathlib import Path

from tests.test_v22x36zi_agent_error import (
    _orch, _coleta, _explode, _Mem)
import scripts.aceite_1_live_demo as runner

ROOT = Path(__file__).resolve().parent.parent


def test_abstencao_logada_com_classe_e_fase():
    orch = _orch()
    _explode(orch, 'analyst_technical', classe=KeyError)
    col = _coleta(orch, agent_timeout_s=5.0)
    assert col['agent_errors'] == {'analyst_technical': 'KeyError'}
    assert col['agent_error_fases'] == {'analyst_technical': 'com_timeout'}
    orch2 = _orch()
    _explode(orch2, 'analyst_volatility')
    col2 = _coleta(orch2)
    assert col2['agent_error_fases'] == {'analyst_volatility': 'sem_timeout'}
    assert 'private' not in repr(col) + repr(col2)


def test_alerta_de_maioria_grava_classe_e_fase_sem_texto_livre(tmp_path):
    erros = {'a': 'RuntimeError', 'b': 'KeyError'}
    runner._alerta_agentes(tmp_path, erros, {'a': 'com_timeout'})
    linha = json.loads(
        (tmp_path / 'invalid-responses.jsonl').read_text().splitlines()[0])
    assert linha['role'] == 'agentes'
    assert linha['body'] == (
        'agentes_maioria_falha a=RuntimeError@com_timeout b=KeyError')


def test_maioria_se_abstendo_nao_gera_voto_e_dispara_condicao_do_alerta():
    orch = _orch()
    orch.memory_context = _Mem()
    orch._memory_blocked = False
    nomes = ('analyst_technical', 'analyst_volatility', 'analyst_news',
             'multiround_debate', 'risk_debate', 'favor')  # frente 1: 6 de 10 = maioria
    for n in nomes:
        _explode(orch, n)
    col = _coleta(orch, agent_timeout_s=5.0)
    # mesma condicao do runner: erros*2 > registros
    assert len(col['agent_errors']) * 2 > len(col['records'])
    # abstencao nunca vira voto
    for n in nomes:
        r = col['records'][n]
        assert r['status'] == 'unavailable' and r['action'] is None


def test_abstencao_nao_pula_gate_nenhum():
    src = (ROOT / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    # a abstencao so RESTRINGE (REAL): nenhum gate a le.
    
    assert src.count('agent_errors') == 2  # coleta.get em maioria_abstida + alerta
    for gate in ('tokei', 'stake', 'payout', 'feed'):
        assert gate not in src[src.index('def _maioria_abstida'):
                               src.index('def _alerta_agentes')]


def test_log_agente_excecao_pilha_sem_segredo(tmp_path):
    orch = _orch()
    _explode(orch, 'analyst_technical')
    col = _coleta(orch, agent_timeout_s=5.0)
    runner._log_agentes_erro(tmp_path, col['agent_errors'],
                             col['agent_error_fases'],
                             col['agent_error_stacks'])
    txt = (tmp_path / 'invalid-responses.jsonl').read_text()
    assert 'private' not in txt and 'fixture-private' not in txt
    rec = json.loads(txt.splitlines()[0])
    corpo = json.loads(rec['body'])
    assert corpo['agente'] == 'analyst_technical'
    assert corpo['excecao'] == 'RuntimeError'
    assert corpo['fase'] == 'com_timeout'
    assert corpo['pilha'] and any(':_boom' in q for q in corpo['pilha'])


def test_maioria_abstida_demo_nao_bloqueia_real_bloqueia():
    col = {'agent_errors': {'a': 'X', 'b': 'Y'},
           'records': {'a': 1, 'b': 1, 'c': 1}}
    demo = dict(environment='demo', verified=True, account_type='demo')
    real = dict(environment='real', verified=True, account_type='real')
    assert runner._maioria_abstida(col) is True
    # DEMO: segue para quorum forcado/FALLBACK_FORCADO com os gates
    assert runner._bloqueia_maioria_abstida(col, demo) is False
    # REAL (ou conta nao verificada): maioria abstida bloqueia a ordem
    assert runner._bloqueia_maioria_abstida(col, real) is True
    assert runner._bloqueia_maioria_abstida(col, {}) is True
    # sem maioria abstida nada muda em nenhum perfil
    ok = {'agent_errors': {'a': 'X'}, 'records': {'a': 1, 'b': 1, 'c': 1}}
    assert runner._bloqueia_maioria_abstida(ok, real) is False
    assert runner._maioria_abstida({'records': {'a': 1}}) is False
    # fiacao: o quorum forcado DEMO nao depende de _maioria_abstida
    src = (ROOT / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert 'if _perfil_demo96_ativo(args, _conta_nq):' in src
    assert '_bloqueia_maioria_abstida(collected, auth)' in src
