"""Item 6 (ordem registrada 02/12, lote 2): payout na confianca exigida,
fase de VERIFICACAO - funcao pura, SEM wiring nos tiers vigentes.

Trava o contrato do aceite: payout 1,75/1,85/1,95 -> confianca exigida
sobe com o breakeven (51,28% em 1,95); payout ausente NUNCA vira 0
(fallback = piso 1,75, o mais exigente, logado)."""
import logging

import pytest

from engine.data.payout_peso import confianca_exigida
from engine.data.payout_rodizio import payout_velho


@pytest.mark.parametrize('payout,esperado', [
    (1.95, 1 / 1.95),   # 51,28% - numero pinado do aceite
    (1.85, 1 / 1.85),   # 54,05%
    (1.75, 1 / 1.75),   # 57,14%
])
def test_confianca_exigida_sobe_com_breakeven(payout, esperado):
    got = confianca_exigida(payout, piso=1.75)
    assert abs(got - esperado) < 1e-9
    assert round(got, 4) == round(esperado, 4)


def test_confianca_exigida_estritamente_decrescente_no_payout():
    vals = [confianca_exigida(p, piso=1.75) for p in (1.95, 1.85, 1.75)]
    assert vals[0] < vals[1] < vals[2]
    assert round(vals[0], 4) == 0.5128  # aceite: 51,28% em 1,95


def test_payout_ausente_nunca_vira_zero(caplog):
    with caplog.at_level(logging.WARNING, logger='odt.cadeia'):
        got = confianca_exigida(None, piso=1.75)
    assert got == 1 / 1.75 and got != 0
    assert 'payout_fallback' in caplog.text
    assert 'sem_payout_real' in caplog.text


@pytest.mark.parametrize('ruim', [0.95, 1.0, '1.95', float('nan'),
                                  float('inf'), True])
def test_payout_invalido_cai_no_piso_nunca_zero(ruim, caplog):
    with caplog.at_level(logging.WARNING, logger='odt.cadeia'):
        got = confianca_exigida(ruim, piso=1.75)
    assert got == 1 / 1.75 and got != 0
    assert 'payout_invalido' in caplog.text


def test_piso_invalido_fail_closed():
    for ruim in (None, 1.0, 0.5, '1.75', True, float('nan')):
        with pytest.raises(ValueError):
            confianca_exigida(1.95, piso=ruim)


def test_payout_velho_tratado_como_ausente_pelo_chamador():
    """Padrao de chamador (documentado, sem wiring): payout cuja sonda
    envelheceu (payout_rodizio.payout_velho, 600 s) entra como None ->
    cai no piso. Sem carimbo (pipeline legado) NAO e velho."""
    assert payout_velho(1000.0, 1000.0 + 601.0) is True
    assert payout_velho(None, 2000.0) is False
    velho = payout_velho(1000.0, 1601.0)
    got = confianca_exigida(None if velho else 1.95, piso=1.75)
    assert got == 1 / 1.75


def test_sem_wiring_fora_de_tests():
    """Wiring do item 6 (aprovacao do dono): SOMENTE o runner
    (scripts/aceite_1_live_demo.py) chama confianca_exigida, alem do
    proprio modulo. A medicao offline da issue 372
    (scripts/medicao_issues_372_432.py) so LE o campo gravado no
    cycle-log, sem chamar a funcao nem mudar gate - registrado aqui
    apos revisao. Qualquer outro arquivo NOVO derruba este teste -
    wiring novo passa por revisao antes."""
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parent.parent
    usos = []
    for pasta in ('engine', 'scripts'):
        for arq in (raiz / pasta).rglob('*.py'):
            if 'confianca_exigida' in arq.read_text(encoding='utf-8'):
                usos.append(arq.relative_to(raiz).as_posix())
    assert sorted(usos) == ['engine/data/payout_peso.py',
                            'scripts/aceite_1_live_demo.py',
                            'scripts/medicao_issues_372_432.py']
