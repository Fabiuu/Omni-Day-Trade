'''Snapshot de memoria DEMO: roundtrip atomico, validacao estrita, identidade e integridade.'''
import pytest

from engine.storage.forex_demo_memory_json import (
    normalize_memory_snapshot,
    save_memory_snapshot,
    load_memory_snapshot,
    snapshot_refusal_log,
    restore_refusal_log,
    snapshot_stream_stats,
    stats_from_snapshot,
)
from engine.application.forex_demo_refusal_log import create_demo_refusal_log


def test_roundtrip_recusas_atomico_e_reescrita(tmp_path):
    log = create_demo_refusal_log(enabled=True)
    log.record(reason='high_impact_news')
    log.record(reason='high_impact_news')
    log.record(reason='session_closed')
    snap = snapshot_refusal_log(log)
    assert snap['conta'] == 'DEMO' and snap['kind'] == 'refusals' and snap['schema_version'] == 1
    path1 = save_memory_snapshot(tmp_path, snap)
    bytes1 = path1.read_bytes()
    carregado = load_memory_snapshot(tmp_path, conta='DEMO', kind='refusals')
    assert carregado == snap
    reaberto = restore_refusal_log(carregado)
    assert reaberto.total() == 3 and reaberto.summary() == log.summary() and reaberto.authority == 'none'
    path2 = save_memory_snapshot(tmp_path, snap)
    assert path2 == path1 and path2.read_bytes() == bytes1  # reescrita idempotente
    alterado = snapshot_refusal_log(create_demo_refusal_log(enabled=True))  # vazio
    save_memory_snapshot(tmp_path, alterado)
    assert load_memory_snapshot(tmp_path, conta='DEMO', kind='refusals')['reasons'] == {}  # replace funciona, nao e append-only
    assert not (tmp_path / 'REAL').exists()


def test_roundtrip_stats_supervisor(tmp_path):
    snap = snapshot_stream_stats({'frames': 5, 'rejected': 2, 'reconnects': 1, 'went_live': True})
    assert snap['stats'] == {'frames': 5, 'rejected': 2, 'reconnects': 1}  # went_live nao vaza
    save_memory_snapshot(tmp_path, snap)
    carregado = load_memory_snapshot(tmp_path, conta='DEMO', kind='stream_stats')
    assert stats_from_snapshot(carregado) == {'frames': 5, 'rejected': 2, 'reconnects': 1}
    assert load_memory_snapshot(tmp_path, conta='DEMO', kind='refusals') is None  # kind ausente -> None


def test_validacao_estrita(tmp_path):
    base = {'schema_version': 1, 'kind': 'stream_stats', 'conta': 'DEMO', 'reasons': None, 'stats': {'frames': 1, 'rejected': 0, 'reconnects': 0}}
    with pytest.raises(ValueError, match='invalid_schema'): normalize_memory_snapshot(dict(base, schema_version=2))
    with pytest.raises(ValueError, match='invalid_conta'): normalize_memory_snapshot(dict(base, conta='REAL'))
    with pytest.raises(ValueError, match='invalid_kind'): normalize_memory_snapshot(dict(base, kind='trades'))
    with pytest.raises(ValueError, match='invalid_stats'): normalize_memory_snapshot(dict(base, stats={'frames': True, 'rejected': 0, 'reconnects': 0}))  # bool rejeitado
    with pytest.raises(ValueError, match='invalid_stats'): normalize_memory_snapshot(dict(base, stats={'frames': 1, 'rejected': 0}))
    rec = dict(base, kind='refusals', reasons={'high_impact_news': 1}, stats=None)
    with pytest.raises(ValueError, match='invalid_reasons'): normalize_memory_snapshot(dict(rec, reasons={'BAD REASON': 1}))
    with pytest.raises(ValueError, match='invalid_reasons'): normalize_memory_snapshot(dict(rec, reasons={'ok': 0}))
    with pytest.raises(ValueError, match='demo_refusal_log_required'): snapshot_refusal_log(object())
    with pytest.raises(ValueError, match='invalid_conta'): load_memory_snapshot(tmp_path, conta='REAL', kind='refusals')


def test_integridade_e_identidade(tmp_path):
    save_memory_snapshot(tmp_path, {'schema_version': 1, 'kind': 'stream_stats', 'conta': 'DEMO', 'reasons': None, 'stats': {'frames': 1, 'rejected': 0, 'reconnects': 0}})
    assert load_memory_snapshot(tmp_path, conta='DEMO', kind='refusals') is None  # kind sem arquivo -> None
    import json as _json
    trocado = _json.dumps({'schema_version': 1, 'kind': 'stream_stats', 'conta': 'DEMO', 'reasons': None, 'stats': {'frames': 1, 'rejected': 0, 'reconnects': 0}}).encode()
    (tmp_path / 'DEMO' / 'refusals.memory.json').write_bytes(trocado)
    with pytest.raises(ValueError, match='memory_identity_mismatch'): load_memory_snapshot(tmp_path, conta='DEMO', kind='refusals')  # conteudo de stats no arquivo de refusals
    (tmp_path / 'DEMO' / 'refusals.memory.json').write_bytes(_json.dumps({'schema_version': 1, 'kind': 'refusals', 'conta': 'DEMO', 'reasons': {'x' * 65: 1}, 'stats': None}).encode())
    with pytest.raises(ValueError, match='invalid_reasons'): load_memory_snapshot(tmp_path, conta='DEMO', kind='refusals')  # adulterado no disco falha
    grande = tmp_path / 'DEMO' / 'stream_stats.memory.json'; grande.write_bytes(b' ' * 32769)
    with pytest.raises(ValueError, match='memory_too_large'): load_memory_snapshot(tmp_path, conta='DEMO', kind='stream_stats')
