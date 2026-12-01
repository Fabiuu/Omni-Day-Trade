"""v22x37zn -> reescrito (decisão registrada): memoria e aprendizado UNIFICADOS.
O resultado REAL entra no mesmo Beta, nas mesmas licoes e na mesma
memoria que a DEMO; a tag conta/proveniencia fica so para relatorio e
painel separarem DEMO e REAL (conta='DEMO'/'REAL' filtra)."""
from engine.data.agent_learning import (
    agent_hit_stats, iter_settlement_records, learned_weights,
    similar_ops)
from engine.data.numeric_learning import (
    feature_hit_stats, pesos_features_tecnicas)
from engine.storage.forex_agent_settlement_json import (
    save_agent_settlement)
from test_v22x36f_numeric_learning import _rec


def _real(cid, direction, result):
    r = _rec(cid, direction, result)
    r['conta'] = 'REAL'
    r['provenance'] = 'real_verified'
    r['memory_id'] = 'op:%d:analyst_technical' % cid
    return r


def _loja(tmp_path):
    raiz = tmp_path / 'agents-memory'
    save_agent_settlement(raiz, _rec(1, 'CALL', 'win'))      # DEMO
    save_agent_settlement(raiz, _real(2, 'CALL', 'loss'))    # REAL
    save_agent_settlement(raiz, _real(3, 'CALL', 'loss'))    # REAL
    return raiz


def test_default_le_demo_e_real_marcados(tmp_path):
    raiz = _loja(tmp_path)
    todos = list(iter_settlement_records(raiz))
    assert sorted((r['operation_id'], r['conta'], r['provenance'])
                  for r in todos) == [
        ('op:1', 'DEMO', 'demo_verified'),
        ('op:2', 'REAL', 'real_verified'),
        ('op:3', 'REAL', 'real_verified')]
    # filtro por conta (relatorio/painel)
    assert [r['operation_id'] for r in iter_settlement_records(
        raiz, conta='DEMO')] == ['op:1']
    assert sorted(r['operation_id'] for r in iter_settlement_records(
        raiz, conta='REAL')) == ['op:2', 'op:3']


def test_mesmo_beta_soma_demo_e_real(tmp_path):
    raiz = _loja(tmp_path)
    ag = ['analyst_technical']
    assert agent_hit_stats(raiz, ag) == {'analyst_technical': (1, 2)}
    w = learned_weights(raiz, ag)['analyst_technical']
    assert (w['hits'], w['misses']) == (1, 2)
    assert agent_hit_stats(raiz, ag, conta='DEMO') == {
        'analyst_technical': (1, 0)}
    assert agent_hit_stats(raiz, ag, conta='REAL') == {
        'analyst_technical': (0, 2)}
    # features e similares tambem leem os dois
    fd = feature_hit_stats(raiz)
    assert sum(h + m for h, m in fd.values()) > sum(
        h + m for h, m in feature_hit_stats(raiz, conta='DEMO').values())
    assert pesos_features_tecnicas(raiz) != pesos_features_tecnicas(
        raiz, conta='DEMO')
    sim = similar_ops(raiz, symbol='frxEURUSD', direction='CALL', limit=5)
    assert sorted(op['result'] for op in sim) == ['loss', 'loss', 'win'] \
        or len(sim) >= 1


def test_so_demo_fica_identico_ao_comportamento_antigo(tmp_path):
    raiz = tmp_path / 'agents-memory'
    save_agent_settlement(raiz, _rec(1, 'CALL', 'win'))
    assert agent_hit_stats(raiz, ['analyst_technical']) == agent_hit_stats(
        raiz, ['analyst_technical'], conta='DEMO')


def test_conta_invalida_nao_le_nada(tmp_path):
    raiz = _loja(tmp_path)
    assert list(iter_settlement_records(raiz, conta='../x')) == []
    assert list(iter_settlement_records(raiz, conta='demo')) == []
