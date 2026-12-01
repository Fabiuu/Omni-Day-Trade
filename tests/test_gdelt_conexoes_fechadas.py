"""gdelt_doc/gdelt_events: cada conexao e COMMITADA e FECHADA (Windows: WinError 32
ao apagar o .db se sobra handle). Prova por fabrica que conta close()."""
import sqlite3
import re
from pathlib import Path

ARQS = ["engine/data/gdelt_doc.py", "engine/data/gdelt_events.py"]


def test_nenhum_with_connect_solto():
    for a in ARQS:
        src = Path(a).read_text(encoding="utf-8")
        assert not re.search(r"with sqlite3\.connect\(self\.db_path\) as conn:", src), a
        assert "from contextlib import closing" in src
        assert src.count("closing(sqlite3.connect(self.db_path)) as conn, conn:") >= 5


def test_closing_com_transacao_comita_e_fecha(tmp_path):
    from contextlib import closing
    db = tmp_path / "t.db"
    fechadas = []

    class C(sqlite3.Connection):
        def close(self):
            fechadas.append(1)
            super().close()
    with closing(sqlite3.connect(db, factory=C)) as conn, conn:
        conn.execute("CREATE TABLE t(x)")
        conn.execute("INSERT INTO t VALUES(1)")
    assert fechadas == [1]
    db.unlink()          # sem handle aberto: apaga em qualquer SO
    assert not db.exists()


def test_backtest_runner_fecha_conexao():
    src = Path("engine/backtest/runner.py").read_text(encoding="utf-8")
    assert "with connect(self.db_path) as conn:" not in src
    assert src.count("closing(connect(self.db_path)) as conn, conn:") == 2
