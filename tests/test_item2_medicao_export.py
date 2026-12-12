"""Contrato executável do roteiro do item 2, com snapshot sintético."""
import gzip
import hashlib
import json
import random
import re
import shutil
from contextlib import closing
import sqlite3
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'analysis'))
import medicao  # noqa: E402

CONTRACT_MARCA = 987654321
LOGINID_MARCA = 'VRTC00998877'


def _banco(db: Path, *, vazio=False) -> None:
    conn = sqlite3.connect(str(db))
    conn.executescript(
        """
        CREATE TABLE signals (id INTEGER PRIMARY KEY, symbol TEXT);
        CREATE TABLE decisions (id INTEGER PRIMARY KEY, signal_id INTEGER,
                                direction TEXT);
        CREATE TABLE orders (contract_id INTEGER PRIMARY KEY,
                             decision_id INTEGER);
        CREATE TABLE journal (id INTEGER PRIMARY KEY, ts TEXT, kind TEXT,
                              payload TEXT);
        CREATE TABLE votes (signal_id INTEGER, agent_name TEXT,
                            approve INTEGER);
        """
    )
    if vazio:
        conn.close()
        return
    conn.execute("INSERT INTO signals VALUES (1, 'R_100')")
    conn.execute("INSERT INTO decisions VALUES (1, 1, 'CALL')")
    conn.execute("INSERT INTO orders VALUES (?, 1)", (CONTRACT_MARCA,))
    # loginid de mentira no payload: NUNCA pode vazar no relatorio
    payload = json.dumps({
        'contract_id': CONTRACT_MARCA, 'epoch_close': 1765503600,
        'profit': 0.95, 'won': True, 'status': 'sold',
        'loginid': LOGINID_MARCA, 'conta': LOGINID_MARCA,
    })
    conn.execute("INSERT INTO journal VALUES (1, 't', 'result', ?)",
                 (payload,))
    conn.execute("INSERT INTO votes VALUES (1, 'agente-x', 1)")
    conn.commit()
    conn.close()


def test_relatorio_so_agregados_sem_loginid_nem_contract_id(tmp_path):
    db = tmp_path / 'omni.db'
    _banco(db)
    saida = tmp_path / 'saida'
    assert medicao.main(['--db', str(db), '--saida', str(saida)]) == 0
    bruto_json = (saida / 'relatorio.json').read_text(encoding='utf-8')
    bruto_md = (saida / 'relatorio.md').read_text(encoding='utf-8')
    for texto in (bruto_json, bruto_md):
        assert str(CONTRACT_MARCA) not in texto
        assert LOGINID_MARCA not in texto
        assert 'contract_id' not in texto
        assert 'loginid' not in texto.lower()
    rel = json.loads(bruto_json)
    # estrutura e' so agregados: resumo + 4 cortes + notas
    assert sorted(rel) == ['notas', 'por_agente', 'por_direcao',
                           'por_hora', 'por_par', 'resumo',
                           'schema_version']
    assert rel['resumo']['operacoes'] == 1
    assert rel['por_par']['R_100']['n'] == 1
    assert 'hora = hora UTC do settle/exit' in ' '.join(rel['notas'])


def _mapa_arquivos(pasta: Path) -> dict:
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns)
            for p in pasta.iterdir() if p.is_file()}


def test_leitura_readonly_nao_cria_nem_altera_wal(tmp_path):
    # (a) banco checkpointed, sem sidecar: a leitura NAO cria -wal/-shm
    db = tmp_path / 'omni.db'
    _banco(db)
    antes = _mapa_arquivos(tmp_path)
    assert 'omni.db-wal' not in antes and 'omni.db-shm' not in antes
    medicao.gerar_relatorio(str(db))
    assert _mapa_arquivos(tmp_path) == antes

    # (b) banco WAL FECHADO limpo (sem sidecars): a leitura RECRIA
    # -wal/-shm (o modo WAL persiste no header do banco). Ou seja,
    # para o journal real (WAL) NAO EXISTE leitura direta que nao
    # toque sidecar - motivo da regra do roteiro: export so em copia
    # autorizada, nunca no original.
    writer = sqlite3.connect(str(db))
    writer.execute('PRAGMA journal_mode=WAL')
    writer.execute("INSERT INTO votes VALUES (1, 'agente-y', 1)")
    writer.commit()
    writer.close()  # fecha limpo: sidecars saem
    assert not (tmp_path / 'omni.db-wal').exists()
    rel = medicao.gerar_relatorio(str(db))
    assert rel['resumo']['operacoes'] == 1
    assert (tmp_path / 'omni.db-shm').exists()  # recriado pela leitura


def test_leitura_com_motor_vivo_altera_shm_documentado(tmp_path):
    # PROVADO (motivo da regra do roteiro): com o writer VIVO em WAL, a
    # leitura read-only atualiza o conteudo do -shm (wal-index). Por
    # isso o export NUNCA roda com o motor vivo nem com sidecar
    # presente: PARAR e reportar (sem copia improvisada, sem remover
    # sidecar) - ordem do dono 04:37.
    db = tmp_path / 'omni.db'
    _banco(db)
    writer = sqlite3.connect(str(db))
    writer.execute('PRAGMA journal_mode=WAL')
    writer.execute("INSERT INTO votes VALUES (1, 'agente-y', 1)")
    writer.commit()  # -wal vivo com o writer aberto
    assert (tmp_path / 'omni.db-wal').exists()
    shm_antes = (tmp_path / 'omni.db-shm').read_bytes()
    rel = medicao.gerar_relatorio(str(db))
    assert rel['resumo']['operacoes'] == 1  # a leitura FUNCIONA...
    shm_depois = (tmp_path / 'omni.db-shm').read_bytes()
    writer.close()
    assert shm_depois != shm_antes  # ...mas o -shm NAO sai intacto


def test_banco_ausente_fail_closed(tmp_path):
    with pytest.raises((ValueError, OSError, sqlite3.Error)):
        medicao.gerar_relatorio(str(tmp_path / 'nao-existe.db'))


def _sha256(caminho):
    with caminho.open('rb') as entrada:
        return hashlib.file_digest(entrada, 'sha256').hexdigest()


def _exporta_snapshot(snapshot, manifesto, destino):
    # Mesmo procedimento do roteiro: verificar o par antes de exportar.
    if not snapshot.is_file() or not manifesto.is_file():
        raise ValueError('snapshot ou manifesto ausente')
    meta = json.loads(manifesto.read_text(encoding='utf-8'))
    antes = _sha256(snapshot)
    if not (meta.get('version') == 1 and meta.get('format') == 'db'
            and meta.get('verified') == 'sqlite_integrity_ok+sha256'
            and meta.get('file') == snapshot.name
            and meta.get('bytes') == snapshot.stat().st_size):
        raise ValueError('manifesto de snapshot invalido')
    if meta.get('sha256') != antes:
        raise ValueError('SHA256 do manifesto diverge do snapshot')
    tamanho = meta.get('raw_bytes')
    if type(tamanho) is not int or not 0 < tamanho <= 2 * 1024**3:
        raise ValueError('snapshot vazio ou tamanho bruto invalido')
    destino.mkdir()
    pacote = destino / snapshot.name
    shutil.copyfile(snapshot, pacote)
    if _sha256(pacote) != antes:
        raise ValueError('SHA256 da copia compactada diverge da origem')
    db = destino / 'snapshot-copia.db'
    with gzip.open(pacote, 'rb') as entrada, db.open('xb') as saida:
        restante = tamanho
        while restante:
            bloco = entrada.read(min(restante, 1024**2))
            if not bloco:
                break
            saida.write(bloco)
            restante -= len(bloco)
        if restante or entrada.read(1):
            raise ValueError('tamanho da copia expandida diverge do manifesto')
    hash_copia = _sha256(db)
    with closing(medicao.Medicao(str(db))._ro()) as conn:
        if conn.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            raise ValueError('integridade da copia invalida')
        with pytest.raises(sqlite3.OperationalError):
            conn.execute('CREATE TABLE escrita_proibida (x INTEGER)')
    rel = medicao.gerar_relatorio(str(db))
    if _sha256(snapshot) != antes or _sha256(db) != hash_copia:
        raise ValueError('SHA256 mudou durante o export')
    if not rel['resumo']['operacoes']:
        raise ValueError('snapshot sem operacoes liquidadas: taxa pendente')
    prova = {'sha256_snapshot_origem': antes, 'sha256_copia_sqlite': hash_copia,
             'operacoes': rel['resumo']['operacoes'],
             'contagens': {k: {nome: dados['n'] for nome, dados in rel[k].items()}
                           for k in ('por_par', 'por_hora', 'por_direcao', 'por_agente')}}
    (destino / 'manifesto-export.json').write_text(json.dumps(prova), encoding='utf-8')
    return rel, prova, db


def _snapshot_sintetico(tmp_path, *, vazio=False):
    disponivel = tmp_path / 'fonte'
    disponivel.mkdir()
    db = tmp_path / 'fixture.db'
    _banco(db, vazio=vazio)
    snap = disponivel / 'backup_20261120_120000_000000.db.gz'
    snap.write_bytes(gzip.compress(db.read_bytes(), mtime=0))
    man = snap.with_name(snap.name + '.manifest.json')
    man.write_text(json.dumps({'version': 1, 'format': 'db', 'file': snap.name,
                               'verified': 'sqlite_integrity_ok+sha256',
                               'bytes': snap.stat().st_size, 'raw_bytes': db.stat().st_size,
                               'sha256': _sha256(snap), 'created_utc': '20261120_120000_000000'}),
                   encoding='utf-8')
    return snap, man


def test_export_de_copia_preserva_origem_e_fecha_contagens(tmp_path, monkeypatch):
    snap, man = _snapshot_sintetico(tmp_path)
    antes = {p.name: _sha256(p) for p in snap.parent.iterdir()}
    sqlite = sqlite3.connect
    uris = []

    def espia(database, **kw):
        uris.append((database, kw.get('uri')))
        return sqlite(database, **kw)

    monkeypatch.setattr(sqlite3, 'connect', espia)
    rel, prova, db = _exporta_snapshot(snap, man, tmp_path / 'saida')
    assert uris == [('file:' + str(db) + '?mode=ro', True)] * 2
    assert {p.name: _sha256(p) for p in snap.parent.iterdir()} == antes
    assert prova['sha256_snapshot_origem'] == antes[snap.name]
    assert prova['sha256_copia_sqlite'] == _sha256(db)
    assert prova['operacoes'] == rel['resumo']['operacoes'] == 1
    assert prova['contagens'] == {'por_par': {'R_100': 1}, 'por_hora': {'01': 1},
                                  'por_direcao': {'CALL': 1}, 'por_agente': {'agente-x': 1}}
    assert json.loads((db.parent / 'manifesto-export.json').read_text(encoding='utf-8')) == prova
    for texto in (json.dumps(rel), medicao.relatorio_markdown(rel), json.dumps(prova)):
        for proibido in (LOGINID_MARCA, str(CONTRACT_MARCA), 'loginid', 'contract_id'):
            assert proibido not in texto


@pytest.mark.parametrize('falta', ['snapshot', 'manifesto'])
def test_export_bloqueia_par_incompleto(tmp_path, falta):
    snap, man = _snapshot_sintetico(tmp_path)
    (snap if falta == 'snapshot' else man).unlink()
    destino = tmp_path / 'saida'
    with pytest.raises(ValueError, match='snapshot ou manifesto ausente'):
        _exporta_snapshot(snap, man, destino)
    assert not destino.exists()


def test_export_bloqueia_hash_divergente(tmp_path):
    snap, man = _snapshot_sintetico(tmp_path)
    meta = json.loads(man.read_text(encoding='utf-8'))
    man.write_text(json.dumps({**meta, 'sha256': '0' * 64}), encoding='utf-8')
    destino = tmp_path / 'saida'
    with pytest.raises(ValueError, match='SHA256 do manifesto diverge'):
        _exporta_snapshot(snap, man, destino)
    assert not destino.exists()


def test_snapshot_sem_dados_nao_publica_taxa_zero(tmp_path):
    snap, man = _snapshot_sintetico(tmp_path, vazio=True)
    destino = tmp_path / 'saida'
    with pytest.raises(ValueError, match='sem operacoes liquidadas: taxa pendente'):
        _exporta_snapshot(snap, man, destino)
    assert not (destino / 'manifesto-export.json').exists()


def test_snapshot_sem_bytes_sqlite_bloqueia_antes_de_exportar(tmp_path):
    snap, man = _snapshot_sintetico(tmp_path)
    snap.write_bytes(gzip.compress(b'', mtime=0))
    meta = json.loads(man.read_text(encoding='utf-8'))
    man.write_text(json.dumps({**meta, 'sha256': _sha256(snap), 'raw_bytes': 0,
                               'bytes': snap.stat().st_size}), encoding='utf-8')
    destino = tmp_path / 'saida'
    with pytest.raises(ValueError, match='snapshot vazio'):
        _exporta_snapshot(snap, man, destino)
    assert not destino.exists()


def _objeto_export(propriedades):
    return {'type': 'object', 'properties': propriedades,
            'required': list(propriedades), 'additionalProperties': False}


_CONTAGEM_EXPORT = {'type': 'integer', 'minimum': 0}
_NUMERO_EXPORT = {'type': 'number'}
_TAXA_EXPORT = {'type': 'number', 'minimum': 0, 'maximum': 1}
_METRICAS_EXPORT = {
    'wins': _CONTAGEM_EXPORT, 'losses': _CONTAGEM_EXPORT,
    'profit_total': _NUMERO_EXPORT, 'win_rate': _TAXA_EXPORT,
    'ev': _NUMERO_EXPORT,
}
_BALDE_EXPORT = _objeto_export({'n': _CONTAGEM_EXPORT, **_METRICAS_EXPORT})
_CORTE_EXPORT = {'type': 'object', 'additionalProperties': _BALDE_EXPORT}
_SCHEMA_EXPORT_V1 = _objeto_export({
    'schema_version': {'type': 'integer', 'const': 1},
    'resumo': _objeto_export({
        'operacoes': _CONTAGEM_EXPORT, 'ignoradas': _CONTAGEM_EXPORT,
        'sem_agente': _CONTAGEM_EXPORT, **_METRICAS_EXPORT,
        'origens': _objeto_export({'real': _CONTAGEM_EXPORT, 'paper': _CONTAGEM_EXPORT}),
    }),
    'por_par': _CORTE_EXPORT,
    'por_hora': {**_CORTE_EXPORT, 'propertyNames': {'pattern': '^(?:[01][0-9]|2[0-3])$'}},
    'por_direcao': _CORTE_EXPORT,
    'por_agente': _CORTE_EXPORT,
    'notas': {'type': 'array', 'items': {'type': 'string'}},
})


def _exporta_artefatos_sinteticos(pasta, seed):
    pasta.mkdir()
    snapshot, manifesto = _snapshot_sintetico(pasta)
    # A seed varia a entrada sintética; não é opção do exportador.
    # A criação da segunda fonte e o export usam diretórios independentes.
    db = pasta / 'fixture.db'
    rng = random.Random(seed)
    with closing(sqlite3.connect(db)) as conn:
        for indice in range(2, 8):
            par = rng.choice(('R_100', 'R_50'))
            direcao = rng.choice(('CALL', 'PUT'))
            lucro = rng.choice((0.95, -1.0, 0.11))
            contrato = CONTRACT_MARCA + indice
            conn.execute('INSERT INTO signals VALUES (?, ?)', (indice, par))
            conn.execute('INSERT INTO decisions VALUES (?, ?, ?)', (indice, indice, direcao))
            conn.execute('INSERT INTO orders VALUES (?, ?)', (contrato, indice))
            conn.execute("INSERT INTO journal VALUES (?, 't', 'result', ?)", (indice, json.dumps({
                'contract_id': contrato, 'epoch_close': 1765503600 + 3_600 * indice,
                'profit': lucro, 'won': lucro > 0, 'status': 'sold', 'loginid': LOGINID_MARCA,
            })))
            for agente in rng.sample(['agente-x', 'agente-y', 'agente-z'], k=2):
                conn.execute('INSERT INTO votes VALUES (?, ?, 1)', (indice, agente))
        conn.commit()
    snapshot.write_bytes(gzip.compress(db.read_bytes(), mtime=0))
    meta = json.loads(manifesto.read_text(encoding='utf-8'))
    meta.update(bytes=snapshot.stat().st_size, raw_bytes=db.stat().st_size, sha256=_sha256(snapshot))
    manifesto.write_text(json.dumps(meta), encoding='utf-8')
    origem_antes = (_sha256(snapshot), _sha256(manifesto))
    _, _, copia = _exporta_snapshot(snapshot, manifesto, pasta / 'copia')
    assert medicao.main(['--db', str(copia), '--saida', str(pasta / 'export')]) == 0
    assert (_sha256(snapshot), _sha256(manifesto)) == origem_antes
    return pasta / 'export'


def test_export_schema_v1_rejeita_relatorio_incompativel(tmp_path):
    saida = _exporta_artefatos_sinteticos(tmp_path / 'schema', seed=104729)
    texto = (saida / 'relatorio.json').read_text(encoding='utf-8')
    relatorio = json.loads(texto, parse_constant=lambda v: pytest.fail(f'JSON invalido: {v}'))
    Draft202012Validator.check_schema(_SCHEMA_EXPORT_V1)
    validador = Draft202012Validator(_SCHEMA_EXPORT_V1)
    validador.validate(relatorio)
    assert relatorio['resumo']['operacoes'] == 7
    for alteracao in ('versao', 'tipo', 'campo_extra', 'campo_ausente'):
        incorreto = json.loads(texto)
        if alteracao == 'versao':
            incorreto['schema_version'] = 2
        elif alteracao == 'tipo':
            incorreto['resumo']['wins'] = '1'
        elif alteracao == 'campo_extra':
            next(iter(incorreto['por_par'].values()))['campo_extra'] = 1
        else:
            del incorreto['resumo']['operacoes']
        with pytest.raises(ValidationError):
            validador.validate(incorreto)


def test_export_mesma_seed_repete_sha256_json_e_markdown(tmp_path):
    a = _exporta_artefatos_sinteticos(tmp_path / 'primeira', seed=104729)
    b = _exporta_artefatos_sinteticos(tmp_path / 'segunda', seed=104729)
    for nome in ('relatorio.json', 'relatorio.md'):
        primeiro = a / nome
        segundo = b / nome
        assert re.fullmatch(r'[0-9a-f]{64}', _sha256(primeiro))
        assert _sha256(primeiro) == _sha256(segundo)
        assert primeiro.read_bytes() == segundo.read_bytes()
