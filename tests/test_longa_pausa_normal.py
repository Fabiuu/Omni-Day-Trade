"""Contrato offline da pausa do pai, sem broker, processo filho ou relógio real."""
import hashlib
import json
import sqlite3

import pytest

from scripts.evidencia_harness import longa_demo_windows as roteiro

AGORA = 1_800_000_000
INICIO = '2027-01-15T08:15:00Z'
BUILD = 'b' * 40
EXE = 'e' * 64


def _cenario(root):
    db = root / 'intents.sqlite'
    flag = root / 'PAUSA_NORMAL'
    chamadas = []
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE order_intents (state TEXT, settle_profit TEXT)')

    def roda(*, pausa_depois_de_a=False):
        def spawn(parte, fim):
            chamadas.append((parte, fim))
            with sqlite3.connect(db) as conn:
                conn.execute('INSERT INTO order_intents VALUES (?, ?)',
                             ('settled', '1.00' if parte == 'A' else '-0.25'))
            if parte == 'A' and pausa_depois_de_a:
                flag.touch()
            return 0

        return roteiro.roda_longa(janela_inicio=INICIO, spawn=spawn,
                                 agora=AGORA, work_root=root, db_path=db,
                                 build=BUILD, exe_sha256=EXE)

    return roda, flag, chamadas


@pytest.mark.parametrize('parte', ['A', 'B'])
def test_pausa_normal_bloqueia_abertura_da_parte(tmp_path, parte):
    roda, flag, chamadas = _cenario(tmp_path)
    if parte == 'A':
        flag.touch()
    with pytest.raises(roteiro.PausaNormal) as exc:
        roda(pausa_depois_de_a=parte == 'B')
    assert exc.value.parte == parte
    assert [p for p, _ in chamadas] == ([] if parte == 'A' else ['A'])
    assert (tmp_path / 'checkpoint-A.json').exists() == (parte == 'B')
    assert not (tmp_path / 'checkpoint-B.json').exists()


def test_retoma_b_sem_repetir_a_ou_regravar_checkpoint(tmp_path):
    roda, flag, chamadas = _cenario(tmp_path)
    with pytest.raises(roteiro.PausaNormal):
        roda(pausa_depois_de_a=True)
    cp = tmp_path / 'checkpoint-A.json'
    raw = cp.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    a = json.loads(raw)
    flag.unlink()

    ev = roda()

    assert chamadas == [('A', a['fim_utc']),
                        ('B', a['fim_utc'] + roteiro.PARTE_MINUTOS * 60)]
    assert cp.read_bytes() == raw
    assert ev['checkpoint_A'] == digest
    assert ev['totais'] == {'settled': 2, 'resolved_no_buy': 0}
    resumo = json.loads((tmp_path / roteiro.RESUMO_NOME).read_bytes())
    assert [(p['parte'], p['trades'], p['acertos']) for p in resumo['partes']] == [
        ('A', 1, 1), ('B', 1, 0)]
    assert resumo['partes'][1]['checkpoint_anterior'] == digest


def test_retoma_rejeita_checkpoint_invalido_antes_de_abrir_b(tmp_path):
    roda, flag, chamadas = _cenario(tmp_path)
    with pytest.raises(roteiro.PausaNormal):
        roda(pausa_depois_de_a=True)
    cp = tmp_path / 'checkpoint-A.json'
    adulterado = cp.read_bytes() + b'\n'
    cp.write_bytes(adulterado)
    flag.unlink()

    with pytest.raises(ValueError, match='checkpoint'):
        roda()

    assert [parte for parte, _ in chamadas] == ['A']
    assert cp.read_bytes() == adulterado
    assert not (tmp_path / 'checkpoint-B.json').exists()
