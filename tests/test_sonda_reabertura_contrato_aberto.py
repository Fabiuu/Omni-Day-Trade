"""Risco: a sonda de payout reabre a sessao dedicada com contrato aberto.
O que o Linux prova (fakes): a sessao principal nunca e tocada; com
compra em voo (comprando) a sonda nem abre nem propoe; nunca ha
'sonda_sessao_abriu' com pipeline_comprando verdadeiro; com contrato
ja comprado (comprando falso) a reabertura so ocorre na sessao
DEDICADA e fora da pausa de borda. O que so o Driver prova: OTP/REST
da reabertura contra o corretor real com contrato aberto."""
import itertools

from tests.test_v22x37zz28i_sessao_propria import _Dedic, _roda, _Feed, _Sess


def test_compra_em_voo_nao_abre_nem_propoe_nem_toca_a_principal():
    _Dedic.instancias.clear()
    main = _Sess()
    logs = _roda(main, {'A': _Feed()}, lambda: _Dedic(), 200,
                 comprando=lambda: True)
    assert _Dedic.instancias == []
    assert main.calls == []
    assert [l for l in logs if l.get('gate_reason') in (
        'sonda_sessao_abriu', 'sonda_sessao_fechou')] == []


def test_contrato_aberto_pos_compra_reabre_so_na_sessao_dedicada():
    _Dedic.instancias.clear()
    main = _Sess()
    # comprando falso = recibo ja gravado, contrato aberto aguardando
    logs = _roda(main, {'A': _Feed()}, lambda: _Dedic(fecha_apos=2), 400,
                 comprando=lambda: False)
    assert len(_Dedic.instancias) >= 2          # reabriu
    assert main.calls == []                      # principal intacta
    assert all(l['pipeline_comprando'] is False for l in logs
               if l.get('gate_reason') == 'sonda_sessao_abriu')
    # cada reabertura fora da pausa de borda (E-100..E+15 e ultimos 120 s)
    for l in logs:
        if l.get('gate_reason') == 'sonda_sessao_abriu':
            t = l['sonda_t_borda_s']
            assert 15 <= t < 780


def test_nunca_abre_com_comprando_verdadeiro_mesmo_alternando():
    _Dedic.instancias.clear()
    main = _Sess()
    ciclo = itertools.cycle([False, True, True, False, True])
    logs = _roda(main, {'A': _Feed()}, lambda: _Dedic(fecha_apos=1), 500,
                 comprando=lambda: next(ciclo))
    abriu = [l for l in logs if l.get('gate_reason') == 'sonda_sessao_abriu']
    assert abriu
    assert main.calls == []
