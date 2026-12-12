"""Follow-up do item 6: o runner respeita o override de ambiente do piso
de payout (FOREX_MIN_PAYOUT_TOTAL), igual Settings e orquestrador.
Vazio/invalido/fora de faixa = default 1,75 com log SO da categoria.
Kill flag ODT_FLAG_ITEM6_PISO_ENV=0 volta ao default fixo."""
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def _mod():
    from scripts import aceite_1_live_demo as m
    return m


def test_env_ausente_usa_default_175():
    assert _mod()._resolve_min_payout_total({}) == Decimal('1.75')


def test_env_valido_respeitado():
    assert _mod()._resolve_min_payout_total(
        {'FOREX_MIN_PAYOUT_TOTAL': '2.05'}) == Decimal('2.05')


@pytest.mark.parametrize('valor', ['', '   ', 'abc', '0.5', '0.99', '101',
                                   'true', 'nan', 'inf', '-2'])
def test_env_invalido_ou_fora_de_faixa_cai_no_default_com_categoria(valor):
    logs = []
    out = _mod()._resolve_min_payout_total({'FOREX_MIN_PAYOUT_TOTAL': valor},
                                           log=logs.append)
    assert out == Decimal('1.75')
    assert logs == ['piso_payout_env_invalido']  # nunca o valor bruto


def test_kill_flag_zero_volta_ao_default_fixo():
    logs = []
    out = _mod()._resolve_min_payout_total(
        {'FOREX_MIN_PAYOUT_TOTAL': '2.05', 'ODT_FLAG_ITEM6_PISO_ENV': '0'},
        log=logs.append)
    assert out == Decimal('1.75') and logs == []


def test_constante_do_modulo_casa_com_o_resolvedor():
    m = _mod()
    assert m.MIN_PAYOUT_TOTAL == m._resolve_min_payout_total(os.environ)


def test_subprocess_adota_override_real():
    r = subprocess.run(
        [sys.executable, '-c',
         'from scripts.aceite_1_live_demo import MIN_PAYOUT_TOTAL as m;'
         ' print(m)'],
        env={**os.environ, 'FOREX_MIN_PAYOUT_TOTAL': '2.05'},
        cwd=str(REPO), capture_output=True, text=True, timeout=180)
    assert r.returncode == 0 and r.stdout.strip() == '2.05'


def test_subprocess_env_invalido_cai_no_default():
    r = subprocess.run(
        [sys.executable, '-c',
         'from scripts.aceite_1_live_demo import MIN_PAYOUT_TOTAL as m;'
         ' print(m)'],
        env={**os.environ, 'FOREX_MIN_PAYOUT_TOTAL': 'xyz'},
        cwd=str(REPO), capture_output=True, text=True, timeout=180)
    assert r.returncode == 0 and r.stdout.strip() == '1.75'


@pytest.mark.parametrize('valor', ['1', '1.0', '100'])
def test_borda_limites_exatos_da_faixa(valor):
    assert _mod()._resolve_min_payout_total(
        {'FOREX_MIN_PAYOUT_TOTAL': valor}) == Decimal(valor)


@pytest.mark.parametrize('flag', ['0', '2', 'off'])
def test_precedencia_kill_flag_sobre_env_valido(flag):
    logs = []
    out = _mod()._resolve_min_payout_total(
        {'FOREX_MIN_PAYOUT_TOTAL': '2.05', 'ODT_FLAG_ITEM6_PISO_ENV': flag},
        log=logs.append)
    assert out == Decimal('1.75') and logs == []
