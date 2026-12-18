import json
import time

from engine.data import agent_learning as al
from engine.storage.forex_agent_settlement_json import save_agent_settlement


def _registro(i):
    result = 'win' if i % 2 == 0 else 'loss'
    return dict(schema_version=1, memory_id=f'op:{i+1}:atlas', conta='DEMO',
                operation_id=f'op:{i+1}', contract_id=i + 1,
                cycle_id=f'ciclo-{i}', symbol='frxEURUSD',
                direction='CALL', decided_at=1800000000 + i,
                settled_at=1800000900 + i, result=result,
                profit=0.95 if result == 'win' else -1.0,
                agent='atlas', agent_kind='vote',
                vote={'direction': 'CALL', 'confidence': 0.8,
                      'rationale': 'x', 'status': 'available',
                      'reason_code': 'call'},
                control=None, provenance='demo_verified',
                code_hash='a' * 40)


def _loja(tmp_path, n):
    raiz = tmp_path / 'agents-memory'
    for i in range(n):
        save_agent_settlement(raiz, _registro(i))
    return raiz


def test_cache_byte_identico_e_invalida_com_nova_liquidacao(tmp_path):
    loja = _loja(tmp_path, 20)
    al.limpar_cache_registros()
    primeira = list(al.iter_settlement_records(loja, conta='DEMO'))
    segunda = list(al.iter_settlement_records(loja, conta='DEMO'))
    assert json.dumps(primeira, sort_keys=True) == json.dumps(segunda, sort_keys=True)
    segunda[0]['vote']['direction'] = 'PUT'
    terceira = list(al.iter_settlement_records(loja, conta='DEMO'))
    assert terceira[0]['vote']['direction'] == 'CALL'
    save_agent_settlement(loja, _registro(20))
    quarta = list(al.iter_settlement_records(loja, conta='DEMO'))
    assert len(quarta) == 21


def test_cache_3000_ops_mais_rapido_que_releitura(tmp_path):
    loja = _loja(tmp_path, 3000)
    al.limpar_cache_registros()
    t0 = time.perf_counter()
    fria = list(al.iter_settlement_records(loja, conta='DEMO'))
    fria_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    quente = list(al.iter_settlement_records(loja, conta='DEMO'))
    quente_ms = (time.perf_counter() - t0) * 1000
    assert len(fria) == len(quente) == 3000
    assert json.dumps(fria, sort_keys=True) == json.dumps(quente, sort_keys=True)
    # Margem larga anti-flake; medicao fina vai no relatorio da PR.
    assert quente_ms < fria_ms
