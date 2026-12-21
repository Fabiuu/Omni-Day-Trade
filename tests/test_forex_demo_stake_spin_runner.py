"""Testes TDD do item 1c para o spin de stake DEMO."""

import ast
import io
import json
import sqlite3
import sys
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner
import test_aceite1_fixes_driver as fx

from engine.application.forex_demo_stake_spin import MOTIVO_PARADA_STAKE


_SCRIPT = Path('scripts/aceite_1_live_demo.py')


def _arvore_runner():
    return ast.parse(_SCRIPT.read_text(encoding='utf-8'))


def _run_da_aceite():
    arvore = _arvore_runner()
    runs = [
        node for node in arvore.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == 'run'
    ]
    assert len(runs) == 1
    return arvore, runs[0]


def _tail_compra_borda_da_aceite():
    arvore, run = _run_da_aceite()
    tails = [
        node for node in ast.walk(run)
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == '_tail_compra_borda'
    ]
    assert len(tails) == 1
    return arvore, run, tails[0]


def _e_divergencia(node):
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == '_stake_igual_decisao'
        and len(node.args) == 2
        and all(isinstance(arg, ast.Name) for arg in node.args)
        and {arg.id for arg in node.args} == {'_stake_atual', 'stake_decisao'}
    )


def _if_divergencia(tail):
    achados = []
    for node in ast.walk(tail):
        if not isinstance(node, ast.If):
            continue
        teste = node.test
        if (
            isinstance(teste, ast.UnaryOp)
            and isinstance(teste.op, ast.Not)
            and isinstance(teste.operand, ast.Call)
            and _e_divergencia(teste.operand)
        ):
            achados.append(node)
    assert len(achados) == 1
    return achados[0]


def _chamadas(no, atributo):
    return [
        node for node in ast.walk(no)
        if isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Attribute) and node.func.attr == atributo)
            or (isinstance(node.func, ast.Name) and node.func.id == atributo)
        )
    ]


def _gate_reason_contem_motivo(node):
    for call in _chamadas(node, 'log_cycle'):
        for keyword in call.keywords:
            if keyword.arg != 'gate_reason':
                continue
            valor = keyword.value
            if (
                isinstance(valor, ast.Name)
                and valor.id == 'MOTIVO_PARADA_STAKE'
            ):
                return True
            if (
                isinstance(valor, ast.Constant)
                and valor.value == MOTIVO_PARADA_STAKE
            ):
                return True
    return False


def _para_o_spin(node):
    for alvo in ast.walk(node):
        if not isinstance(alvo, ast.Assign):
            continue
        if len(alvo.targets) != 1:
            continue
        target = alvo.targets[0]
        if (
            isinstance(target, ast.Subscript)
            and isinstance(target.value, ast.Name)
            and target.value.id == 'stop_flag'
            and isinstance(target.slice, ast.Constant)
            and target.slice.value == 'stop'
            and isinstance(alvo.value, ast.Constant)
            and alvo.value.value is True
        ):
            return True
    return False


def test_run_instancia_spin_stake_demo_uma_vez_por_sessao():
    """Item 1c: a sessao cria um unico SpinStakeDemo."""
    arvore, run = _run_da_aceite()

    imports = [
        node for node in arvore.body
        if isinstance(node, ast.ImportFrom)
        and any(alias.name == 'SpinStakeDemo' for alias in node.names)
    ]
    assert len(imports) == 1

    instanciacoes = [
        node for node in ast.walk(run)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'SpinStakeDemo'
    ]
    assert len(instanciacoes) == 1
    atribuicoes = [
        node for node in ast.walk(run)
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        and any(
            isinstance(target, ast.Name) and target.id == '_spin'
            for target in (
                node.targets if isinstance(node, ast.Assign) else [node.target]
            )
        )
        and (
            (
                isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name)
                and node.value.func.id == 'SpinStakeDemo'
            )
            or (
                isinstance(node.value, ast.IfExp)
                and isinstance(node.value.body, ast.Call)
                and isinstance(node.value.body.func, ast.Name)
                and node.value.body.func.id == 'SpinStakeDemo'
            )
        )
    ]
    assert len(atribuicoes) == 1


def test_spin_stake_demo_so_existe_em_run_e_nunca_em_feed_smoke():
    """Item 1c: o spin existe somente na sessao principal."""
    arvore, run = _run_da_aceite()
    chamadas = [
        node for node in ast.walk(arvore)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'SpinStakeDemo'
    ]
    assert len(chamadas) == 1
    assert any(call in ast.walk(run) for call in chamadas)

    smokes = [
        node for node in arvore.body
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == '_feed_smoke'
    ]
    assert len(smokes) == 1
    smoke = smokes[0]
    assert not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'SpinStakeDemo'
        for node in ast.walk(smoke)
    )
    assert not any(
        isinstance(node, ast.Name) and node.id == '_spin'
        for node in ast.walk(smoke)
    )


def test_halt_e_gravado_antes_do_stop_flag_no_ramo_do_terceiro_recusa():
    """Item 1c: o halt e gravado antes de parar a sessao."""
    _, _, tail = _tail_compra_borda_da_aceite()
    divergencia = _if_divergencia(tail)
    ramos = [
        node for node in ast.walk(divergencia)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.Call)
        and isinstance(node.test.func, ast.Attribute)
        and node.test.func.attr == 'recusa'
        and isinstance(node.test.func.value, ast.Name)
        and node.test.func.value.id == '_spin'
    ]
    assert len(ramos) == 1
    ramo = ramos[0]

    halts = [
        call for call in _chamadas(ramo, 'grava_halt_stake')
        if call.args
        and isinstance(call.args[0], ast.Name)
        and call.args[0].id == 'work_root'
    ]
    assert len(halts) == 1
    paradas = [
        node for node in ast.walk(ramo)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Subscript)
        and isinstance(node.targets[0].value, ast.Name)
        and node.targets[0].value.id == 'stop_flag'
        and isinstance(node.targets[0].slice, ast.Constant)
        and node.targets[0].slice.value == 'stop'
        and isinstance(node.value, ast.Constant)
        and node.value.value is True
    ]
    assert len(paradas) == 1
    assert halts[0].lineno < paradas[0].lineno


def test_spin_so_e_criado_fora_do_real():
    """Item 1c: o spin nao e criado no modo REAL."""
    _, run = _run_da_aceite()
    atribuicoes = [
        node for node in ast.walk(run)
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        and any(
            isinstance(target, ast.Name) and target.id == '_spin'
            for target in (
                node.targets if isinstance(node, ast.Assign) else [node.target]
            )
        )
    ]
    assert len(atribuicoes) == 1
    valor = atribuicoes[0].value
    assert isinstance(valor, ast.IfExp)
    assert any(
        isinstance(node, ast.Compare)
        and len(node.ops) == 1
        and isinstance(node.ops[0], ast.NotEq)
        and len(node.comparators) == 1
        and isinstance(node.comparators[0], ast.Constant)
        and node.comparators[0].value == 'real'
        for node in ast.walk(valor.test)
    )
    assert isinstance(valor.orelse, ast.Constant)
    assert valor.orelse.value is None


def test_divergencia_de_stake_para_no_terceiro_recusa():
    """Item 1c: divergencia recusa, registra o motivo e para o DEMO."""
    _, _, tail = _tail_compra_borda_da_aceite()
    divergencia = _if_divergencia(tail)

    recusas = _chamadas(divergencia, 'recusa')
    assert len(recusas) == 1
    recusa = recusas[0]

    ramos_true = []
    for node in ast.walk(divergencia):
        if not isinstance(node, ast.If):
            continue
        teste = node.test
        if (
            isinstance(teste, ast.Call)
            and teste is recusa
        ) or (
            isinstance(teste, ast.Name)
            and any(
                isinstance(stmt, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == teste.id
                        for target in stmt.targets)
                and stmt.value is recusa
                for stmt in ast.walk(divergencia)
            )
        ):
            ramos_true.append(node)
    assert ramos_true
    assert any(
        _gate_reason_contem_motivo(ramo) and _para_o_spin(ramo)
        for ramo in ramos_true
    )


def test_stake_aceito_registra_ciclo_bom():
    """Item 1c: stake igual alimenta o contador positivo do spin."""
    _, _, tail = _tail_compra_borda_da_aceite()
    divergencia = _if_divergencia(tail)

    blocos_lig = [
        node for node in ast.walk(tail)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.Name)
        and node.test.id == '_lig15'
    ]
    assert len(blocos_lig) == 1
    corpo = blocos_lig[0].body
    posicao_divergencia = next(
        indice for indice, stmt in enumerate(corpo) if stmt is divergencia
    )
    posteriores = corpo[posicao_divergencia + 1:]
    assert posteriores
    assert any(_chamadas(stmt, 'ciclo_bom') for stmt in posteriores)


def test_outros_retries_de_borda_sao_neutros_para_o_spin():
    """Item 1c: retries anteriores ao stake nao alteram o spin."""
    _, _, tail = _tail_compra_borda_da_aceite()
    divergencia = _if_divergencia(tail)

    def descendentes(raiz, alvo):
        return any(alvo is node for node in ast.walk(raiz))

    retries = [
        node for node in ast.walk(tail)
        if isinstance(node, ast.Return)
        and isinstance(node.value, ast.Constant)
        and node.value.value == 'retry_borda'
    ]
    retries = [retorno for retorno in retries
               if not descendentes(divergencia, retorno)]

    blocos_lig = [
        node for node in ast.walk(tail)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.Name)
        and node.test.id == '_lig15'
    ]
    assert len(blocos_lig) == 1
    lig = blocos_lig[0]
    posicao_divergencia = next(
        indice for indice, stmt in enumerate(lig.body) if stmt is divergencia
    )
    permitido_ciclo_bom = [
        call
        for stmt in lig.body[posicao_divergencia + 1:]
        for call in _chamadas(stmt, 'ciclo_bom')
    ]

    recusas = [
        call for call in _chamadas(tail, 'recusa')
        if not descendentes(divergencia, call)
    ]
    ciclos_bom = [
        call for call in _chamadas(tail, 'ciclo_bom')
        if not descendentes(divergencia, call)
        and not any(call is permitido for permitido in permitido_ciclo_bom)
    ]

    assert recusas == []
    assert ciclos_bom == []


def _ciclo_log(work_root):
    caminho = work_root / 'cycle-log.jsonl'
    if not caminho.exists():
        return []
    linhas = []
    for texto in caminho.read_text(encoding='utf-8').splitlines():
        try:
            linhas.append(json.loads(texto))
        except json.JSONDecodeError:
            continue
    return linhas


def _decisoes_abortadas(db_path):
    conexao = sqlite3.connect(db_path)
    try:
        return conexao.execute(
            "SELECT reasons FROM decisions "
            "WHERE reasons LIKE '%abortada=streak_stake_diverge%'"
        ).fetchall()
    finally:
        conexao.close()


def _prepara_streak_para_divergir(monkeypatch, ao_aplicar=None):
    monkeypatch.setattr(runner.streak_stake, 'le_flag_streak_stake', lambda: True)

    def aplica(conn, stake_base, *, agora, log=None, symbol=None):
        if ao_aplicar is not None:
            ao_aplicar()
        return '999.00'

    monkeypatch.setattr(runner.streak_stake, 'aplica', aplica)


@pytest.mark.asyncio
async def test_tres_recusas_em_dois_boots_param_com_halt_sistema(
    tmp_path, monkeypatch, capsys
):
    """Item 1c: a terceira divergencia persistida encerra o DEMO.
    Sem trava de perna/teto, os 3 candidatos da mesma borda chegam ao
    gate: as 3 recusas caem no 1o boot e o HALT dispara nele; o 2o
    boot prova que o HALT persistido mantem o DEMO parado."""
    _prepara_streak_para_divergir(monkeypatch)
    borda = 1000800
    feeds = {
        simbolo: fx._BatchFeed(
            [borda - 120],
            last_rx=borda - 33,
        )
        for simbolo in runner.PAIRS
    }

    code, buy_at, out = await fx._run_opcao_b(
        tmp_path,
        monkeypatch,
        capsys,
        feeds=feeds,
        rx_schedule=(borda - 33, borda - 3, borda + 2, borda + 32),
        clock_start=borda - 30,
    )

    assert code == 4
    assert out is not None and out['status'] == 'halt_sistema'
    assert buy_at == []
    contador = tmp_path / 'work' / 'stake_diverge_consecutivas.json'
    assert json.loads(contador.read_text(encoding='utf-8')) == {
        'consecutivas': 3,
    }
    assert (tmp_path / 'work' / 'HALT_SISTEMA').exists()
    linhas = _ciclo_log(tmp_path / 'work')
    assert any(
        linha.get('gate_reason') == MOTIVO_PARADA_STAKE
        for linha in linhas
    )

    borda2 = borda + runner.DURATION_S
    feeds2 = {
        simbolo: fx._BatchFeed(
            [borda2 - 120],
            last_rx=borda2 - 33,
        )
        for simbolo in runner.PAIRS
    }
    code2, buy_at2, out2 = await fx._run_opcao_b(
        tmp_path,
        monkeypatch,
        capsys,
        feeds=feeds2,
        rx_schedule=(borda2 - 33, borda2 - 3, borda2 + 2, borda2 + 32),
        clock_start=borda2 - 30,
    )

    assert code2 is not None
    assert code2 == 4
    assert buy_at2 == []
    halt = tmp_path / 'work' / 'HALT_SISTEMA'
    assert halt.exists()
    dados_halt = json.loads(halt.read_text(encoding='utf-8'))
    assert set(dados_halt) == {'motivo', 'ts'}
    assert dados_halt['motivo'] == MOTIVO_PARADA_STAKE
    assert type(dados_halt['ts']) is float and dados_halt['ts'] > 0
    from engine.storage.halt_status import halt_diagnostics
    assert halt_diagnostics(halt.parent) == ('stake_divergente', {
        'valor': 3, 'limite': 3, 'unidade': 'recusas_consecutivas',
    })
    assert out2['status'] == 'halt_sistema'
    assert out2['status'] != 'stopped_by_owner'
    linhas = _ciclo_log(tmp_path / 'work')
    assert any(
        linha.get('gate_reason') == MOTIVO_PARADA_STAKE
        for linha in linhas
    )
    assert json.loads(contador.read_text(encoding='utf-8')) == {
        'consecutivas': 3,
    }


@pytest.mark.asyncio
async def test_duas_recusas_bom_duas_recusas_nao_para(tmp_path, monkeypatch, capsys):
    """Item 1c: um ciclo bom zera o contador persistido e nao para."""
    borda = 1000800

    def aplica(conn, stake_base, *, agora, log=None, symbol=None):
        return stake_base

    monkeypatch.setattr(runner.streak_stake, 'le_flag_streak_stake', lambda: True)
    monkeypatch.setattr(runner.streak_stake, 'aplica', aplica)
    feeds = {
        simbolo: fx._BatchFeed(
            [borda - 120],
            last_rx=borda - 33,
        )
        for simbolo in runner.PAIRS
    }

    work = tmp_path / 'work'
    work.mkdir(parents=True, exist_ok=True)
    arquivo = work / 'stake_diverge_consecutivas.json'
    arquivo.write_text(json.dumps({'consecutivas': 2}), encoding='utf-8')

    code, _, out = await fx._run_opcao_b(
        tmp_path,
        monkeypatch,
        capsys,
        feeds=feeds,
        rx_schedule=(borda - 33, borda - 3, borda + 2, borda + 32),
        clock_start=borda - 30,
    )

    assert code is not None
    assert out is not None
    assert json.loads(arquivo.read_text(encoding='utf-8')) == {'consecutivas': 0}
    assert not (work / 'HALT_SISTEMA').exists()
    assert out['status'] != 'halt_sistema'
    assert not any(
        linha.get('gate_reason') == MOTIVO_PARADA_STAKE
        for linha in _ciclo_log(work)
    )
    assert not any(
        linha.get('gate_reason') == 'streak_stake_diverge'
        for linha in _ciclo_log(work)
    )


@pytest.mark.asyncio
async def test_recusa_de_stake_fecha_intents_sem_contrato_e_sem_compra(
    tmp_path, monkeypatch, capsys
):
    _prepara_streak_para_divergir(monkeypatch)
    borda = 1000800
    feeds = {
        simbolo: fx._BatchFeed([borda - 120], last_rx=borda - 33)
        for simbolo in runner.PAIRS
    }

    code, buy_at, out = await fx._run_opcao_b(
        tmp_path,
        monkeypatch,
        capsys,
        feeds=feeds,
        rx_schedule=(borda - 33, borda - 3, borda + 2, borda + 32),
        clock_start=borda - 30,
    )

    assert code is not None
    assert buy_at == []

    conexao = sqlite3.connect(tmp_path / 'a.sqlite')
    try:
        linhas = conexao.execute(
            "SELECT state, contract_id FROM order_intents ORDER BY rowid"
        ).fetchall()
    finally:
        conexao.close()

    assert linhas
    assert {state for state, _ in linhas} == {'resolved_no_buy'}
    assert all(contract_id is None for _, contract_id in linhas)
    assert len(_decisoes_abortadas(tmp_path / 'a.sqlite')) >= 1


@pytest.mark.asyncio
async def test_intent_e_fechada_antes_de_marcar_a_decisao_abortada(
    tmp_path, monkeypatch, capsys
):
    _prepara_streak_para_divergir(monkeypatch)
    estados_na_chamada = []
    original = runner._marca_decisao_abortada

    def espia(conn, decision_id, motivo):
        if motivo == 'streak_stake_diverge':
            estados_na_chamada.append(
                sorted(
                    row[0]
                    for row in conn.execute('SELECT state FROM order_intents')
                )
            )
        return original(conn, decision_id, motivo)

    monkeypatch.setattr(runner, '_marca_decisao_abortada', espia)
    borda = 1000800
    feeds = {
        simbolo: fx._BatchFeed([borda - 120], last_rx=borda - 33)
        for simbolo in runner.PAIRS
    }

    code, buy_at, out = await fx._run_opcao_b(
        tmp_path,
        monkeypatch,
        capsys,
        feeds=feeds,
        rx_schedule=(borda - 33, borda - 3, borda + 2, borda + 32),
        clock_start=borda - 30,
    )

    assert code is not None
    assert buy_at == []
    assert estados_na_chamada
    for estados in estados_na_chamada:
        assert estados
        assert set(estados) == {'resolved_no_buy'}


@pytest.mark.asyncio
async def test_persist_com_erro_inesperado_nao_crasha_e_segue_recusando(
    tmp_path, monkeypatch, capsys
):
    _prepara_streak_para_divergir(monkeypatch)

    def persist_quebrado(*args, **kwargs):
        raise RuntimeError('falha inesperada')

    monkeypatch.setattr(runner, 'persist_demo_corte_no_buy', persist_quebrado)
    erro = io.StringIO()
    monkeypatch.setattr(sys, 'stderr', erro)
    borda = 1000800
    feeds = {
        simbolo: fx._BatchFeed([borda - 120], last_rx=borda - 33)
        for simbolo in runner.PAIRS
    }

    code, buy_at, out = await fx._run_opcao_b(
        tmp_path,
        monkeypatch,
        capsys,
        feeds=feeds,
        rx_schedule=(borda - 33, borda - 3, borda + 2, borda + 32),
        clock_start=borda - 30,
    )

    assert code is not None
    assert buy_at == []
    assert 'RuntimeError' in erro.getvalue()
    contador = tmp_path / 'work' / 'stake_diverge_consecutivas.json'
    assert json.loads(contador.read_text(encoding='utf-8')) == {
        'consecutivas': 3,
    }
    linhas = _ciclo_log(tmp_path / 'work')
    assert any(
        linha.get('gate_reason') == 'streak_stake_diverge'
        for linha in linhas
    )


@pytest.mark.asyncio
async def test_halt_nao_gravado_avisa_no_stderr(tmp_path, monkeypatch, capsys):
    _prepara_streak_para_divergir(monkeypatch)
    tentativas = []

    def falha_gravacao(work_root, *, contagem):
        tentativas.append((work_root, contagem))
        return False

    monkeypatch.setattr(runner, 'grava_halt_stake', falha_gravacao)
    erro = io.StringIO()
    monkeypatch.setattr(sys, 'stderr', erro)
    work = tmp_path / 'work'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'stake_diverge_consecutivas.json').write_text(
        json.dumps({'consecutivas': 2}), encoding='utf-8'
    )
    borda = 1000800
    feeds = {
        simbolo: fx._BatchFeed([borda - 120], last_rx=borda - 33)
        for simbolo in runner.PAIRS
    }

    code, buy_at, out = await fx._run_opcao_b(
        tmp_path,
        monkeypatch,
        capsys,
        feeds=feeds,
        rx_schedule=(borda - 33, borda - 3, borda + 2, borda + 32),
        clock_start=borda - 30,
    )

    assert code is not None
    assert buy_at == []
    assert tentativas and tentativas[0] == (work, 3)
    assert all(pasta == work and count >= 3 for pasta, count in tentativas)
    assert not (work / 'HALT_SISTEMA').exists()
    assert 'stake_spin: HALT_SISTEMA nao gravado' in erro.getvalue()


@pytest.mark.asyncio
async def test_halt_ja_existente_nao_gera_aviso_e_fica_intacto(
    tmp_path, monkeypatch, capsys
):
    _prepara_streak_para_divergir(monkeypatch)
    erro = io.StringIO()
    monkeypatch.setattr(sys, 'stderr', erro)
    work = tmp_path / 'work'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'stake_diverge_consecutivas.json').write_text(
        json.dumps({'consecutivas': 2}), encoding='utf-8'
    )
    halt = work / 'HALT_SISTEMA'
    original = json.dumps({'motivo': 'anterior', 'ts': 1.0})

    gravador = runner.grava_halt_stake
    tentativas = []

    def grava_ja_existente(work_root, *, contagem):
        tentativas.append((work_root, contagem))
        (work_root / 'HALT_SISTEMA').write_text(original, encoding='utf-8')
        return gravador(work_root, contagem=contagem)

    monkeypatch.setattr(runner, 'grava_halt_stake', grava_ja_existente)
    borda = 1000800
    feeds = {
        simbolo: fx._BatchFeed([borda - 120], last_rx=borda - 33)
        for simbolo in runner.PAIRS
    }

    code, buy_at, out = await fx._run_opcao_b(
        tmp_path,
        monkeypatch,
        capsys,
        feeds=feeds,
        rx_schedule=(borda - 33, borda - 3, borda + 2, borda + 32),
        clock_start=borda - 30,
    )

    assert code is not None
    assert buy_at == []
    assert tentativas == [(work, 3)]
    assert halt.read_text(encoding='utf-8') == original
    assert 'stake_spin: HALT_SISTEMA nao gravado' not in erro.getvalue()
    assert json.loads(
        (work / 'stake_diverge_consecutivas.json').read_text(encoding='utf-8')
    ) == {'consecutivas': 3}
    assert any(
        linha.get('gate_reason') == MOTIVO_PARADA_STAKE
        for linha in _ciclo_log(work)
    )
