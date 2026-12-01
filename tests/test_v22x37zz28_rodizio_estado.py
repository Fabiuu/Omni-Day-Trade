from engine.data.payout_rodizio import (Rodizio, em_pausa_de_borda,
                                        payout_velho, TETO_POR_MIN)

S = ['A', 'B', 'C']


def test_pausa_de_borda():
    assert em_pausa_de_borda(900 * 10 - 100)
    assert em_pausa_de_borda(900 * 10 + 14)
    assert not em_pausa_de_borda(900 * 10 + 15)
    assert not em_pausa_de_borda(900 * 10 + 799)


def test_payout_velho():
    assert payout_velho(0, 601) and not payout_velho(0, 600)
    assert not payout_velho(None, 10 ** 9)


def test_rodizio_gira_e_respeita_intervalo():
    r = Rodizio(S)
    assert r.devido(0) and r.proximo_par(0) == 'A'
    assert not r.devido(4.9)
    assert r.devido(5.0) and r.proximo_par(5.0) == 'B'
    r.ok(5.0)
    assert r.proximo_par(10.0) == 'C' and r.proximo_par(15.0) == 'A'


def test_backoff_e_volta_apos_3_sucessos():
    r = Rodizio(S)
    r.proximo_par(0); r.erro(0)
    assert r.intervalo_s == 10.0 and not r.devido(59.9) and r.devido(60.0)
    r.proximo_par(60); r.ok(60); r.proximo_par(130); r.ok(130)
    assert r.intervalo_s == 10.0
    r.proximo_par(200); r.ok(200)
    assert r.intervalo_s == 5.0


def test_dois_erros_pausam_ate_a_proxima_borda():
    r = Rodizio(S)
    r.proximo_par(0); r.erro(0, 500)
    r.proximo_par(60); r.erro(60, 500)
    assert not r.devido(400) and r.devido(561)


def test_teto_por_minuto():
    r = Rodizio(['A'] * 30, teto_por_min=TETO_POR_MIN)
    t = 0.0
    n = 0
    r._proxima = 0
    while n < 25:
        if r.devido(t):
            r.proximo_par(t); r._proxima = 0; n += 1
        else:
            break
    assert n == TETO_POR_MIN
    assert r.devido(60.0)
