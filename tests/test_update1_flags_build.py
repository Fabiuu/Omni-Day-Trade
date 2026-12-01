"""Pina o default FINAL do build do 1o update (decisao 15:23): tudo
LIGADO por padrao, '0' = rollback, valor estranho = fail-closed."""
from engine.ops.flags_update1 import DEFAULTS_BUILD, ligada


def test_default_final_do_build_e_ligado():
    # decisao 15:23: o build do update sai com default ON
    assert DEFAULTS_BUILD['ODT_MULTI_PAR'] is True
    assert DEFAULTS_BUILD['ODT_STAKE_CADEIA'] is True
    assert DEFAULTS_BUILD['ODT_PAR_HORA_SOMBRA'] is True
    assert ligada('ODT_MULTI_PAR', env={}) is True


def test_zero_e_rollback():
    assert ligada('ODT_MULTI_PAR', env={'ODT_MULTI_PAR': '0'}) is False
    assert ligada('ODT_MULTI_PAR', env={'ODT_MULTI_PAR': '1'}) is True


def test_valor_estranho_fail_closed():
    for ruim in ('2', 'sim', 'true', '', ' 1'):
        assert ligada('ODT_MULTI_PAR', env={'ODT_MULTI_PAR': ruim}) is False


def test_flag_desconhecida_nunca_liga():
    assert ligada('ODT_NAO_EXISTE', env={'ODT_NAO_EXISTE': '1'}) is False
    assert ligada('ODT_NAO_EXISTE', env={}) is False
