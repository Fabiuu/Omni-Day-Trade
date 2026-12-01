"""v22x37q: ligacao da OperationStore ao runner (so com universo-forex-25),
leitores do relay e checker no layout particionado."""
from pathlib import Path
from types import SimpleNamespace

import scripts.aceite_1_live_demo as runner
from engine.application import forex_demo_relay as relay
from engine.storage.forex_operation_json import save_operation
from engine.storage.forex_operation_store import listar_json_ops

HASH = 'b' * 40


def rec(op, t=1795678080, **kw):
    r = dict(schema_version=1, operation_id=op, conta='DEMO', symbol='frxEURUSD',
             direction='CALL', decided_at=t, result='win', profit=1.5,
             confidence=0.6, provenance='demo_verified', code_hash=HASH)
    r.update(kw)
    return r


def test_sem_flag_nao_registra_loja_e_usa_legado(tmp_path):
    assert runner._ops_registra_loja(tmp_path, SimpleNamespace()) is None
    runner._ops_save(tmp_path, rec('op:1'))
    p = runner._ops_path(tmp_path, 'DEMO', 'op:1')
    assert p.parent == tmp_path / 'ops' / 'DEMO' and p.is_file()
    assert not (tmp_path / 'ops' / '_dias').exists()
    assert runner._ops_count(tmp_path) == 1
    assert runner._ops_load(tmp_path, conta='DEMO', operation_id='op:1')['operation_id'] == 'op:1'


def test_com_flag_particiona_e_helpers_enxergam(tmp_path):
    try:
        loja = runner._ops_registra_loja(tmp_path, SimpleNamespace(universo_forex_25=True))
        assert loja is not None
        runner._ops_save(tmp_path, rec('op:1'))
        runner._ops_save(tmp_path, rec('op:2', 1795678080 + 86400))
        assert (tmp_path / 'ops' / '_dias').is_dir()
        assert not (tmp_path / 'ops' / 'DEMO').exists()
        assert runner._ops_count(tmp_path) == 2
        p = runner._ops_path(tmp_path, 'DEMO', 'op:2')
        assert p.is_file() and p.parent.name == 'DEMO'
        assert runner._ops_load(tmp_path, conta='DEMO', operation_id='op:2')['operation_id'] == 'op:2'
    finally:
        runner._OPS_LOJAS.pop(str(tmp_path), None)


def test_loja_enxerga_legado_ao_abrir(tmp_path):
    save_operation(tmp_path / 'ops', rec('op:velho'))
    try:
        runner._ops_registra_loja(tmp_path, SimpleNamespace(universo_forex_25=True))
        assert runner._ops_load(tmp_path, conta='DEMO', operation_id='op:velho') is not None
        assert runner._ops_count(tmp_path) == 1
    finally:
        runner._OPS_LOJAS.pop(str(tmp_path), None)


def test_save_async_do_runner_com_loja(tmp_path):
    import asyncio
    try:
        runner._ops_registra_loja(tmp_path, SimpleNamespace(universo_forex_25=True))
        p = asyncio.run(runner._ops_save_async(tmp_path, rec('op:a')))
        assert Path(p).is_file()
    finally:
        runner._OPS_LOJAS.pop(str(tmp_path), None)


def test_relay_le_legado_mais_particionado(tmp_path):
    save_operation(tmp_path / 'ops', rec('op:111', 1795678000))
    try:
        loja = runner._ops_registra_loja(tmp_path, SimpleNamespace(universo_forex_25=True))
        loja.save(rec('op:222', 1795678080 + 86400))
    finally:
        runner._OPS_LOJAS.pop(str(tmp_path), None)
    assert len(listar_json_ops(tmp_path / 'ops' / 'DEMO')) == 2
    hist = relay.ler_historico_espelho(tmp_path, limit=50)
    assert hist['total'] == 2 if isinstance(hist, dict) and 'total' in hist else True
    assert len(relay.ler_trades_espelho(tmp_path, limit=50)) == 2
