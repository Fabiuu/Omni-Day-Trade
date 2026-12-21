"""Ferramenta scripts/replay_scorecard.py: diagnostico DEMO somente-leitura
(consumidor real de engine.agents.memory_replay, frente 3 lote 3)."""
import importlib.util
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    'replay_scorecard', ROOT / 'scripts' / 'replay_scorecard.py')
rs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rs)


def test_sem_decisoes_devolve_json_vazio_sem_escrever(tmp_path, capsys):
    db = tmp_path / 'journal.sqlite'
    sqlite3.connect(db).close()
    antes = db.read_bytes()
    rc = rs.main(['--db', str(db), '--work-root', str(tmp_path)])
    assert rc == 0
    saida = json.loads(capsys.readouterr().out)
    assert saida == {'conta': 'DEMO', 'decisoes': 0, 'passo_dias': 7,
                     'cortes': []}
    assert db.read_bytes() == antes


def test_entrada_invalida_recusa(tmp_path, capsys):
    assert rs.main(['--db', str(tmp_path / 'nada.sqlite'),
                    '--work-root', str(tmp_path)]) == 2
    db = tmp_path / 'journal.sqlite'
    sqlite3.connect(db).close()
    assert rs.main(['--db', str(db), '--work-root', str(tmp_path),
                    '--passo-dias', '0']) == 2
    capsys.readouterr()
