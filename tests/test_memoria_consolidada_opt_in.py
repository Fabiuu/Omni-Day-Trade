"""Opt-in ODT_MEMORIA_CONSOLIDADA=1: resumo diario por agente e por par,
derivado dos registros liquidados, gravado em agents-memory/consolidado e
lido junto da memoria normal. Default OFF = identico. Nunca apaga registro."""
import json

import scripts.aceite_1_live_demo as runner
from engine.data.agent_learning import (consolidado_diario,
                                        consolidado_para_prompt,
                                        grava_consolidado_diario)
from tests.test_v22x36f_learning import _loja, _rec

D1 = 1800000100          # 2027-01-15 UTC
D2 = D1 + 86400


def _registros():
    return [
        _rec(1, 'favor', 'CALL', 'CALL', 'win', settled=D1),
        _rec(2, 'favor', 'PUT', 'CALL', 'win', settled=D1),
        _rec(3, 'favor', 'CALL', 'CALL', 'win', settled=D2,
             symbol='frxGBPUSD'),
        _rec(4, 'contra', 'PUT', 'CALL', 'loss', settled=D2),
    ]


def test_consolidado_por_dia_agente_e_par(tmp_path):
    raiz = _loja(tmp_path, _registros())
    c = consolidado_diario(raiz, ['favor', 'contra'])
    assert c['2027-01-15']['favor']['frxEURUSD'] == [1, 1]
    assert c['2027-01-16']['favor']['frxGBPUSD'] == [1, 0]
    assert c['2027-01-16']['contra']['frxEURUSD'] == [1, 0]


def test_grava_idempotente_e_nao_toca_registros(tmp_path):
    raiz = _loja(tmp_path, _registros())
    antes = sorted(p.name for p in (raiz / 'DEMO').iterdir())
    c = consolidado_diario(raiz, ['favor', 'contra'])
    assert grava_consolidado_diario(raiz, c) == 2
    assert grava_consolidado_diario(raiz, c) == 0
    assert sorted(p.name for p in (raiz / 'DEMO').iterdir()) == antes
    doc = json.loads((raiz / 'consolidado' / '2027-01-15.json').read_text())
    assert doc['dia'] == '2027-01-15' and 'favor' in doc['agentes']


def test_para_prompt_prefere_o_par_e_cai_no_total():
    c = {'2027-01-15': {'favor': {'frxEURUSD': [1, 1],
                                  'frxGBPUSD': [3, 0]}}}
    assert consolidado_para_prompt(c, symbol='frxGBPUSD')[
        '2027-01-15']['favor'] == {'hits': 3, 'misses': 0}
    assert consolidado_para_prompt(c, symbol='frxUSDJPY')[
        '2027-01-15']['favor'] == {'hits': 4, 'misses': 1}


def test_runner_default_sem_campo_e_opt_in_com_campo(tmp_path, monkeypatch):
    _loja(tmp_path, _registros())
    monkeypatch.delenv('ODT_MEMORIA_CONSOLIDADA', raising=False)
    off = runner._resumo_resultados_memoria(tmp_path, 'frxEURUSD')
    assert 'consolidado_diario' not in off
    assert not (tmp_path / 'agents-memory' / 'consolidado').exists()
    monkeypatch.setenv('ODT_MEMORIA_CONSOLIDADA', '1')
    on = runner._resumo_resultados_memoria(tmp_path, 'frxEURUSD')
    assert on['consolidado_diario']['2027-01-15']['favor'] == {
        'hits': 1, 'misses': 1}
    assert (tmp_path / 'agents-memory' / 'consolidado'
            / '2027-01-15.json').is_file()
    # o resto do resumo segue identico ao default
    assert {k: v for k, v in on.items() if k != 'consolidado_diario'} == off


def test_consolidado_cabe_no_pacote_de_memoria():
    # 12 agentes x 3 dias x 25 pares nunca estoura: o prompt usa 1 linha
    # por agente/dia (par ou total).
    agentes = ['a%d' % i for i in range(12)]
    c = {'2027-01-%02d' % d: {a: {'frxEURUSD': [5, 3]} for a in agentes}
         for d in range(1, 11)}
    blob = json.dumps(consolidado_para_prompt(c, symbol='frxEURUSD'))
    assert len(blob.encode('utf-8')) < 2000


def test_pacote_grande_corta_o_consolidado_antes_dos_resultados():
    from engine.storage.forex_demo_memory_json import (
        DemoJsonRefusalMemoryContext)
    base = {'hit_stats': {'a': [1, 1]}}
    grande = dict(base, consolidado_diario={'d': {'x' * 10: {'hits': 1}
                                                  for _ in range(1)},
                                            'lixo': 'y' * 5000})
    ctx = DemoJsonRefusalMemoryContext(
        pre_snapshot=None, snapshot_sha256=None, live_summary=dict,
        results_summary=lambda: grande)
    pkg = ctx.package(role='r', scope={'symbol': 'frxEURUSD',
                                       'duration_s': 900},
                      decision_id='d1', as_of=1800000000)
    assert pkg['results'] == base
