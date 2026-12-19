"""Guardas da fiacao do regime no runner do item 14.

Shape vivo de contexts: por papel (contexts[agent.name], regime no
contexto do papel de volatilidade), nunca por simbolo. Os testes do
helper usam esse shape; o shape por simbolo nao e fonte no runner.

Mutantes que morrem:
(a) helper sempre None => os testes 2 e 3 falham;
(b) chave 'regime' incluida mesmo quando None => o teste 3 falha;
(c) helper lendo contexts[symbol] => o shape vivo retorna None e
    os testes do helper e da sombra lateral falham.
"""
import ast

import scripts.aceite_1_live_demo as runner
from engine.application.candidatos_borda import montar_candidatos
from engine.data.plano_borda import plano_borda


# --- helper do runner ---

def _pk3_vivo(regime):
    # Shape vivo: contexts por papel, regime so no papel de
    # volatilidade; os demais papeis nao carregam a chave.
    return {'contexts': {
        'favor': {'indicators': {}},
        'analyst_technical': {'indicators': {}},
        'analyst_volatility': {'indicators': {}, 'close': 1.1,
                               'regime': regime},
    }}


def test_helper_regime_valido():
    assert runner._regime_para_selecao_3b(
        _pk3_vivo('trend'), 'frxEURUSD') == 'trend'
    assert runner._regime_para_selecao_3b(
        _pk3_vivo('sideways'), 'frxEURUSD') == 'sideways'


def test_helper_regime_ausente_ou_invalido_retorna_none():
    pk3 = {'contexts': {'analyst_volatility': {'indicators': {}}}}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') is None

    assert runner._regime_para_selecao_3b(
        _pk3_vivo(None), 'frxEURUSD') is None
    assert runner._regime_para_selecao_3b(
        _pk3_vivo(123), 'frxEURUSD') is None
    assert runner._regime_para_selecao_3b(
        _pk3_vivo(''), 'frxEURUSD') is None

    pk3 = {'contexts': {}}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') is None

    assert runner._regime_para_selecao_3b({}, 'frxEURUSD') is None
    assert runner._regime_para_selecao_3b(None, 'frxEURUSD') is None
    pk3 = {'contexts': 'quebrado'}
    assert runner._regime_para_selecao_3b(pk3, 'frxEURUSD') is None


def test_helper_regime_invalido_passa_fail_closed():
    # Regime de outra fonte com outro vocabulario nao passa para a
    # selecao (derrubaria a borda no montar_candidatos): vira None,
    # sem sombra lateral inventada e sem derrubar o ciclo.
    for invalido in ('lateral', 'normal', 'trend_up', 'calm'):
        assert runner._regime_para_selecao_3b(
            _pk3_vivo(invalido), 'frxEURUSD') is None
    assert runner._regime_para_selecao_3b(
        _pk3_vivo('unknown'), 'frxEURUSD') == 'unknown'


def test_shape_vivo_lateral_vira_sombra_com_regra20_ligada():
    # Regressao item 14: regime lido do shape vivo alimenta a
    # selecao e a sombra lateral dispara com a regra 20 ligada;
    # desligada (padrao), o mesmo sinal compra no tier metade.
    regime = runner._regime_para_selecao_3b(
        _pk3_vivo('sideways'), 'frxEURUSD')
    selecoes = [{'symbol': 'frxEURUSD', 'direction': 'CALL',
                 'confianca': 0.60, 'regime': regime}]
    r = montar_candidatos(selecoes, mapa=None)
    p = plano_borda(r['candidatos'], [], calibrada=True,
                    regra20_ativa=True)
    assert p['planos'][0]['sombra'] is True
    assert 'mercado_lateral_sombra' in p['planos'][0]['motivos']
    p = plano_borda(r['candidatos'], [], calibrada=True,
                    regra20_ativa=False)
    assert p['planos'][0]['sombra'] is False
    assert p['planos'][0]['stake'] == 0.5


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
