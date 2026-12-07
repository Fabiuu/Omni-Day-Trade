"""Medicao do payout do sinal: cotado disponivel vs usado na decisao.

Medicao pura: compara o payout disponivel para o contrato do sinal com o
payout que a decisao de fato usou e devolve um registro aditivo para o
journal. NUNCA bloqueia, NUNCA altera decisao, ordem ou dinheiro.

Convencao TOTAL (stake+lucro) nas duas pontas. Divergencia quando
|disponivel - usado| > TOLERANCIA_DIVERGENCIA_PAYOUT. Lado ausente,
invalido ou nao-finito = registro None (padrao None-esconde da medicao).
"""
import math
import os

TOLERANCIA_DIVERGENCIA_PAYOUT = 0.05
FLAG_ITEM11 = 'ODT_ITEM11_PAYOUT_SINAL'
_VALORES_ON = ('1', 'true', 'yes', 'on')
_VALORES_OFF = ('0', 'false', 'no', 'off')


def le_flag_item11(env=None):
    """Le a flag da medicao. Ligada por padrao (medicao pura).

    '1'/'true'/'yes'/'on' liga; '0'/'false'/'no'/'off' desliga
    (case-insensitive). Valor invalido: recusa o valor e cai no default
    ligado, devolvendo (True, erro) para o chamador logar o erro de forma
    clara - uma flag de medicao NUNCA derruba o ciclo (ajuste aprovado
    03/12).
    """
    environ = os.environ if env is None else env
    bruto = environ.get(FLAG_ITEM11)
    if bruto is None:
        return True, None
    valor = str(bruto).strip().lower()
    if valor in _VALORES_ON:
        return True, None
    if valor in _VALORES_OFF:
        return False, None
    return True, 'flag_invalida_%s=%r' % (FLAG_ITEM11, bruto)


def mede_payout_sinal(disponivel, *, fonte, usado, origem_usado, duration_s,
                      tipo='forex'):
    """Registro da medicao para o journal, ou None (None-esconde).

    disponivel: payout cotado do contrato do sinal (convencao TOTAL).
    usado: payout que a decisao de fato usou (convencao TOTAL).
    divergente = |disponivel - usado| > TOLERANCIA_DIVERGENCIA_PAYOUT.
    """
    for valor in (disponivel, usado):
        if (type(valor) not in (int, float) or isinstance(valor, bool)
                or not math.isfinite(valor)):
            return None
    if type(duration_s) is not int or isinstance(duration_s, bool) or duration_s <= 0:
        return None
    # Round antes da comparacao: 1.80 - 1.75 = 0.050000000000000044 em
    # binario; sem o round o limite exato da tolerancia divergia.
    divergencia = round(abs(float(disponivel) - float(usado)), 6)
    registro = dict(
        payout_disponivel=float(disponivel),
        payout_fonte=str(fonte),
        payout_usado=float(usado),
        contrato_duration_s=duration_s,
        contrato_tipo=str(tipo),
        divergencia=divergencia,
        divergente=divergencia > TOLERANCIA_DIVERGENCIA_PAYOUT,
    )
    # Origem do usado so consta quando conhecida (None-esconde).
    if origem_usado is not None:
        registro['payout_origem'] = str(origem_usado)
    return registro


def mede_payout_comprado(cotado, *, comprado):
    """Medicao do payout COMPRADO (item 11, aprovacao do dono):
    payout cotado na decisao vs payout do contrato de fato comprado
    (poc['payout'] / buy_price do frame POC), convencao TOTAL nas duas
    pontas.

    Registro aditivo para o journal; NUNCA bloqueia, NUNCA altera
    decisao, ordem, settlement ou dinheiro. Divergente quando
    |cotado - comprado| > TOLERANCIA_DIVERGENCIA_PAYOUT. Lado ausente,
    invalido ou nao-finito = None (padrao None-esconde da medicao).
    """
    for valor in (cotado, comprado):
        if (type(valor) not in (int, float) or isinstance(valor, bool)
                or not math.isfinite(valor) or valor <= 0):
            return None
    # Round antes da comparacao: mesma razao do round de
    # mede_payout_sinal (1.80 - 1.75 = 0.050000000000000044 em binario).
    divergencia = round(abs(float(cotado) - float(comprado)), 6)
    return dict(
        payout_cotado=float(cotado),
        payout_comprado=float(comprado),
        divergente=divergencia > TOLERANCIA_DIVERGENCIA_PAYOUT)
