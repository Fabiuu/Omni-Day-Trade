"""Roteiro Windows da DEMO longa: duas partes de 210 min em cadeia, offline."""
import sqlite3

import pytest

from scripts.evidencia_harness import longa_demo_windows as roteiro


def _db(path, estados):
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE IF NOT EXISTS order_intents'
                 ' (state TEXT, settle_profit TEXT)')
    conn.executemany('INSERT INTO order_intents VALUES (?, ?)',
                     [(e, None) for e in estados])
    conn.commit()
    conn.close()


def _spawn_grava(db, chamadas, estados_por_parte, exits=None):
    def spawn(parte, fim_epoch):
        chamadas.append((parte, fim_epoch))
        _db(db, estados_por_parte[parte])
        return (exits or {}).get(parte, 0)
    return spawn


def _inicio_grade(agora):
    from datetime import datetime, timezone
    ep = ((int(agora) // 900) * 900) + 900
    return ep, datetime.fromtimestamp(ep, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def test_duas_partes_em_cadeia_com_checkpoints(tmp_path):
    db = tmp_path / 'db.sqlite'
    agora = 1_800_000_000
    inicio, iso = _inicio_grade(agora)
    chamadas = []
    spawn = _spawn_grava(db, chamadas, {'A': ['settled', 'resolved_no_buy'],
                                        'B': ['settled', 'settled']})
    ev = roteiro.roda_longa(janela_inicio=iso, spawn=spawn,
                            agora=agora, work_root=tmp_path, db_path=db,
                            build='b' * 40, exe_sha256='e' * 64)
    assert [c[0] for c in chamadas] == ['A', 'B']
    assert chamadas[0][1] == inicio + 210 * 60
    assert chamadas[1][1] == inicio + 2 * 210 * 60
    assert ev['partes'] == ['A', 'B']
    assert ev['totais'] == {'settled': 3, 'resolved_no_buy': 1}
    assert len(ev['checkpoint_A']) == 64 and len(ev['checkpoint_B']) == 64


def test_falha_na_parte_a_aborta_antes_da_b(tmp_path):
    db = tmp_path / 'db.sqlite'
    agora = 1_800_000_000
    _, iso = _inicio_grade(agora)
    chamadas = []
    spawn = _spawn_grava(db, chamadas, {'A': ['settled']}, exits={'A': 1})
    with pytest.raises(roteiro.ParteFalhou):
        roteiro.roda_longa(janela_inicio=iso,
                           spawn=spawn, agora=agora, work_root=tmp_path,
                           db_path=db, build='b' * 40, exe_sha256='e' * 64)
    assert [c[0] for c in chamadas] == ['A']


def test_intent_nao_terminal_aborta_sem_checkpoint(tmp_path):
    db = tmp_path / 'db.sqlite'
    agora = 1_800_000_000
    _, iso = _inicio_grade(agora)
    chamadas = []
    spawn = _spawn_grava(db, chamadas, {'A': ['bought_unrecorded']})
    with pytest.raises(ValueError):
        roteiro.roda_longa(janela_inicio=iso,
                           spawn=spawn, agora=agora, work_root=tmp_path,
                           db_path=db, build='b' * 40, exe_sha256='e' * 64)
    assert not list(tmp_path.glob('checkpoint-*.json'))


def test_janela_fora_da_grade_recusada(tmp_path):
    with pytest.raises(ValueError):
        roteiro.roda_longa(janela_inicio='2027-01-12T00:07:30Z', spawn=lambda *a: 0,
                           agora=1_800_000_000, work_root=tmp_path,
                           db_path=tmp_path / 'db.sqlite',
                           build='b' * 40, exe_sha256='e' * 64)
