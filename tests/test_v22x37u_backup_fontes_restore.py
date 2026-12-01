"""v22x37u: backup cifrado inclui ops/ (legado + _dias), agents-memory,
pair-memory e o sqlite de memoria/pesos; restaurado em pasta limpa, os
leitores veem a uniao e memoria/pesos voltam identicos (hash)."""
import hashlib
import sqlite3
from pathlib import Path

import pytest

import scripts.run_backup as rb
from engine.application import forex_demo_relay as relay
from engine.ops.backup_fontes import prepara_fontes, restaura_fontes
from engine.storage.forex_operation_json import save_operation
from engine.storage.forex_operation_store import (OperationStore,
                                                  listar_json_ops)

HASH = 'd' * 40
T0 = 1795678080
LEGADO = [(1000 + i, T0 - 86400 * (i + 1) - 7 * i) for i in range(6)]
DIAS = [(2000 + i, T0 + 86400 * (i % 3) + 11 * i) for i in range(5)]
TODOS = sorted(c for c, _ in LEGADO + DIAS)


def rec(cid, t):
    return dict(schema_version=1, operation_id='op:%d' % cid, conta='DEMO',
                symbol='frxEURUSD', direction='CALL', decided_at=t,
                result='win' if cid % 2 else 'loss', profit=0.9,
                confidence=0.6, provenance='demo_verified', code_hash=HASH)


def _hashes(base, grupos):
    out = {}
    for g in grupos:
        for p in sorted((Path(base) / g).rglob('*')):
            if p.is_file():
                out[p.relative_to(base).as_posix()] = hashlib.sha256(
                    p.read_bytes()).hexdigest()
    return out


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_BACKUP_PASS', 'senha-de-teste-123456')
    root = tmp_path / 'root'
    root.mkdir()
    work = root / 'work'
    for cid, t in LEGADO:
        save_operation(work / 'ops', rec(cid, t))
    loja = OperationStore(work / 'ops')
    loja.abrir()
    for cid, t in DIAS:
        loja.save(rec(cid, t))
    (work / 'pair-memory').mkdir()
    (work / 'pair-memory' / 'pair-frxEURUSD.jsonl').write_text(
        '{"a":1}\n{"a":2}\n', encoding='utf-8')
    (work / 'agents-memory' / 'DEMO').mkdir(parents=True)
    for i in range(3):
        (work / 'agents-memory' / 'DEMO' / ('m%d.json' % i)).write_text(
            '{"memory_id":"op:1000:Kobe%d"}' % i, encoding='utf-8')
    # arquivo sensivel no meio do ops: NAO pode entrar
    (work / 'ops' / 'DEMO' / 'token-x.json').write_text('{}', encoding='utf-8')
    (work / 'votes-2026-11-26.jsonl').write_text(
        '{"cycle_id":"c1","votes":{}}\n' * 500, encoding='utf-8')
    (work / 'cycle-log.jsonl').write_text('{"x":1}\n', encoding='utf-8')
    (work / 'evidence').mkdir()
    (work / 'evidence' / 'evidence-1.json').write_text('{}', encoding='utf-8')
    db = work / 'run.sqlite'
    c = sqlite3.connect(str(db))
    c.execute('CREATE TABLE agent_scores (agent_name, regime, wins, losses)')
    c.executemany('INSERT INTO agent_scores VALUES (?,?,?,?)',
                  [('Kobe', 'normal', 7, 3), ('Kairo', 'normal', 5, 5)])
    c.commit()
    # conexao de escrita ABERTA durante o backup (motor ativo)
    escritor = sqlite3.connect(str(db))
    escritor.execute('BEGIN')
    escritor.execute("INSERT INTO agent_scores VALUES ('Fumi','normal',1,0)")
    escritor.commit()
    yield dict(root=root, work=work, db=db, tmp=tmp_path)
    escritor.close()
    c.close()


def test_backup_restaura_uniao_memoria_e_pesos_identicos(ambiente):
    root, work, db, tmp = (ambiente[k] for k in ('root', 'work', 'db', 'tmp'))
    drive = tmp / 'drive'
    drive.mkdir()
    rb.main(str(root), str(drive), [], work_root=str(work), work_dbs=[str(db)])
    encs = sorted((root / 'backups').glob('backup-*.enc'))
    assert len(encs) == 1
    # staging temporario limpo, sem bundle em claro sobrando
    assert not list((root / 'backups-fontes').rglob('*.ndjson'))
    # cifrado: nenhum conteudo legivel no .enc
    blob = encs[0].read_bytes()
    assert b'frxEURUSD' not in blob and b'agent_scores' not in blob
    restaurado = root / 'restaurado'
    work2 = tmp / 'work-restaurado'
    out = restaura_fontes(encs[0], root, restaurado, work2)
    # arquivo sensivel ficou de fora
    assert not list(work2.rglob('token-x.json'))
    # hash identico do que entrou (todos os grupos, exceto o sensivel)
    antes = _hashes(work, ('ops', 'agents-memory', 'pair-memory'))
    antes['votes-2026-11-26.jsonl'] = hashlib.sha256(
        (work / 'votes-2026-11-26.jsonl').read_bytes()).hexdigest()
    antes.pop('ops/DEMO/token-x.json')
    depois = _hashes(work2, ('ops', 'agents-memory', 'pair-memory'))
    depois['votes-2026-11-26.jsonl'] = hashlib.sha256(
        (work2 / 'votes-2026-11-26.jsonl').read_bytes()).hexdigest()
    assert depois == antes
    assert out['arquivos'] == len(antes) == 11 + 1 + 3 + 1
    # evidence e cycle-log ficam fora
    assert not (work2 / 'cycle-log.jsonl').exists()
    assert not (work2 / 'evidence').exists()
    # leitores veem a uniao no work restaurado
    assert len(listar_json_ops(work2 / 'ops' / 'DEMO')) == 11
    trades = relay.ler_trades_espelho(work2, limit=200)
    assert sorted(t['contract_id'] for t in trades) == TODOS
    loja2 = OperationStore(work2 / 'ops')
    assert loja2.abrir() == 11
    # pesos: sqlite restaurado com as MESMAS linhas, inclusive a gravada
    # pela conexao ativa durante o backup
    snap = [d for d in out['dbs']][0]
    c = sqlite3.connect(str(snap))
    try:
        assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        linhas = sorted(c.execute(
            'SELECT agent_name, wins, losses FROM agent_scores').fetchall())
    finally:
        c.close()
    c0 = sqlite3.connect(str(db))
    try:
        assert linhas == sorted(c0.execute(
            'SELECT agent_name, wins, losses FROM agent_scores').fetchall())
    finally:
        c0.close()
    assert ('Fumi', 1, 0) in linhas


def test_restore_recusa_work_destino_nao_vazio(ambiente):
    root, work, db, tmp = (ambiente[k] for k in ('root', 'work', 'db', 'tmp'))
    drive = tmp / 'drive'
    drive.mkdir()
    rb.main(str(root), str(drive), [], work_root=str(work), work_dbs=[str(db)])
    enc = sorted((root / 'backups').glob('backup-*.enc'))[0]
    sujo = tmp / 'sujo'
    sujo.mkdir()
    (sujo / 'x').write_text('x')
    with pytest.raises(ValueError):
        restaura_fontes(enc, root, root / 'r2', sujo)


def test_prepara_fontes_lista_excluidos_e_nao_le_symlink(ambiente):
    root, work = ambiente['root'], ambiente['work']
    (work / 'ops' / 'link').symlink_to(work / 'pair-memory')
    prep = prepara_fontes(work, root, agora=5)
    motivos = {e['rel']: e['motivo'] for e in prep['excluidos']}
    assert motivos['ops/DEMO/token-x.json'] == 'nome_sensivel'
    assert prep['arquivos'] == 11 + 1 + 3 + 1
