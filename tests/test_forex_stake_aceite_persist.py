import ast
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.aceite_1_live_demo import _stake_igual_decisao, _persist_decision
from engine.storage.streak_stake import aplica
from test_update1_item15_streak_stake import AGORA, _conn as _conn_streak
from test_v22x37b_escopo_reserva import _conn
from engine.application.forex_demo_dispatch_ledger import stake_gravado


def test_persist_decision_grava_stake_do_cfg():
    conn = _conn()
    _, did = _persist_decision(
        conn, symbol='frxEURUSD', direction='CALL', payout=1.9,
        epoch=1795613340, now_ms=1795613340000,
        stake_usd=Decimal('2.35'))
    row = conn.execute(
        'SELECT stake FROM decisions WHERE id=?', (did,)).fetchone()
    assert row[0] == 2.35
    row9 = conn.execute(
        'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
        'd.duration_s,d.approved,d.stake FROM decisions d '
        'JOIN signals s ON s.id=d.signal_id WHERE d.id=?', (did,)).fetchone()
    assert stake_gravado(row9) == Decimal('2.35')


@pytest.mark.parametrize('stake', [
    Decimal('2.351'),
    Decimal('0'),
    Decimal('NaN'),
    1.0,
    '1',
])
def test_persist_decision_stake_invalido(stake):
    conn = _conn()
    with pytest.raises(ValueError, match='invalid_stake'):
        _persist_decision(
            conn, symbol='frxEURUSD', direction='CALL', payout=1.9,
            epoch=1795613340, now_ms=1795613340000,
            stake_usd=stake)
    assert conn.execute('SELECT count(*) FROM decisions').fetchone()[0] == 0


def test_persist_decision_stake_omitido_typeerror():
    with pytest.raises(TypeError):
        _persist_decision(
            _conn(), symbol='frxEURUSD', direction='CALL', payout=1.9,
            epoch=1795613340, now_ms=1795613340000)


def test_stake_igual_decisao():
    assert _stake_igual_decisao('2.35', Decimal('2.35')) is True
    assert _stake_igual_decisao('2.350', Decimal('2.35')) is True
    assert _stake_igual_decisao('1.18', Decimal('2.35')) is False
    assert _stake_igual_decisao('x', Decimal('2.35')) is False
    assert _stake_igual_decisao(None, Decimal('2.35')) is False


def test_streak_reduz_235_para_118_diverge():
    conn = _conn_streak([
        ('lost', AGORA - 300), ('lost', AGORA - 200), ('lost', AGORA - 100)])
    assert aplica(conn, '2.35', agora=AGORA) == '1.18'
    assert _stake_igual_decisao('1.18', Decimal('2.35')) is False

    conn_sem_perdas = _conn_streak([])
    assert aplica(conn_sem_perdas, '2.35', agora=AGORA) == '2.35'
    assert _stake_igual_decisao('2.35', Decimal('2.35')) is True


def _run_da_aceite():
    arvore = ast.parse(
        Path('scripts/aceite_1_live_demo.py').read_text(encoding='utf-8'))
    runs = [node for node in arvore.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == 'run']
    assert len(runs) == 1, 'funcao async run nao encontrada'
    return runs[0]


def _calls_no_run(run, nome):
    return [node for node in ast.walk(run)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name) and node.func.id == nome]


def test_run_persist_decision_usa_stake_decisao():
    run = _run_da_aceite()
    calls = _calls_no_run(run, '_persist_decision')
    assert len(calls) >= 1, 'chamada a _persist_decision nao encontrada'
    for call in calls:
        keywords = {kw.arg: kw.value for kw in call.keywords}
        assert 'stake_usd' in keywords, 'stake_usd ausente'
        assert isinstance(keywords['stake_usd'], ast.Name)
        assert keywords['stake_usd'].id == 'stake_decisao'


def test_run_snapshot_usa_stake_decisao():
    run = _run_da_aceite()
    calls = _calls_no_run(run, 'snapshot_reserved_demo_intent')
    assert len(calls) >= 1, 'chamada a snapshot_reserved_demo_intent nao encontrada'
    for call in calls:
        keywords = {kw.arg: kw.value for kw in call.keywords}
        assert 'stake_usd' in keywords, 'stake_usd ausente'
        assert isinstance(keywords['stake_usd'], ast.Name)
        assert keywords['stake_usd'].id == 'stake_decisao'


def test_run_kernel_price_stake_decisao():
    run = _run_da_aceite()
    calls = _calls_no_run(run, 'create_demo_dispatch_kernel')
    assert len(calls) >= 1, 'chamada a create_demo_dispatch_kernel nao encontrada'
    keywords = {kw.arg: kw.value for kw in calls[0].keywords}
    price = keywords['price']
    assert isinstance(price, ast.IfExp), 'price nao e IfExp'
    orelse = price.orelse
    assert isinstance(orelse, ast.Call), 'orelse nao e Call'
    assert isinstance(orelse.func, ast.Name), 'orelse nao chama float'
    assert orelse.func.id == 'float', 'orelse nao chama float'
    assert len(orelse.args) == 1 and isinstance(orelse.args[0], ast.Name)
    assert orelse.args[0].id == 'stake_decisao'


def test_run_stake_decisao_assign_antes_do_persist():
    run = _run_da_aceite()
    assigns = [
        node for node in ast.walk(run)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == 'stake_decisao'
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == 'stake_usd'
        and isinstance(node.value.value, ast.Attribute)
        and node.value.value.attr == 'forex_cfg'
        and isinstance(node.value.value.value, ast.Name)
        and node.value.value.value.id == 'risk'
    ]
    assert len(assigns) >= 1, 'assign de stake_decisao nao encontrado'
    persists = _calls_no_run(run, '_persist_decision')
    assert len(persists) >= 1, 'chamada a _persist_decision nao encontrada'
    assert assigns[0].lineno < persists[0].lineno, 'assign deve vir antes do persist'


def test_run_if_lig15_streak_diverge():
    run = _run_da_aceite()
    ifs_lig15 = [
        node for node in ast.walk(run)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.Name) and node.test.id == '_lig15'
    ]
    assert len(ifs_lig15) >= 1, 'if _lig15 nao encontrado'
    diverge = [
        node for node in ast.walk(ifs_lig15[0])
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.UnaryOp)
        and isinstance(node.test.op, ast.Not)
        and isinstance(node.test.operand, ast.Call)
        and isinstance(node.test.operand.func, ast.Name)
        and node.test.operand.func.id == '_stake_igual_decisao'
        and len(node.test.operand.args) == 2
        and all(isinstance(arg, ast.Name) for arg in node.test.operand.args)
        and [arg.id for arg in node.test.operand.args]
        == ['_stake_atual', 'stake_decisao']
    ]
    assert len(diverge) >= 1, 'if de divergencia do streak nao encontrado'
    corpo = diverge[0].body
    assert any(
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and any(
            isinstance(kw.value, ast.Constant)
            and 'streak_stake_diverge' in str(kw.value.value)
            for kw in node.value.keywords
        )
        for node in corpo
    ), "string 'streak_stake_diverge' ausente no corpo"
    assert any(
        isinstance(node, ast.Return)
        and isinstance(node.value, ast.Constant)
        and node.value.value == 'retry_borda'
        for node in corpo
    ), "Return 'retry_borda' ausente no corpo"


def _tail_compra_borda_da_aceite():
    arvore = ast.parse(
        Path('scripts/aceite_1_live_demo.py').read_text(encoding='utf-8'))
    funcoes = [
        node for node in ast.walk(arvore)
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == '_tail_compra_borda'
    ]
    assert len(funcoes) == 1, 'funcao _tail_compra_borda nao unica'
    return arvore, funcoes[0]


def _ancestrais(arvore, node):
    return _ancestrais_de_no(arvore, node)


def _ancestrais_de_no(arvore, node):
    pais = {}
    for pai in ast.walk(arvore):
        for filho in ast.iter_child_nodes(pai):
            pais[filho] = pai
    atual = node
    ancestrais = []
    while atual in pais:
        atual = pais[atual]
        ancestrais.append(atual)
    return ancestrais


def _e_getattr_expected_env(node, default):
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'getattr'
        and len(node.args) == 3
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == 'expected_env'
        and isinstance(node.args[2], ast.Constant)
        and node.args[2].value == default
    )


def test_stake_decisao_escopo_dominante():
    arvore, f = _tail_compra_borda_da_aceite()
    assigns = [
        node for node in f.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == 'stake_decisao'
    ]
    assert len(assigns) == 1, 'deve haver exatamente 1 assign direto'
    assign = assigns[0]
    persist = [
        node for node in f.body
        if isinstance(node, (ast.Assign, ast.Expr))
        and any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == '_persist_decision'
            for call in ast.walk(node)
        )
    ]
    assert len(persist) >= 1, 'persist top-level nao encontrado'
    assert f.body.index(assign) < f.body.index(persist[0])
    loads = [
        node for node in ast.walk(f)
        if isinstance(node, ast.Name)
        and node.id == 'stake_decisao'
        and isinstance(node.ctx, ast.Load)
    ]
    assert loads, 'nenhum load de stake_decisao'
    assert all(node.lineno > assign.lineno for node in loads)
    filhos = {}
    for pai in ast.walk(arvore):
        for filho in ast.iter_child_nodes(pai):
            filhos[filho] = pai
    for load in loads:
        atual = load
        while atual in filhos:
            atual = filhos[atual]
            if atual is f:
                break
            if isinstance(atual, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                assert False, 'load de stake_decisao em funcao aninhada'
    funcoes_com_nome = set()
    for node in ast.walk(arvore):
        if isinstance(node, ast.Name) and node.id == 'stake_decisao':
            atual = node
            while atual in filhos:
                atual = filhos[atual]
                if isinstance(atual, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    funcoes_com_nome.add(atual.name)
                    break
    assert funcoes_com_nome == {'_tail_compra_borda'}


def test_real_params_none_so_fora_do_real():
    arvore, f = _tail_compra_borda_da_aceite()
    assigns = [
        node for node in ast.walk(f)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == '_real_params'
    ]
    assert len(assigns) == 2, 'deve haver exatamente 2 assigns de _real_params'
    none_assign = [
        node for node in assigns
        if isinstance(node.value, ast.Constant) and node.value.value is None
    ]
    assert len(none_assign) == 1, 'assign None ausente'
    guard_assign = [
        node for node in assigns
        if isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == 'guard_compra'
    ]
    assert len(guard_assign) == 1, 'assign guard_compra ausente'
    ancestrais = _ancestrais(arvore, guard_assign[0])
    reais = [
        node for node in ancestrais
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and len(node.test.ops) == 1
        and isinstance(node.test.ops[0], ast.Eq)
        and len(node.test.comparators) == 1
        and isinstance(node.test.comparators[0], ast.Constant)
        and node.test.comparators[0].value == 'real'
        and _e_getattr_expected_env(node.test.left, 'demo')
    ]
    assert len(reais) >= 1, 'assign guard nao esta em bloco real'
    kernel = [
        node for node in ast.walk(f)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'create_demo_dispatch_kernel'
    ]
    assert len(kernel) >= 1, 'kernel nao encontrado'
    keywords = {kw.arg: kw.value for kw in kernel[0].keywords}
    price = keywords['price']
    assert isinstance(price, ast.IfExp), 'price nao e IfExp'
    assert isinstance(price.test, ast.Compare)
    assert len(price.test.ops) == 1
    assert isinstance(price.test.ops[0], ast.IsNot)
    assert isinstance(price.test.left, ast.Name)
    assert price.test.left.id == '_real_params'
    assert len(price.test.comparators) == 1
    assert isinstance(price.test.comparators[0], ast.Constant)
    assert price.test.comparators[0].value is None


def test_streak_check_so_demo():
    arvore, f = _tail_compra_borda_da_aceite()
    checks = [
        node for node in ast.walk(f)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.UnaryOp)
        and isinstance(node.test.op, ast.Not)
        and isinstance(node.test.operand, ast.Call)
        and isinstance(node.test.operand.func, ast.Name)
        and node.test.operand.func.id == '_stake_igual_decisao'
    ]
    assert len(checks) >= 1, 'check de streak nao encontrado'
    ancestrais = _ancestrais(arvore, checks[0])
    demos = [
        node for node in ancestrais
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and len(node.test.ops) == 1
        and isinstance(node.test.ops[0], ast.NotEq)
        and len(node.test.comparators) == 1
        and isinstance(node.test.comparators[0], ast.Constant)
        and node.test.comparators[0].value == 'real'
        and _e_getattr_expected_env(node.test.left, 'demo')
    ]
    assert len(demos) >= 1, 'check de streak nao esta em bloco demo'
