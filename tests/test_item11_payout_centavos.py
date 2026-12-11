"""Payout comprado na borda da tolerancia, com valores monetarios em centavos."""
import json
import sqlite3

import pytest

from scripts import aceite_1_live_demo as runner


@pytest.mark.parametrize(('stake', 'payout', 'divergente'), [
    pytest.param(.95, 1.76, False, id='stake-95c-arredondado-dentro'),
    pytest.param(.95, 1.75, True, id='stake-95c-um-centavo-fora'),
    pytest.param(.20, .37, False, id='diferenca-exata-005'),
])
def test_payout_comprado_registra_centavos_sem_falso_positivo(
        stake, payout, divergente):
    with sqlite3.connect(':memory:', isolation_level=None) as conn:
        conn.executescript('''
            CREATE TABLE decisions (id INTEGER PRIMARY KEY, payout REAL);
            CREATE TABLE order_intents (contract_id INTEGER, decision_id INTEGER);
            INSERT INTO decisions VALUES (1, 1.90);
            INSERT INTO order_intents VALUES (804, 1);
        ''')
        eventos = []
        runner._registra_payout_comprado(
            conn, lambda: 123, json.dumps({'proposal_open_contract': {
                'buy_price': stake, 'payout': payout,
            }}), 804, log_event=eventos.append)
        assert conn.execute(
            'SELECT cotado, comprado, divergente FROM payout_comprado_journal'
        ).fetchone() == pytest.approx((1.90, payout / stake, int(divergente)))
        assert len(eventos) == int(divergente)
