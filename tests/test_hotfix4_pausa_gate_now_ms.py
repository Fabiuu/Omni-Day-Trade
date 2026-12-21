"""Pause after spawn resolves cleanly; resume can reach the next boundary."""
import ast
import inspect
import logging
from types import SimpleNamespace

import pytest
from scripts import aceite_1_live_demo as R
from test_forex_demo_dispatch_ledger import reserved
from test_forex_decision_evidence import NOW


def test_all_resolution_call_sites_evaluate_clock():
    tree = ast.parse(inspect.getsource(R))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name)
             and n.func.id == '_resolve_corte_sem_compra']
    # v22x38 hotfix 5: o 4o call site e o ramo buy_recusado_api
    # (resolve=persist_demo_recusa_api_no_buy) - MESMO contrato: o
    # relogio e avaliado NA CHAMADA (now_ms()), nunca capturado.
    # opcao A (ordem 09/12, corrida terminal_sem_prova): o 5o call site
    # e o helper _descarta_sem_margem_envio (re-check pre-buy sem
    # margem de envio resolve a intent SEM ordem pelo caminho do
    # corte). Um site fora desta lista some sem nenhum teste antigo
    # quebrar — por isso a contagem e snapshot.
    # issue 200: +3 call sites (recusas pos-binding do REAL:
    # sem clique, confianca, guard) = 8, mesmo contrato now_ms().
    assert len(calls) == 8
    for call in calls:
        value = next(k.value for k in call.keywords if k.arg == 'now_ms')
        assert isinstance(value, ast.Call)
        assert isinstance(value.func, ast.Name) and value.func.id == 'now_ms'


def test_resolution_failure_logs_class_without_secret(caplog):
    def fail(*args, **kwargs):
        raise ValueError('SECRET_MUST_NOT_BE_LOGGED')
    with caplog.at_level(logging.ERROR):
        assert R._resolve_corte_sem_compra(
            None, binding=None, ctx=None, now_ms=NOW,
            extra_syms=None, forex_syms=None, resolve=fail) is False
    assert 'ValueError' in caplog.text
    assert 'SECRET_MUST_NOT_BE_LOGGED' not in caplog.text


@pytest.mark.asyncio
async def test_pause_after_spawn_then_resume_next_boundary(tmp_path):
    con, ctx, binding, ref = await reserved(tmp_path)
    con.execute('ALTER TABLE decisions ADD COLUMN reasons TEXT')
    con.execute('UPDATE decisions SET reasons=?', ('["approved"]',))
    did = con.execute('SELECT decision_id FROM order_intents').fetchone()[0]
    # Execute the actual production gate, not a duplicate implementation.
    # 3B: o gate do episodio e o par (assign do helper unico + If); o
    # predicado PAUSA_NORMAL/_parada_solicitada roda de verdade via
    # R._motivo_pausa_gate (fonte unica do hotfix 4).
    tree = ast.parse(inspect.getsource(R))
    assign_gate = next(
        n for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == '_motivo'
                for t in n.targets)
        and isinstance(n.value, ast.Call)
        and getattr(n.value.func, 'id', None) == '_motivo_pausa_gate')
    body = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)
                and n.name == '_tail_compra_borda').body
    _ig = body.index(assign_gate)
    gate_stmts = [assign_gate, body[_ig + 1]]
    assert isinstance(gate_stmts[1], ast.If)
    # 3B etapa 2: o tail de compra virou a closure _tail_compra_borda e o
    # gate agora sai da borda por return ('retry_borda'/'stop_borda'). Ao
    # emendar o gate de PRODUCAO no laco sintetico, o protocolo da closure
    # volta a ser continue/break (mesma semantica: pula/para a borda).
    class _ClosureProto(ast.NodeTransformer):
        def visit_Return(self, node):
            if (isinstance(node.value, ast.Constant)
                    and node.value.value in ('retry_borda', 'stop_borda')):
                return (ast.Continue() if node.value.value == 'retry_borda'
                        else ast.Break())
            return node
    gate_stmts = [_ClosureProto().visit(g) for g in gate_stmts]
    clocks, logs, dispatched = [], [], []
    def clock():
        clocks.append(NOW)
        return NOW
    def log_cycle(**row):
        logs.append(row)
        # Owner resumes after the paused cycle; next iteration is next boundary.
        (tmp_path / 'PAUSA_NORMAL').unlink()
    # _sent NAO entra no ns de proposito: a linha de PRODUCAO
    # `_sent = _parada_solicitada(work_root)` dentro do gate tem que
    # defini-lo (NameError latente ate o fix do gate de pausa); sem o
    # assign este teste falha com NameError, como o runner falhava.
    ns = dict(work_root=tmp_path, _motivo=None,
              _motivo_pausa_gate=R._motivo_pausa_gate,
              _parada_solicitada=R._parada_solicitada,
              refusals=SimpleNamespace(record=lambda **k: None),
              _resolve_corte_sem_compra=R._resolve_corte_sem_compra,
              conn=con, binding=binding, ctx=ctx, now_ms=clock,
              extra_syms=None, _forex_reserva=None, log_cycle=log_cycle,
              symbol='frxEURUSD', direction='PUT', cycle_id='test:1',
              _broker_stamps=lambda view: {}, view=None,
              _marca_decisao_abortada=R._marca_decisao_abortada,
              did=did, _entries_puladas=(_puladas_ns := set()),
              _puladas=_puladas_ns, outcome='running',
              dispatched=dispatched)
    # Episode has already started when the owner creates the pause sentinel.
    (tmp_path / 'PAUSA_NORMAL').touch()
    loop = ast.For(target=ast.Name(id='entry_s', ctx=ast.Store()),
                   iter=ast.Tuple(elts=[ast.Constant(1), ast.Constant(2)], ctx=ast.Load()),
                   body=gate_stmts + ast.parse('dispatched.append(entry_s)').body,
                   orelse=[])
    exec(compile(ast.fix_missing_locations(ast.Module(body=[loop], type_ignores=[])),
                 '<production-pause-gate>', 'exec'), ns)
    assert clocks == [NOW] and type(clocks[0]) is int
    assert con.execute('SELECT state, contract_id, order_id FROM order_intents').fetchone() == ('resolved_no_buy', None, None)
    assert 'pausa_normal' in con.execute('SELECT reasons FROM decisions WHERE id=?', (did,)).fetchone()[0]
    assert all(row['gate_reason'] != 'dispatch_validated' for row in logs)
    assert logs[0]['gate_reason'] == 'pausa_normal' and logs[0]['approved'] is False
    assert ns['outcome'] == 'running'  # no manual review / HALT
    assert not (tmp_path / 'HALT_SISTEMA').exists()
    assert ns['_entries_puladas'] == {1}
    assert ns['_sent'] is None  # sem sentinela de parada: segue retry
    assert dispatched == [2]  # only the boundary after resume is reachable


@pytest.mark.asyncio
async def test_pause_resolved_reserve_then_owner_stop(tmp_path):
    """Pausa com reserva resolvida + sentinela do dono criada no meio
    do gate: o _sent tem que ser lido DEPOIS da resolucao (linha do
    fix) e o episodio sai stopped_by_owner, sem NameError."""
    con, ctx, binding, ref = await reserved(tmp_path)
    con.execute('ALTER TABLE decisions ADD COLUMN reasons TEXT')
    con.execute('UPDATE decisions SET reasons=?', ('["approved"]',))
    did = con.execute('SELECT decision_id FROM order_intents').fetchone()[0]
    tree = ast.parse(inspect.getsource(R))
    assign_gate = next(
        n for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == '_motivo'
                for t in n.targets)
        and isinstance(n.value, ast.Call)
        and getattr(n.value.func, 'id', None) == '_motivo_pausa_gate')
    body = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)
                and n.name == '_tail_compra_borda').body
    _ig = body.index(assign_gate)
    gate_stmts = [assign_gate, body[_ig + 1]]
    assert isinstance(gate_stmts[1], ast.If)
    # A linha do fix (_sent = _parada_solicitada(work_root)) TEM que
    # estar no corpo do If de producao emendado aqui.
    seg = ast.get_source_segment(inspect.getsource(R), gate_stmts[1])
    assert '_sent = _parada_solicitada(work_root)' in seg
    class _ClosureProto(ast.NodeTransformer):
        def visit_Return(self, node):
            if (isinstance(node.value, ast.Constant)
                    and node.value.value in ('retry_borda', 'stop_borda')):
                return (ast.Continue() if node.value.value == 'retry_borda'
                        else ast.Break())
            return node
    gate_stmts = [_ClosureProto().visit(g) for g in gate_stmts]
    logs, dispatched = [], []
    def log_cycle(**row):
        logs.append(row)
        # Dono pede parada DEPOIS da pausa, com a reserva ja resolvida
        # (janela real: sentinela criada enquanto o gate resolve).
        (tmp_path / 'STOP_DONO').touch()
    ns = dict(work_root=tmp_path, _motivo=None,
              _motivo_pausa_gate=R._motivo_pausa_gate,
              _parada_solicitada=R._parada_solicitada,
              refusals=SimpleNamespace(record=lambda **k: None),
              _resolve_corte_sem_compra=R._resolve_corte_sem_compra,
              conn=con, binding=binding, ctx=ctx, now_ms=lambda: NOW,
              extra_syms=None, _forex_reserva=None, log_cycle=log_cycle,
              symbol='frxEURUSD', direction='PUT', cycle_id='test:2',
              _broker_stamps=lambda view: {}, view=None,
              _marca_decisao_abortada=R._marca_decisao_abortada,
              did=did, _entries_puladas=(_puladas_ns := set()),
              _puladas=_puladas_ns, outcome='running',
              dispatched=dispatched)
    (tmp_path / 'PAUSA_NORMAL').touch()
    loop = ast.For(target=ast.Name(id='entry_s', ctx=ast.Store()),
                   iter=ast.Tuple(elts=[ast.Constant(1), ast.Constant(2)], ctx=ast.Load()),
                   body=gate_stmts + ast.parse('dispatched.append(entry_s)').body,
                   orelse=[])
    exec(compile(ast.fix_missing_locations(ast.Module(body=[loop], type_ignores=[])),
                 '<production-pause-gate-stop>', 'exec'), ns)
    # Reserva resolvida sem compra, decisao abortada com o motivo.
    assert con.execute('SELECT state, contract_id, order_id FROM order_intents').fetchone() == ('resolved_no_buy', None, None)
    assert 'pausa_normal' in con.execute('SELECT reasons FROM decisions WHERE id=?', (did,)).fetchone()[0]
    assert logs[0]['gate_reason'] == 'pausa_normal' and logs[0]['approved'] is False
    # Sentinela lida pela linha do fix: sai stopped_by_owner e PARA.
    assert ns['_sent'] == 'STOP_DONO'
    assert ns['outcome'] == 'stopped_by_owner'
    assert dispatched == []  # break na 1a borda: nenhum dispatch alcancavel
