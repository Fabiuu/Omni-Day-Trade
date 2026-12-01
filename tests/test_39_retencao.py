"""Tarefa 39: retenção de ticks. Falha até a tarefa ser implementada."""
import time
import pytest

from engine.storage import db
from engine.jobs.retencao import cleanup_ticks, RetencaoResult


@pytest.fixture
def temp_db(tmp_path):
    db_path = str(tmp_path / "test.db")
    conn = db.connect(db_path)
    yield conn
    conn.close()


def test_cleanup_apaga_ticks_antigos(temp_db):
    now = int(time.time())
    old = now - 20 * 86400  # 20 dias atrás
    recent = now - 5 * 86400  # 5 dias atrás
    
    # Inserir ticks antigos e recentes para dois símbolos
    from engine.models import Tick
    ticks = [
        Tick("R_100", old, 100.0, 0.001, now),
        Tick("R_100", recent, 101.0, 0.001, now),
        Tick("R_75", old, 50.0, 0.001, now),
        Tick("R_75", recent, 51.0, 0.001, now),
    ]
    db.insert_ticks(temp_db, ticks)
    
    # Rodar limpeza com 14 dias (padrão) - deve apagar os de 20 dias
    result = cleanup_ticks(temp_db, days_to_keep=14)
    
    assert result.deleted_ticks == 2
    assert result.cutoff_epoch <= now - 13 * 86400  # ~14 dias
    assert set(result.symbols_affected) == {"R_100", "R_75"}
    
    # Verificar que só restam os recentes
    remaining = db.count_rows(temp_db, "ticks")
    assert remaining == 2
    rows = temp_db.execute("SELECT symbol, epoch FROM ticks").fetchall()
    assert all(r["epoch"] >= recent for r in rows)


def test_cleanup_mantem_candles_e_journal(temp_db):
    now = int(time.time())
    old = now - 20 * 86400
    
    from engine.models import Tick, Candle
    db.insert_ticks(temp_db, [Tick("R_100", old, 100.0, 0.001, now)])
    db.insert_candles(temp_db, [Candle("R_100", 60, old, 100.0, 101.0, 99.0, 100.5)])
    db.log_journal(temp_db, "signal", {"symbol": "R_100", "epoch": old})
    
    cleanup_ticks(temp_db, days_to_keep=14)
    
    # Ticks apagados, candles e journal intactos
    assert db.count_rows(temp_db, "ticks") == 0
    assert db.count_rows(temp_db, "candles") == 1
    assert db.count_rows(temp_db, "journal") == 1


def test_cleanup_dry_run_nao_apaga(temp_db):
    now = int(time.time())
    old = now - 20 * 86400
    
    from engine.models import Tick
    db.insert_ticks(temp_db, [Tick("R_100", old, 100.0, 0.001, now)])
    
    result = cleanup_ticks(temp_db, days_to_keep=14, dry_run=True)
    
    assert result.deleted_ticks == 1
    assert db.count_rows(temp_db, "ticks") == 1  # não apagou


def test_cleanup_zero_dias_levanta_erro(temp_db):
    with pytest.raises(ValueError):
        cleanup_ticks(temp_db, days_to_keep=0)


def test_cleanup_sem_ticks_antigos_retorna_zero(temp_db):
    now = int(time.time())
    recent = now - 1 * 86400
    
    from engine.models import Tick
    db.insert_ticks(temp_db, [Tick("R_100", recent, 100.0, 0.001, now)])
    
    result = cleanup_ticks(temp_db, days_to_keep=14)
    
    assert result.deleted_ticks == 0
    assert result.symbols_affected == []
    assert db.count_rows(temp_db, "ticks") == 1
