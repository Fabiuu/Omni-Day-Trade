import scripts.aceite_1_live_demo as m
from decimal import Decimal


def test_diag_razoes_e_contagens():
    c = [dict(symbol='A', payout=Decimal('1.8'), feed_ok=True),
         dict(symbol='B', payout=None, feed_ok=True),
         dict(symbol='C', payout=None, feed_ok=True, payout_velho=True),
         dict(symbol='D', payout=Decimal('1.5'), feed_ok=True),
         dict(symbol='E', payout=Decimal('1.8'), feed_ok=False)]
    d = m._diag_borda_a(c, demo_relax_piso=False, min_payout=Decimal('1.75'))
    assert d['candidatos_n'] == 5 and d['feed_ok_n'] == 4
    assert d['payout_ok_n'] == 3 and d['elegiveis_n'] == 1
    assert d['excluidos'] == {'B': 'sem_payout', 'C': 'payout_velho',
                              'D': 'payout_abaixo_piso', 'E': 'feed_stale'}
    d2 = m._diag_borda_a(c, demo_relax_piso=True, min_payout=Decimal('1.75'))
    assert d2['elegiveis_n'] == 2


def test_campos_na_allowlist_e_nos_pontos_de_log():
    src = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    for k in ("'ranking', 'top2'", "'excluidos'", "'fila_n'", "'ocupados'"):
        assert k in src
    assert "gate_reason='fila_borda'" in src
    assert "ocupados=sorted(_pares_ocupados))" in src
    assert src.count('**_diag_a') == 2
