import hashlib
import json
import os
import sqlite3

import pytest
from test_item2_medicao_export import _banco, _exporta_snapshot

from scripts import item2_snapshot_offline as gerador

HORARIO_ENSAIO = '2026-01-22T21:00:00-03:00'


def _entrada(tmp_path):
    staging = tmp_path / 'staging'
    staging.mkdir()
    db = staging / gerador.NOME_COPIA
    _banco(db)
    origem = gerador.sha256(db)
    saida = tmp_path / 'pacote'
    return staging, db, origem, saida


def test_par_compativel_com_export_e_origem_intacta(tmp_path):
    staging, db, origem, saida = _entrada(tmp_path)
    mtime = db.stat().st_mtime_ns
    par = gerador.gera(staging, saida, origem, HORARIO_ENSAIO)
    manifesto = par.with_name(par.name + '.manifest.json')
    meta = json.loads(manifesto.read_text(encoding='utf-8'))
    assert meta['sha256'] == gerador.sha256(par)
    assert meta['sha256_origem'] == origem
    assert meta['ensaio_utc'] == '2026-01-23T00:00:00Z'
    digest = meta.pop('sha256_par')
    payload = json.dumps(meta, sort_keys=True, separators=(',', ':')).encode('utf-8')
    assert digest == hashlib.sha256(payload).hexdigest()
    assert gerador.sha256_par({**meta, 'ensaio_utc': '2026-01-24T00:00:00Z'}) != digest
    assert gerador.sha256_par({**meta, 'sha256': origem}) != digest
    assert set(meta) == {'version', 'file', 'format', 'bytes', 'raw_bytes', 'sha256',
                         'created_utc', 'verified', 'sha256_origem', 'ensaio_utc'}
    assert db.stat().st_mtime_ns == mtime
    rel, prova, copia = _exporta_snapshot(par, manifesto, tmp_path / 'export')
    assert rel['resumo']['operacoes'] == 1
    assert prova['sha256_copia_sqlite'] == gerador.sha256(copia) == origem
    assert gerador.sha256(db) == origem and list(staging.iterdir()) == [db]


@pytest.mark.parametrize('sufixo', ['-wal', '-shm', '-journal'])
def test_sidecar_proibe_gerar(tmp_path, sufixo):
    staging, db, origem, saida = _entrada(tmp_path)
    p = db.with_name(db.name + sufixo)
    p.touch()
    with pytest.raises(ValueError, match='sidecar'):
        gerador.gera(staging, saida, origem, HORARIO_ENSAIO)
    assert gerador.sha256(db) == origem and not saida.exists()


def test_nao_aceita_arquivo_original_nem_hardlink(tmp_path):
    staging, db, origem, saida = _entrada(tmp_path)
    original = tmp_path / 'omni.db'
    db.rename(original)
    with pytest.raises(ValueError, match='copia'):
        gerador.gera(staging, saida, origem, HORARIO_ENSAIO)
    db.hardlink_to(original)
    with pytest.raises(ValueError, match='copia'):
        gerador.gera(staging, saida, origem, HORARIO_ENSAIO)
    assert not saida.exists() and gerador.sha256(original) == origem


def test_hash_divergente_nao_publica(tmp_path):
    staging, db, origem, saida = _entrada(tmp_path)
    with pytest.raises(ValueError, match='SHA256'):
        gerador.gera(staging, saida, hashlib.sha256(b'fixture diferente').hexdigest(), HORARIO_ENSAIO)
    assert not saida.exists() and gerador.sha256(db) == origem


def test_sqlite_invalido_nao_publica(tmp_path):
    staging, db, _, saida = _entrada(tmp_path)
    db.write_bytes(b'fixture nao sqlite')
    with pytest.raises(ValueError, match='SQLite'):
        gerador.gera(staging, saida, gerador.sha256(db), HORARIO_ENSAIO)
    assert not saida.exists()


def test_publicacao_incompleta_nao_passa_no_consumidor(tmp_path, monkeypatch):
    from engine.ops import backup_durable

    staging, db, origem, saida = _entrada(tmp_path)
    original = backup_durable.durable_write_exclusive

    def falha_so_marcador(path, data):
        if str(path).endswith('.manifest.json'):
            raise OSError('falha sintetica do marcador')
        return original(path, data)

    monkeypatch.setattr(backup_durable, 'durable_write_exclusive', falha_so_marcador)
    with pytest.raises(OSError, match='falha sintetica'):
        gerador.gera(staging, saida, origem, HORARIO_ENSAIO)
    assert not list(saida.glob('*.gz')) and not list(saida.glob('*.manifest.json'))
    assert gerador.sha256(db) == origem


def test_destino_existente_nao_e_sobrescrito(tmp_path):
    staging, _db, origem, saida = _entrada(tmp_path)
    saida.mkdir()
    guardado = saida / 'evidencia-anterior.txt'
    guardado.write_text('preservar', encoding='utf-8')
    with pytest.raises(FileExistsError):
        gerador.gera(staging, saida, origem, HORARIO_ENSAIO)
    assert guardado.read_text(encoding='utf-8') == 'preservar'


def test_integrity_check_abre_apenas_temporario_imutavel(tmp_path, monkeypatch):
    staging, db, origem, saida = _entrada(tmp_path)
    abrir = sqlite3.connect
    chamadas = []

    def espia(database, **kwargs):
        chamadas.append((database, kwargs))
        return abrir(database, **kwargs)

    monkeypatch.setattr(sqlite3, 'connect', espia)
    gerador.gera(staging, saida, origem, HORARIO_ENSAIO)
    (uri, kwargs), = chamadas
    assert db.as_uri() not in uri and uri.endswith('?mode=ro&immutable=1')
    assert kwargs['uri'] is True


def test_estado_incerto_sem_manifesto_e_rejeitado_pelo_export(tmp_path, monkeypatch):
    from engine.ops import backup_durable

    staging, db, origem, saida = _entrada(tmp_path)

    def falha_sync(_path):
        raise OSError('sync sintetico')

    monkeypatch.setattr(backup_durable, '_sync_dir', falha_sync)
    with pytest.raises(gerador.PairStateUnknown):
        gerador.gera(staging, saida, origem, HORARIO_ENSAIO)
    (par,) = saida.glob('*.gz')
    with pytest.raises(ValueError, match='snapshot ou manifesto ausente'):
        _exporta_snapshot(par, par.with_name(par.name + '.manifest.json'), tmp_path / 'export')
    assert not (tmp_path / 'export').exists() and gerador.sha256(db) == origem


@pytest.mark.parametrize('alteracao', ['byte_com_mtime', 'byte_sem_mtime', 'so_mtime'])
def test_mudanca_da_origem_apos_copia_impede_publicacao(tmp_path, monkeypatch, alteracao):
    staging, db, origem, saida = _entrada(tmp_path)
    antes = db.stat()
    validar = gerador._valida_sqlite

    def valida_e_altera(copia):
        validar(copia)
        if alteracao != 'so_mtime':
            with db.open('r+b') as arq:
                arq.seek(-1, os.SEEK_END)
                byte = arq.read(1)
                arq.seek(-1, os.SEEK_END)
                arq.write(bytes([byte[0] ^ 1]))
        mtime = antes.st_mtime_ns + (0 if alteracao == 'byte_sem_mtime' else 2_000_000_000)
        os.utime(db, ns=(antes.st_atime_ns, mtime))

    monkeypatch.setattr(gerador, '_valida_sqlite', valida_e_altera)
    with pytest.raises(ValueError, match='origem mudou'):
        gerador.gera(staging, saida, origem, HORARIO_ENSAIO)
    assert not saida.exists()
    assert (gerador.sha256(db) == origem) == (alteracao == 'so_mtime')
    assert (db.stat().st_mtime_ns == antes.st_mtime_ns) == (alteracao == 'byte_sem_mtime')


def test_horario_ensaio_sem_fuso_nao_publica(tmp_path):
    staging, db, origem, saida = _entrada(tmp_path)
    with pytest.raises(ValueError, match='fuso explicito'):
        gerador.gera(staging, saida, origem, HORARIO_ENSAIO[:-6])
    assert not saida.exists() and gerador.sha256(db) == origem
