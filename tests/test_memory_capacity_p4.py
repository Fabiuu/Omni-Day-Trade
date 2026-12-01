import json
import os
import sqlite3

import pytest

from engine.agents.memory_capacity import (
    archive_month, backup_online, list_archives, measure_capacity,
    restore_to, telemetry, verify_backup)
from engine.agents.memory_ledger import MemoryLedger

SCOPE = {'symbol': 'R_100', 'provenance_class': 'deriv_demo_broker'}
T0 = 1_700_000_000  # 2023-11-14 UTC


def _ledger(tmp_path, n=50, span_days=10, name='l.sqlite'):
    t = [T0]
    led = MemoryLedger(sqlite3.connect(str(tmp_path / name)),
                       clock=lambda: t[0])
    for i in range(n):
        t[0] = T0 + int(i * span_days * 86400 / max(n, 1))
        led.capture_decision(
            operation_id=f'op{i}', scope=dict(SCOPE),
            snapshot={'direction': 'CALL', 'regime': 'trend'},
            votes=[{'agent_id': 'a1', 'approve': True, 'confidence': 0.5,
                    'rationale': 'x', 'round_id': 0, 'shadow': False}],
            decided_ts=t[0])
    return led


def test_capacidade_projeta_por_frequencia_observada(tmp_path):
    r = measure_capacity(_ledger(tmp_path, 50, 10))
    assert r['operations'] == 50 and r['allocated_bytes_per_operation_estimate'] > 0
    assert r['ops_per_day_observed'] == pytest.approx(5.0, rel=0.1)
    assert r['projection_bytes_estimate'] > 0


def test_capacidade_sem_janela_ou_sem_ops_e_indisponivel(tmp_path):
    r = measure_capacity(_ledger(tmp_path, 5, 0, 'b.sqlite'))
    assert r['projection_bytes_estimate'] is None
    assert r['projection_reason'] == 'observed_span_too_short'
    t = [T0]
    vazio = MemoryLedger(sqlite3.connect(':memory:'), clock=lambda: t[0])
    r0 = measure_capacity(vazio)
    assert r0['allocated_bytes_per_operation_estimate'] is None
    assert r0['projection_reason'] == 'no_operations'


def test_backup_restore_testado_e_nao_sobrescreve(tmp_path):
    led = _ledger(tmp_path)
    m = backup_online(led, str(tmp_path / 'bk'))
    mp = m['path'] + '.manifest.json'
    v = verify_backup(mp)
    assert v['ok'] and v['hash_ok'] and v['counts_ok'] and v['integrity'] == 'ok'
    tgt = str(tmp_path / 'restored.sqlite')
    r = restore_to(mp, tgt)
    assert r['restored'] is True
    novo = MemoryLedger(sqlite3.connect(tgt))
    assert novo.stats()['decision_snapshots'] == 50
    with pytest.raises(FileExistsError):
        restore_to(mp, tgt)
    # original intacto
    assert led.stats()['decision_snapshots'] == 50


def test_backup_corrompido_reprova_e_nao_restaura(tmp_path):
    led = _ledger(tmp_path)
    m = backup_online(led, str(tmp_path / 'bk'))
    with open(m['path'], 'r+b') as f:
        f.seek(2000)
        f.write(b'\x00corrompido\x00')
    mp = m['path'] + '.manifest.json'
    assert verify_backup(mp)['ok'] is False
    assert restore_to(mp, str(tmp_path / 'x.sqlite'))['restored'] is False
    assert not os.path.exists(str(tmp_path / 'x.sqlite'))


def test_arquivo_mensal_copia_sem_apagar_raw_e_idempotente(tmp_path):
    led = _ledger(tmp_path, 20, 10)
    a = archive_month(led, '2023-11', str(tmp_path / 'arch'))
    assert a['rows'] == 20 and a['raw_deleted'] is False
    assert led.stats()['decision_snapshots'] == 20
    b = archive_month(led, '2023-11', str(tmp_path / 'arch'))
    assert b['archive_id'] == a['archive_id']
    assert len(list_archives(led)) == 1
    linha = json.loads(open(a['path']).readline())
    assert len(linha['votes']) == 1
    assert archive_month(led, '2023-10', str(tmp_path / 'arch'))['rows'] == 0


def test_telemetria_desconhecido_e_none_nunca_false(tmp_path):
    t = [T0]
    vazio = MemoryLedger(sqlite3.connect(':memory:'), clock=lambda: t[0])
    tm = telemetry(vazio)
    assert tm['age_since_last_capture_s'] is None
    assert tm['disk_low'] is None and tm['failed_writes'] == 0  # medido pelo ledger
    led = _ledger(tmp_path)
    tm = telemetry(led, db_dir=str(tmp_path), min_free_bytes=1)
    assert tm['disk_low'] is False and tm['disk_free_bytes'] > 0
    tm2 = telemetry(led, db_dir=str(tmp_path), min_free_bytes=1 << 62,
                    failed_writes=3)
    assert tm2['disk_low'] is True and tm2['failed_writes'] == 3
    assert tm['coverage']['decisions'] == 50


def test_ledger_10000_operacoes_capacidade_e_latencia(tmp_path):
    import time
    t = [T0]
    led = MemoryLedger(sqlite3.connect(str(tmp_path / 'big.sqlite')),
                       clock=lambda: t[0])
    with led._atomic():
        for i in range(10000):
            led.conn.execute(
                "INSERT INTO decision_snapshots(decision_id, operation_id,"
                " scope_key, payload, payload_sha256, captured_ts, ingested_ts)"
                " VALUES(?,?,?,?,?,?,?)",
                (f'd{i}', f'o{i}', 'k', '{"direction":"CALL"}', 'h',
                 T0 + i * 60, T0 + i * 60))
    t0 = time.time()
    r = measure_capacity(led)
    m = backup_online(led, str(tmp_path / 'bk'))
    ok = verify_backup(m['path'] + '.manifest.json')['ok']
    assert ok and r['operations'] == 10000
    assert time.time() - t0 < 20


def test_backups_no_mesmo_segundo_coexistem_e_hash_do_primeiro_vale(tmp_path):
    led = _ledger(tmp_path)
    a = backup_online(led, str(tmp_path / 'bk'))
    b = backup_online(led, str(tmp_path / 'bk'))
    assert a['created_ts'] == b['created_ts'] and a['path'] != b['path']
    assert verify_backup(a['path'] + '.manifest.json')['ok']
    assert verify_backup(b['path'] + '.manifest.json')['ok']


def test_arquivo_mensal_dado_atrasado_preserva_os_dois(tmp_path):
    t = [T0]
    led = MemoryLedger(sqlite3.connect(str(tmp_path / 'l.sqlite')),
                       clock=lambda: t[0])
    led.capture_decision(operation_id='1', scope=dict(SCOPE), snapshot={},
                         votes=[], decided_ts=T0)
    a = archive_month(led, '2023-11', str(tmp_path / 'arch'))
    t[0] = T0 + 500
    led.capture_decision(operation_id='2', scope=dict(SCOPE), snapshot={},
                         votes=[], decided_ts=T0 + 10)  # atrasado, mesmo mês
    b = archive_month(led, '2023-11', str(tmp_path / 'arch'))
    assert a['path'] != b['path'] and a['sha256'] != b['sha256']
    from engine.agents.memory_capacity import _file_sha
    assert _file_sha(a['path']) == a['sha256']   # hash do anterior intacto
    assert _file_sha(b['path']) == b['sha256']
    regs = list_archives(led)
    assert len(regs) == 2 and len({r['path'] for r in regs}) == 2


def test_permissoes_privadas_desde_a_criacao(tmp_path):
    import stat
    led = _ledger(tmp_path)
    old = os.umask(0)  # umask aberto: modo vem do código, não do ambiente
    try:
        m = backup_online(led, str(tmp_path / 'bk'))
        arq = archive_month(led, '2023-11', str(tmp_path / 'arch'))
        tgt = str(tmp_path / 'r.sqlite')
        restore_to(m['path'] + '.manifest.json', tgt)
    finally:
        os.umask(old)
    for d in (tmp_path / 'bk', tmp_path / 'arch'):
        assert stat.S_IMODE(os.stat(d).st_mode) == 0o700
    for f in (m['path'], m['path'] + '.manifest.json', arq['path'], tgt):
        assert stat.S_IMODE(os.stat(f).st_mode) == 0o600, f
    assert not [x for x in os.listdir(tmp_path / 'bk') if x.endswith('.part')]


def test_manifest_conta_o_snapshot_nao_o_vivo(tmp_path):
    led = _ledger(tmp_path)
    orig = led.conn.backup

    class Wrap:
        def __init__(self, c):
            self.c = c

        def backup(self, dst):
            self.c.backup(dst)
            # escrita viva DEPOIS do backup e ANTES de qualquer contagem
            self.c.execute(
                "INSERT INTO decision_snapshots(decision_id, operation_id,"
                " scope_key, payload, payload_sha256, captured_ts,"
                " ingested_ts) VALUES('zz','zz','k','{}','h',1,1)")
            self.c.commit()

        def __getattr__(self, n):
            return getattr(self.c, n)

    led.conn = Wrap(led.conn)
    m = backup_online(led, str(tmp_path / 'bk'))
    assert m['counts']['decision_snapshots'] == 50
    assert verify_backup(m['path'] + '.manifest.json')['ok']
    assert m['counts']['memory_archives'] is None or isinstance(
        m['counts']['memory_archives'], int)
    assert m['schema_sha256']


def test_restore_destino_que_surge_no_meio_nao_e_sobrescrito(tmp_path, monkeypatch):
    import engine.agents.memory_capacity as mc
    led = _ledger(tmp_path)
    m = backup_online(led, str(tmp_path / 'bk'))
    tgt = str(tmp_path / 'r.sqlite')
    real = mc._publish

    def corrida(tmp, final):
        open(final, 'w').write('intruso')  # destino surge antes de publicar
        return real(tmp, final)

    monkeypatch.setattr(mc, '_publish', corrida)
    with pytest.raises(FileExistsError):
        restore_to(m['path'] + '.manifest.json', tgt)
    assert open(tgt).read() == 'intruso'
    assert not [f for f in os.listdir(tmp_path) if f.startswith('.restore')]


def test_arquivo_existente_corrompido_nao_vira_sucesso(tmp_path):
    from engine.agents.memory_capacity import ArchiveIntegrityError
    led = _ledger(tmp_path, 10, 5)
    a = archive_month(led, '2023-11', str(tmp_path / 'arch'))
    assert os.path.basename(a['path']) == f"memory-2023-11-{a['sha256']}.jsonl"
    os.chmod(a['path'], 0o600)
    open(a['path'], 'w').write('corrupt')
    with pytest.raises(ArchiveIntegrityError):
        archive_month(led, '2023-11', str(tmp_path / 'arch'))
    assert open(a['path']).read() == 'corrupt'     # não substituiu
    assert len(list_archives(led)) == 1             # sem registro novo
    assert not [f for f in os.listdir(tmp_path / 'arch') if f.endswith('.part')]


def test_arquivo_bytes_sem_crlf_e_hash_bate(tmp_path):
    from engine.agents.memory_capacity import _file_sha
    a = archive_month(_ledger(tmp_path, 5, 5), '2023-11', str(tmp_path / 'arch'))
    raw = open(a['path'], 'rb').read()
    assert b'\r' not in raw and _file_sha(a['path']) == a['sha256']
