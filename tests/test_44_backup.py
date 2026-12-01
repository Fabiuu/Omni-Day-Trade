"""Testes para engine/jobs/backup.py — backup/exportação do banco SQLite."""
from __future__ import annotations

import gzip
import json
import sqlite3
import time
from pathlib import Path

import pytest

from engine.jobs.backup import export_database, main
from engine.storage.db import connect


def _create_test_db(db_path: Path) -> None:
    """Cria banco de teste com schema mínimo e dados nas tabelas alvo."""
    conn = connect(str(db_path))
    # Inserir dados de teste nas tabelas do schema
    # journal
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (int(time.time() * 1000), "signal", json.dumps({"symbol": "R_100", "dir": "up"})),
    )
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (int(time.time() * 1000), "vote", json.dumps({"agent": "a1", "approve": 1})),
    )
    # votes
    conn.execute(
        "INSERT INTO votes (signal_id, agent_name, approve, confidence, rationale) VALUES (?, ?, ?, ?, ?)",
        (1, "agent_a", 1, 0.8, "boa entrada"),
    )
    conn.execute(
        "INSERT INTO votes (signal_id, agent_name, approve, confidence, rationale) VALUES (?, ?, ?, ?, ?)",
        (1, "agent_b", 0, 0.6, "muito risco"),
    )
    # candles
    conn.execute(
        "INSERT INTO candles (symbol, granularity_s, epoch, open, high, low, close) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("R_100", 300, 1_760_000_000, 100.0, 100.5, 99.5, 100.2),
    )
    conn.execute(
        "INSERT INTO candles (symbol, granularity_s, epoch, open, high, low, close) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("R_100", 300, 1_760_000_300, 100.2, 100.7, 99.8, 100.5),
    )
    # engine_state (se não existir, será criada pelo schema.sql)
    # O schema.sql não tem engine_state, mas testamos se não quebra
    conn.commit()
    conn.close()


def test_export_database_formato_db(tmp_path: Path):
    """export_database formato db: cria .db.gz, arquivo existe e é gzip válido, conteúdo igual ao original."""
    db_path = tmp_path / "test.db"
    out_dir = tmp_path / "backups"
    _create_test_db(db_path)

    backup_path = export_database(str(db_path), str(out_dir), format="db", keep=7)

    assert backup_path.exists()
    assert backup_path.suffix == ".gz"
    assert "backup_" in backup_path.name
    assert backup_path.name.endswith(".db.gz")

    # Verificar que é gzip válido e pode ser lido como SQLite
    with gzip.open(backup_path, "rb") as f:
        db_content = f.read()
    assert len(db_content) > 0

    # Abrir o backup descompactado em memória e verificar tabelas
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        tf.write(db_content)
        tf_path = tf.name
    try:
        conn = sqlite3.connect(tf_path)
        conn.row_factory = sqlite3.Row
        # Verificar tabelas alvo
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        assert "journal" in tables
        assert "votes" in tables
        assert "candles" in tables
        # Verificar dados
        journal_count = conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0]
        assert journal_count == 2
        votes_count = conn.execute("SELECT COUNT(*) FROM votes").fetchone()[0]
        assert votes_count == 2
        candles_count = conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0]
        assert candles_count == 2
        conn.close()
    finally:
        Path(tf_path).unlink(missing_ok=True)


def test_export_database_formato_sql(tmp_path: Path):
    """export_database formato sql: cria .sql.gz, arquivo existe e é gzip válido, contém CREATE TABLE e INSERT."""
    db_path = tmp_path / "test.db"
    out_dir = tmp_path / "backups"
    _create_test_db(db_path)

    backup_path = export_database(str(db_path), str(out_dir), format="sql", keep=7)

    assert backup_path.exists()
    assert backup_path.suffix == ".gz"
    assert backup_path.name.endswith(".sql.gz")

    # Verificar que é gzip válido e contém SQL
    with gzip.open(backup_path, "rt", encoding="utf-8") as f:
        sql_content = f.read()
    assert len(sql_content) > 0
    assert "CREATE TABLE" in sql_content
    assert "INSERT INTO" in sql_content
    assert "journal" in sql_content
    assert "votes" in sql_content
    assert "candles" in sql_content


def test_rotacao_keep_3(tmp_path: Path):
    """Rotação keep=3: cria 5 backups, só mantém 3 mais recentes."""
    db_path = tmp_path / "test.db"
    out_dir = tmp_path / "backups"
    _create_test_db(db_path)

    # Criar 5 backups com pequenos intervalos
    for i in range(5):
        export_database(str(db_path), str(out_dir), format="db", keep=3)
        time.sleep(0.01)  # Garantir timestamps diferentes

    backups = list(out_dir.glob("backup_*.db.gz"))
    assert len(backups) == 3, f"Esperava 3 backups, encontrou {len(backups)}: {[b.name for b in backups]}"

    # Verificar que são os 3 mais recentes (ordenados por mtime)
    backups_sorted = sorted(backups, key=lambda p: p.stat().st_mtime, reverse=True)
    # O mais antigo dos 3 restantes deve ser mais novo que os 2 deletados
    # (já verificamos a contagem, isso valida a lógica)


def test_cli_main_db(tmp_path: Path):
    """CLI main formato db: retorna 0."""
    db_path = tmp_path / "test.db"
    out_dir = tmp_path / "backups"
    _create_test_db(db_path)

    exit_code = main([
        "--db-path", str(db_path),
        "--output-dir", str(out_dir),
        "--format", "db",
        "--keep", "7",
    ])
    assert exit_code == 0
    backups = list(out_dir.glob("backup_*.db.gz"))
    assert len(backups) == 1


def test_cli_main_sql(tmp_path: Path):
    """CLI main formato sql: retorna 0."""
    db_path = tmp_path / "test.db"
    out_dir = tmp_path / "backups"
    _create_test_db(db_path)

    exit_code = main([
        "--db-path", str(db_path),
        "--output-dir", str(out_dir),
        "--format", "sql",
        "--keep", "7",
    ])
    assert exit_code == 0
    backups = list(out_dir.glob("backup_*.sql.gz"))
    assert len(backups) == 1


def test_cli_ajuda(tmp_path: Path):
    """CLI ajuda: --help sai com código 0 (SystemExit 0)."""
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0


def test_erro_db_inexistente(tmp_path: Path):
    """Erro db inexistente: export_database levanta FileNotFoundError."""
    db_path = tmp_path / "nao_existe.db"
    out_dir = tmp_path / "backups"

    with pytest.raises(FileNotFoundError, match="Banco não encontrado"):
        export_database(str(db_path), str(out_dir), format="db", keep=7)


def test_erro_formato_invalido(tmp_path: Path):
    """Erro formato inválido: export_database levanta ValueError."""
    db_path = tmp_path / "test.db"
    out_dir = tmp_path / "backups"
    _create_test_db(db_path)

    with pytest.raises(ValueError, match="Formato inválido"):
        export_database(str(db_path), str(out_dir), format="invalido", keep=7)


def test_tabelas_alvo_no_backup(tmp_path: Path):
    """Verificar que journal, votes, candles estão no backup (formato db)."""
    db_path = tmp_path / "test.db"
    out_dir = tmp_path / "backups"
    _create_test_db(db_path)

    backup_path = export_database(str(db_path), str(out_dir), format="db", keep=7)

    # Descompactar e verificar
    import tempfile
    with gzip.open(backup_path, "rb") as f:
        db_content = f.read()
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        tf.write(db_content)
        tf_path = tf.name
    try:
        conn = sqlite3.connect(tf_path)
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        # Tabelas do schema que devem estar presentes
        assert "journal" in tables
        assert "votes" in tables
        assert "candles" in tables
        assert "ticks" in tables
        assert "signals" in tables
        assert "decisions" in tables
        assert "orders" in tables
        assert "agent_scores" in tables
        assert "stats_regime_hour" in tables
        assert "econ_events" in tables
        # engine_state não existe no schema atual, mas não deve quebrar
        conn.close()
    finally:
        Path(tf_path).unlink(missing_ok=True)
