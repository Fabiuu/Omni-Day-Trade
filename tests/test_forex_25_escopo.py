"""v22x36k (Driver / assistente): reproduz o DirectionalContractError
invalid_scope dos 25 pares forex (a causa PROVADA: extra_symbols com frx e
rejeitado por _extra_ok). NAO altera o test_directional_contract.py existente
(regra: alterar esse teste exige OK do assistente)."""
import pytest

from engine.agents.directional_contract import (
    DirectionalContractError, build_directional_vote)
from engine.data.deriv_demo_readonly import PAIRS
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112


def _scope(symbol):
    return dict(broker='deriv', asset_class='forex', product='options',
                contract_family='rise_fall', environment='demo', symbol=symbol,
                duration_s=900, decision_id='d1', signal_id='s1',
                horizon_id='h1', evidence_asof_ms=1800000000000,
                weight_version='w1', config_version='c1', memory_version='m1')


def test_universo_25_tem_os_pares_fora_de_pairs():
    # a causa: PAIRS e so 3; os 22 restantes (incl. EURAUD/EURCAD) sao frx
    extras = frozenset(s for s in FOREX_UNIVERSE_20261112 if s not in PAIRS)
    assert len(FOREX_UNIVERSE_20261112) == 25
    assert len(PAIRS) == 3
    assert 'frxEURAUD' in extras and 'frxEURCAD' in extras
    assert all(s.startswith('frx') for s in extras)


def test_extra_symbols_com_frx_e_invalid_scope():
    # linha 3332 do aceite_1: os pares fora de PAIRS viram extra_symbols;
    # _extra_ok rejeita frx em extra_symbols -> invalid_scope (o erro do Driver)
    extras = frozenset(s for s in FOREX_UNIVERSE_20261112 if s not in PAIRS)
    with pytest.raises(DirectionalContractError, match='invalid_scope'):
        build_directional_vote(
            {}, trusted_scope=_scope('frxEURAUD'),
            eligible_symbols=frozenset({'frxEURAUD'}),
            received_mono={}, now_mono=100,
            profile='forex_v1', trusted_stake=1, extra_symbols=extras)


def test_forex_sem_extra_symbols_nao_da_invalid_scope():
    # o alinhamento do escopo: forex NAO usa extra_symbols (ele e so para
    # synthetic_index opt-in). Sem extra_symbols (None), o escopo frx e valido
    # (NAO relaxa o gate - o _extra_ok continua rejeitando frx em extra_symbols).
    out = build_directional_vote(
        {}, trusted_scope=_scope('frxEURAUD'),
        eligible_symbols=frozenset({'frxEURAUD'}),
        received_mono={}, now_mono=100,
        profile='forex_v1', trusted_stake=1, extra_symbols=None)
    assert out is not None
