"""v22x37zo (item 3, registro): anti-martingale travado por
teste em DEMO e REAL. O stake de uma compra NUNCA cresce por causa de
perda: so o valor ativo do odt-config (mudado so pelo comando assinado
do painel e validado pela Deriv) chega ao buy."""
import ast
import re
from pathlib import Path

import pytest

import test_v22x37zf_real_run_completo as zf
from engine.ops.real_executor import RealExecutor

SRC = Path(zf.ac.__file__).read_text(encoding='utf-8')
TREE = ast.parse(SRC)


def _funcs(nome):
    return [n for n in ast.walk(TREE)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == nome]


@pytest.mark.parametrize('perda', [0.0, 0.5, 3.0, 19.0])
def test_real_guard_so_aceita_o_stake_digitado_mesmo_apos_perdas(
        tmp_path, perda):
    work = tmp_path / 'work'
    zf._prepara(work, 'pc', '3.5', '3.50', '3.5', limite='50')
    ex = RealExecutor(root=work)
    ok = ex.guard_compra(perda_hoje=perda, stake_operacao=3.5,
                         conta_real_existe=True)
    assert ok['stake'] == 3.5
    for maior in (3.51, 7.0, 3.5 * 2 + 1):  # dobrar apos perda = martingale
        with pytest.raises(Exception):
            ex.guard_compra(perda_hoje=perda, stake_operacao=maior,
                            conta_real_existe=True)


def test_so_o_stake_watch_grava_o_stake_e_sem_ler_resultado():
    gravadores = [n for n in ast.walk(TREE) if isinstance(n, ast.Call)
                  and getattr(n.func, 'id', None) == '_stake_config_gravar']
    assert gravadores
    (watch,) = _funcs('stake_watch')
    dentro = {id(c) for c in ast.walk(watch)}
    assert all(id(c) in dentro for c in gravadores)
    nomes = {n.id for n in ast.walk(watch) if isinstance(n, ast.Name)}
    nomes |= {n.attr for n in ast.walk(watch) if isinstance(n, ast.Attribute)}
    proibidos = {n for n in nomes if re.search(
        r'loss|perd|profit|settle|result|win|pnl', n, re.I)}
    assert not proibidos, proibidos


def test_price_do_buy_vem_so_do_config_ou_do_guard_real():
    kernels = [n for n in ast.walk(TREE) if isinstance(n, ast.Call)
               and getattr(n.func, 'id', None) == 'create_demo_dispatch_kernel']
    assert kernels
    for k in kernels:
        price = [kw.value for kw in k.keywords if kw.arg == 'price']
        assert len(price) == 1
        nomes = {n.id for n in ast.walk(price[0]) if isinstance(n, ast.Name)}
        assert nomes <= {'float', '_real_params', 'stake_decisao'}, nomes
    atrib = [n for n in ast.walk(TREE) if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Tuple) and any(
                 getattr(e, 'id', None) == '_stake_atual' for e in t.elts)
                 for t in n.targets)]
    assert atrib
    for a in atrib:
        assert getattr(a.value.func, 'id', None) == '_stake_config_ler'
