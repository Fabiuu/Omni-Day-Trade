"""Um aviso de divergencia por contrato no journal DEMO persistido."""
import json
import sqlite3
from contextlib import closing

import pytest

from scripts import aceite_1_live_demo as runner


@pytest.mark.parametrize('primeiro_diverge', [True, False],
                         ids=['divergencia-inicial', 'divergencia-no-replay'])
def test_payout_replay_nao_duplica_nem_substitui_journal(tmp_path, primeiro_diverge):
    caminho = tmp_path / 'demo.sqlite'
    eventos = []

    def frame(payout):
        return json.dumps({'proposal_open_contract': {'buy_price': .95, 'payout': payout}})

    def registrar(db, epoch, payout, contrato):
        runner._registra_payout_comprado(db, lambda: epoch, frame(payout),
                                         contrato, log_event=eventos.append)

    def linhas(db):
        return db.execute('SELECT contract_id, decision_id, cotado, comprado, '
                          'divergente, recorded_epoch FROM payout_comprado_journal '
                          'ORDER BY contract_id').fetchall()

    with closing(sqlite3.connect(caminho, isolation_level=None)) as db:
        db.executescript('''
            CREATE TABLE decisions (id INTEGER PRIMARY KEY, payout REAL);
            CREATE TABLE order_intents (contract_id INTEGER PRIMARY KEY, decision_id INTEGER);
            INSERT INTO decisions VALUES (1, 1.90), (2, 1.90);
            INSERT INTO order_intents VALUES (804, 1), (805, 2);
        ''')
        primeiro_payout = 1.75 if primeiro_diverge else 1.76
        registrar(db, 123, primeiro_payout, 804)
        original, = linhas(db)
        assert original == pytest.approx((
            804, 1, 1.9, primeiro_payout / .95, int(primeiro_diverge), 123))
        assert len(eventos) == int(primeiro_diverge)

    with closing(sqlite3.connect(caminho, isolation_level=None)) as db:
        registrar(db, 456, 1.75, 804)
        assert len(eventos) == 1
        assert eventos[0]['payout_comprado'] == pytest.approx(1.75 / .95)

    with closing(sqlite3.connect(caminho, isolation_level=None)) as db:
        registrar(db, 600, 1.75, 804)
        registrar(db, 789, 1.76, 804)
        assert linhas(db) == [original]
        assert len(eventos) == 1
        registrar(db, 789, 1.75, 805)
        original_depois, outro = linhas(db)
        assert original_depois == original
        assert outro == pytest.approx((805, 2, 1.9, 1.75/.95, 1, 789))
        assert db.execute('SELECT contract_id FROM payout_comprado_aviso '
                          'ORDER BY contract_id').fetchall() == [(804,), (805,)]
    assert len(eventos) == 2
