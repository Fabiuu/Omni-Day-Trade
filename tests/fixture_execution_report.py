"""Read-only reporting of T234 synthetic lifecycle evidence, never actual P&L.

Ferramenta de teste (frente 3 lote 3): movido de engine/jobs/ para
tests/, onde fica o unico consumidor; nao e modulo do motor.
"""
import math


def fixture_execution_report(conn):
    marker=conn.execute("SELECT value FROM engine_state WHERE key='isolated_fixture_db'").fetchone()
    if marker is None or marker[0]!='true':
        raise ValueError('isolated_fixture_database_required')
    rows=conn.execute('SELECT state,profit FROM demo_fixture_cycles ORDER BY sequence').fetchall()
    counts=dict(reserved=0,uncertain=0,settled=0)
    profits=[]
    for state,profit in rows:
        if state not in counts:raise ValueError('unknown_fixture_state')
        counts[state]+=1
        if state=='settled':
            if type(profit) not in (int,float) or not math.isfinite(profit):
                raise ValueError('invalid_fixture_profit')
            profits.append(profit)
        elif profit is not None:raise ValueError('unfinished_cycle_has_profit')
    return dict(schema='omnidayt.fixture_execution_report.v1',
                evidence_kind='synthetic_fixture',calibrated=False,
                broker_settlement_verified=False,profit=None,measured_trades=0,
                fixture_cycles=len(rows),fixture_states=counts,
                fixture_wins=sum(x>0 for x in profits),
                fixture_losses=sum(x<0 for x in profits),
                fixture_flat=sum(x==0 for x in profits),
                fixture_profit_total=math.fsum(profits),
                fixture_gains=math.fsum(x for x in profits if x>0),
                fixture_losses_total=-math.fsum(x for x in profits if x<0),
                fixture_blocked=bool(counts['reserved'] or counts['uncertain']),
                warning='Synthetic fixture accounting only; not demo or real profit.')
