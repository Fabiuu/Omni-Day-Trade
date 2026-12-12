"""Resumo unico por parte da longa (ordem do dono): trades, acertos,
RAM/CPU pico, reconexoes. Offline, sem broker/PC."""
import json
import sqlite3

import pytest

from scripts.evidencia_harness import longa_demo_windows as roteiro


def _db(path, linhas):
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE IF NOT EXISTS order_intents'
                 ' (state TEXT, settle_profit TEXT)')
    conn.executemany('INSERT INTO order_intents VALUES (?, ?)', linhas)
    conn.commit()
    conn.close()


def _grade(agora):
    from datetime import datetime, timezone
    ep = ((int(agora) // 900) * 900) + 900
    return ep, datetime.fromtimestamp(ep, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _spawn(db, chamadas, por_parte, exits=None):
    def spawn(parte, fim_epoch):
        chamadas.append(parte)
        _db(db, por_parte[parte])
        return (exits or {}).get(parte, 0)
    return spawn


MET = {'ram_pico_mb': 512.0, 'cpu_pico_pct': 61.0}


def test_resumo_por_parte_com_delta_e_metricas(tmp_path):
    db = tmp_path / 'db.sqlite'
    agora = 1_800_000_000
    inicio, iso = _grade(agora)
    _spawn_fake = _spawn(db, [], {
        'A': [('settled', '1.00'), ('settled', '-0.50'), ('resolved_no_buy', None)],
        'B': [('settled', '0.75')]})
    ev = roteiro.roda_longa(janela_inicio=iso, spawn=_spawn_fake, agora=agora,
                            work_root=tmp_path, db_path=db, build='b' * 40,
                            exe_sha256='e' * 64, amostrador=lambda parte: MET)
    resumo = json.loads((tmp_path / 'resumo-longa.json').read_text())
    assert [p['parte'] for p in resumo['partes']] == ['A', 'B']
    a, b = resumo['partes']
    assert a['trades'] == 2 and a['acertos'] == 1 and a['resolved_no_buy'] == 1
    # delta da parte B: so o que entrou depois do fim da A (sem dupla contagem)
    assert b['trades'] == 1 and b['acertos'] == 1 and b['resolved_no_buy'] == 0
    assert a['metricas'] == {**MET, 'reconexoes': 0}
    assert a['checkpoint'] == ev['checkpoint_A']
    assert a['inicio_utc'] == inicio and a['fim_utc'] == inicio + 210 * 60


def test_resumo_da_parte_a_persiste_se_b_falha(tmp_path):
    db = tmp_path / 'db.sqlite'
    agora = 1_800_000_000
    _, iso = _grade(agora)
    _spawn_fake = _spawn(db, [], {'A': [('settled', '1.00')]}, exits={'B': 1})
    _spawn_fake('A', 0)  # parte A via roda_longa abaixo nao: semeando nao; reset
    (tmp_path / 'db.sqlite').unlink()
    chamadas = []
    _spawn_fake = _spawn(db, chamadas, {'A': [('settled', '1.00')], 'B': []},
                         exits={'B': 1})
    with pytest.raises(roteiro.ParteFalhou):
        roteiro.roda_longa(janela_inicio=iso, spawn=_spawn_fake, agora=agora,
                           work_root=tmp_path, db_path=db, build='b' * 40,
                           exe_sha256='e' * 64, amostrador=lambda parte: MET)
    resumo = json.loads((tmp_path / 'resumo-longa.json').read_text())
    assert [p['parte'] for p in resumo['partes']] == ['A']


def test_amostrador_sanitizado_e_valor_invalido_recusado(tmp_path):
    db = tmp_path / 'db.sqlite'
    agora = 1_800_000_000
    _, iso = _grade(agora)
    sujo = dict(MET, token='x' * 20, caminho='C:/Users/alguem')
    spawn = _spawn(db, [], {'A': [('settled', '1.00')], 'B': []})
    roteiro.roda_longa(janela_inicio=iso, spawn=spawn, agora=agora,
                       work_root=tmp_path, db_path=db, build='b' * 40,
                       exe_sha256='e' * 64, amostrador=lambda parte: sujo)
    bruto = (tmp_path / 'resumo-longa.json').read_text()
    assert 'token' not in bruto and 'caminho' not in bruto and 'alguem' not in bruto
    (tmp_path / 'resumo-longa.json').unlink()
    (tmp_path / 'db.sqlite').unlink()
    spawn = _spawn(db, [], {'A': [('settled', '1.00')]})
    with pytest.raises(ValueError):
        roteiro.roda_longa(janela_inicio=iso, spawn=spawn, agora=agora,
                           work_root=tmp_path, db_path=db, build='b' * 40,
                           exe_sha256='e' * 64,
                           amostrador=lambda parte: {'ram_pico_mb': -1})
