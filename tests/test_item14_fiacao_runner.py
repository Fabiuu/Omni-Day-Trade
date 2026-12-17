"""Guardas da fiacao do regime no runner do item 14.

Mutantes que morrem:
(a) helper sempre None => os testes 2 e 3 falham;
(b) chave 'regime' incluida mesmo quando None => o teste 3 falha.
"""
import ast

import scripts.aceite_1_live_demo as runner
from engine.application.candidatos_borda import montar_candidatos
from engine.data.plano_borda import plano_borda


# --- helper do runner ---

def test_helper_regime_valido():
    pk3 = {'contexts': {'frxEURUSD': {'regime': 'trend'}}}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') == 'trend'

    pk3 = {'contexts': {'frxEURUSD': {'regime': 'sideways'}}}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') == 'sideways'


def test_helper_regime_ausente_ou_invalido_retorna_none():
    pk3 = {'contexts': {'frxEURUSD': {}}}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') is None

    pk3 = {'contexts': {'frxEURUSD': {'regime': None}}}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') is None

    pk3 = {'contexts': {'frxEURUSD': {'regime': 123}}}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') is None

    pk3 = {'contexts': {}}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') is None

    pk3 = {'contexts': {'frxGBPUSD': {'regime': 'trend'}}}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') is None

    assert runner._regime_para_selecao_3b({}, 'frxEURUSD') is None


def test_helper_regime_invalido_passa_fail_closed():
    pk3 = {'contexts': {'frxEURUSD': {'regime': 'lateral'}}}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') == 'lateral'


# --- ponta a ponta pela cadeia publica ---

def test_selecao_com_regime_lateral_vira_sombra():
    selecoes = [{'symbol': 'frxEURUSD', 'direction': 'CALL',
                 'confianca': 0.60, 'regime': 'sideways'}]
    r = montar_candidatos(selecoes, mapa=None)
    # Regra 20 ligada: lateral fraco vira sombra (padrao desligada compra).
    p = plano_borda(r['candidatos'], [], calibrada=True,
                    regra20_ativa=True)
    plano = p['planos'][0]
    assert plano['sombra'] is True
    assert plano['stake'] == 0.0
    assert 'mercado_lateral_sombra' in plano['motivos']


def test_selecao_sem_regime_nao_vira_sombra():
    selecoes = [{'symbol': 'frxEURUSD', 'direction': 'CALL',
                 'confianca': 0.60}]
    r = montar_candidatos(selecoes, mapa=None)
    p = plano_borda(r['candidatos'], [], calibrada=True)
    plano = p['planos'][0]
    assert plano['sombra'] is False
    assert plano['stake'] == 0.5
    assert 'tier_metade' in plano['motivos']
    assert 'mercado_lateral_sombra' not in plano['motivos']


# --- guarda AST ---

def _modulo_runner():
    with open(runner.__file__, 'r', encoding='utf-8') as fh:
        return ast.parse(fh.read(), filename=runner.__file__)


def _e_subscript_regime(node):
    return (
        isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Subscript)
        and isinstance(node.targets[0].slice, ast.Constant)
        and node.targets[0].slice.value == 'regime'
    )


def _tem_compare_isnot_none(test):
    for node in ast.walk(test):
        if (
            isinstance(node, ast.Compare)
            and any(isinstance(op, ast.IsNot) for op in node.ops)
            and any(
                isinstance(comp, ast.Constant) and comp.value is None
                for comp in node.comparators
            )
        ):
            return True
    return False


def test_guarda_ast_helper_unico_em_module_level():
    modulo = _modulo_runner()
    helpers = [
        node for node in modulo.body
        if isinstance(node, ast.FunctionDef)
        and node.name == '_regime_para_selecao_3b'
    ]
    assert len(helpers) == 1


def test_guarda_ast_call_dentro_do_for_de_s3():
    modulo = _modulo_runner()
    achou = False
    for node in ast.walk(modulo):
        if (
            isinstance(node, ast.For)
            and isinstance(node.target, ast.Name)
            and node.target.id == '_s3'
        ):
            for sub in ast.walk(node):
                if (
                    isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Name)
                    and sub.func.id == '_regime_para_selecao_3b'
                ):
                    achou = True
    assert achou is True


def test_guarda_ast_regime_so_e_atribuido_quando_nao_none():
    modulo = _modulo_runner()
    achou = False
    for node in ast.walk(modulo):
        if isinstance(node, ast.If) and _tem_compare_isnot_none(node.test):
            for sub in ast.walk(node):
                if _e_subscript_regime(sub):
                    achou = True
    assert achou is True
