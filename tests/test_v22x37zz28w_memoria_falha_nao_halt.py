"""v22x37zz28w (decisão registrada): falha de memoria registra
agent_memory_persist_failed, a liquidacao segue settled, contador nos
logs, halt so com 3 falhas seguidas (zera no sucesso). O storage segue
fail-closed para chave de voto desconhecida."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scripts.aceite_1_live_demo as R  # noqa
from engine.storage.forex_agent_settlement_json import (  # noqa
    normalize_agent_settlement)

KW = dict(symbol='frxEURUSD', direction='CALL', decided_at=1, cid=7,
          result='won', profit=0.8, settled_at=2, code_hash='0' * 40)


@pytest.fixture(autouse=True)
def _zera():
    R._MEMORIA_FALHAS.update(seguidas=0, total=0)
    yield
    R._MEMORIA_FALHAS.update(seguidas=0, total=0)


def _core(monkeypatch, comportamento):
    chamadas = []

    def fake(work_root, **kw):
        chamadas.append(kw)
        r = comportamento(len(chamadas))
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(R, '_persist_agent_settlement_memories_core', fake)
    return chamadas


def test_falha_vira_log_e_retorna_vazio(monkeypatch, tmp_path):
    _core(monkeypatch, lambda n: ValueError('invalid_vote_keys'))
    logs = []
    out = R._persist_agent_settlement_memories(
        tmp_path, log_cycle=lambda **f: logs.append(f), **KW)
    assert out == []
    f = logs[0]
    assert f['gate_reason'] == 'agent_memory_persist_failed'
    assert f['memoria_motivo'] == 'ValueError:invalid_vote_keys'
    assert f['memoria_falhas_seguidas'] == 1
    assert f['memoria_falhas_total'] == 1


def test_terceira_seguida_sobe(monkeypatch, tmp_path):
    _core(monkeypatch, lambda n: ValueError('invalid_vote_keys'))
    logs = []
    lc = lambda **f: logs.append(f)  # noqa
    R._persist_agent_settlement_memories(tmp_path, log_cycle=lc, **KW)
    R._persist_agent_settlement_memories(tmp_path, log_cycle=lc, **KW)
    with pytest.raises(ValueError):
        R._persist_agent_settlement_memories(tmp_path, log_cycle=lc, **KW)
    assert [x['memoria_falhas_seguidas'] for x in logs] == [1, 2, 3]


def test_sucesso_zera_a_serie(monkeypatch, tmp_path):
    def comp(n):
        return ['ok'] if n == 3 else ValueError('x')
    _core(monkeypatch, comp)
    lc = lambda **f: None  # noqa
    for _ in range(2):
        R._persist_agent_settlement_memories(tmp_path, log_cycle=lc, **KW)
    assert R._persist_agent_settlement_memories(
        tmp_path, log_cycle=lc, **KW) == ['ok']
    assert R._MEMORIA_FALHAS['seguidas'] == 0
    assert R._MEMORIA_FALHAS['total'] == 2


def test_motivo_nao_vaza_dado_de_excecao_nao_value(monkeypatch, tmp_path):
    _core(monkeypatch, lambda n: OSError('/home/x/segredo=abc123'))
    logs = []
    R._persist_agent_settlement_memories(
        tmp_path, log_cycle=lambda **f: logs.append(f), **KW)
    assert logs[0]['memoria_motivo'] == 'OSError'


def test_campos_na_allowlist_do_log():
    src = Path(R.__file__).read_text(encoding='utf-8')
    for k in ("'memoria_motivo'", "'memoria_falhas_seguidas'",
              "'memoria_falhas_total'", "'pares_forcados'"):
        assert k in src


def test_storage_segue_fail_closed_chave_desconhecida():
    from tests.test_v22x37zz28u_vote_keys_export import _rec, XS
    voto = dict(direction='CALL', confidence=0.7, rationale='r',
                model='m', latency_s=1.0, status='available',
                reason_code=None, chave_que_nao_existe='x')
    with pytest.raises(ValueError, match='invalid_vote_keys'):
        normalize_agent_settlement(_rec('favor', voto), extra_symbols=XS)
