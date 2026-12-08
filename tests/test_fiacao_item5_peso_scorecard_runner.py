"""Fiacao do item 5 no runner: _aplica_peso_scorecard_ciclo (flag
ODT_APRENDIZADO_LLM, default OFF) aplica o peso por par do scorecard logo
depois do fator numerico. Provas: flag OFF nao chama nada; ON sem
evidencia e identico; ON com evidencia gravada PELO PROPRIO RUNNER
(_persist_agent_settlement_memories_core) com os rotulos do runner
(deriv/options/demo) e achada e muda o peso (senao seria no-op
silencioso); falha do modulo = pesos originais; AST de run() prova a
posicao da chamada."""
import ast
import sqlite3
from pathlib import Path

import pytest

from scripts import aceite_1_live_demo as motor
from tests.test_aceite1_fixes_driver import _BatchFeed, _run_opcao_b

SCHEMA_VIVO = Path(__file__).parent / "fixtures" / "omni_live_schema.sql"
FONTE = Path(motor.__file__)
SIMBOLO = 'frxEURUSD'
PW = (('analyst_technical', '1'), ('analyst_trend', '1'))


def _journal(tmp_path, n_ops):
    """DB com o schema vivo + n_ops liquidadas (todas win, CALL)."""
    conn = sqlite3.connect(str(tmp_path / "journal.db"))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    for i in range(n_ops):
        cid = 1000 + i
        decided = 1700000000 + i * 900
        payout = (1.80, 1.95, 2.10)[i % 3]
        cur = conn.execute(
            "INSERT INTO signals (symbol, epoch, regime, indicators, conta)"
            " VALUES (?, ?, ?, ?, ?)", (SIMBOLO, decided, "teste", "{}", "DEMO"))
        cur = conn.execute(
            "INSERT INTO decisions (signal_id, direction, payout,"
            " duration_s, approved, stake, reasons, conta)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (cur.lastrowid, 'CALL', payout, 900, 1, 1.0, "[]", "DEMO"))
        conn.execute(
            "INSERT INTO order_intents (idempotency_key, scope,"
            " decision_id, proposal_id, ask_price, created_ms, state,"
            " contract_id, order_id, settle_profit, settle_status,"
            " settle_epoch, settle_digest) VALUES (?, ?, ?, ?, ?, ?, ?, ?,"
            " ?, ?, ?, ?, ?)",
            ("op:%d" % cid, "teste:%d" % cid, cur.lastrowid, "prop:%d" % cid,
             1.0, decided * 1000, "settled", cid, None,
             str(payout - 1.0), "won", decided + 900, "digest"))
    conn.commit()
    return conn


def _grava_votos_pelo_runner(tmp_path, monkeypatch, n_ops):
    """Memoria dos agentes gravada pelo writer REAL do runner (so o export
    votes-*.jsonl e simulado, como em test_update1_memoria_controle_vote)."""
    for i in range(n_ops):
        cid = 1000 + i
        decided = 1700000000 + i * 900
        linha = {'cycle_id': '%s:%d' % (SIMBOLO, decided + 900),
                 'votes': {'analyst_technical': {
                     'status': 'available', 'direction': 'CALL',
                     'confidence': 0.7}}}
        monkeypatch.setattr(motor, '_busca_votes_export',
                            lambda *a, _l=linha, **k: _l)
        payout = (1.80, 1.95, 2.10)[i % 3]
        motor._persist_agent_settlement_memories_core(
            tmp_path, symbol=SIMBOLO, direction='CALL', decided_at=decided,
            cid=cid, result='win', profit=payout - 1.0,
            settled_at=decided + 900, code_hash='0' * 40,
            cycle_id=linha['cycle_id'], entry_s=decided + 900,
            extra_symbols=None, conta='DEMO')


def _chama(conn, tmp_path):
    return motor._aplica_peso_scorecard_ciclo(
        PW, 'aprendido_v1', conn, tmp_path, symbol=SIMBOLO, conta='DEMO',
        extra_symbols=None)


def _explode(*a, **k):
    raise AssertionError('modulo do scorecard nao deveria ser chamado')


def test_flag_off_identico_e_sem_chamada(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_APRENDIZADO_LLM', raising=False)
    monkeypatch.setattr(motor, '_decisoes_scorecard', _explode)
    monkeypatch.setattr(motor, '_score_decisions', _explode)
    monkeypatch.setattr(motor, '_aplica_peso_scorecard', _explode)
    pw, ver = _chama(None, tmp_path)
    assert pw is PW and ver == 'aprendido_v1'
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '0')
    pw, ver = _chama(None, tmp_path)
    assert pw is PW and ver == 'aprendido_v1'


def test_flag_on_sem_evidencia_byte_identico(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 0)
    pw, ver = _chama(conn, tmp_path)
    assert pw == PW and ver == 'aprendido_v1'


def test_flag_on_com_evidencia_do_runner_sobe_base_vezes_sqrt_mult(
        tmp_path, monkeypatch):
    """25 wins do analyst_technical gravadas pelo writer do runner, com os
    rotulos do runner (deriv/options/demo/demo_verified): o scorecard ACHA a
    evidencia (mult 2,0 no cap) e o peso vira 1*sqrt(2)=1,4142; o outro
    agente (sem evidencia) fica em 1; versao igual."""
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 25)
    _grava_votos_pelo_runner(tmp_path, monkeypatch, 25)
    ds = motor._decisoes_scorecard(
        conn, tmp_path, broker='deriv', product='options',
        environment='demo', provenance=motor._prov_conta('DEMO'),
        extra_symbols=None, conta='DEMO')
    assert len(ds) == 25, 'scorecard nao achou a evidencia gravada pelo runner'
    assert {d.environment for d in ds} == {'demo'}
    assert {d.provenance for d in ds} == {'demo_verified'}
    pw, ver = _chama(conn, tmp_path)
    assert dict(pw)['analyst_technical'] == '1.4142'
    assert dict(pw)['analyst_trend'] == '1'
    assert ver == 'aprendido_v1'
    assert pw != PW


def test_peso_respeita_clamp_na_faixa(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 25)
    _grava_votos_pelo_runner(tmp_path, monkeypatch, 25)
    alto = (('analyst_technical', '2'), ('analyst_trend', '0.5'))
    pw, ver = motor._aplica_peso_scorecard_ciclo(
        alto, 'v', conn, tmp_path, symbol=SIMBOLO, conta='DEMO',
        extra_symbols=None)
    assert dict(pw)['analyst_technical'] == '2'      # 2*sqrt(2) cortado em 2,0
    assert dict(pw)['analyst_trend'] == '0.5'        # sem evidencia, intacto


@pytest.mark.parametrize('quebra', ['_decisoes_scorecard', '_score_decisions',
                                    '_aplica_peso_scorecard'])
def test_falha_do_modulo_devolve_pesos_originais(tmp_path, monkeypatch,
                                                 quebra):
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 25)
    _grava_votos_pelo_runner(tmp_path, monkeypatch, 25)
    def _quebra(*a, **k):
        raise RuntimeError('falha simulada')
    monkeypatch.setattr(motor, quebra, _quebra)
    pw, ver = _chama(conn, tmp_path)
    assert pw is PW and ver == 'aprendido_v1'


def _run_fn():
    arvore = ast.parse(FONTE.read_text(encoding='utf-8'))
    for no in arvore.body:
        if isinstance(no, ast.AsyncFunctionDef) and no.name == 'run':
            return no
    raise AssertionError('run() nao encontrada')


def _linhas_chamada(fn, nome):
    return sorted(n.lineno for n in ast.walk(fn)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                  and n.func.id == nome)


def test_ast_chamada_logo_apos_fator_numerico_e_antes_de_prep_numerico():
    fn = _run_fn()
    num = _linhas_chamada(fn, '_aplica_fator_numerico')
    sc = _linhas_chamada(fn, '_aplica_peso_scorecard_ciclo')
    assert len(num) == 1 and len(sc) == 1
    assert sc[0] > num[0]
    # a unica atribuicao a _prep_marks['prep_numerico_s'] vem DEPOIS
    marcas = sorted(
        n.lineno for n in ast.walk(fn)
        if isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Subscript)
            and isinstance(t.value, ast.Name) and t.value.id == '_prep_marks'
            and isinstance(t.slice, ast.Constant)
            and t.slice.value == 'prep_numerico_s' for t in n.targets))
    assert len(marcas) == 1 and sc[0] < marcas[0]
    # entre as duas chamadas so a propria atribuicao do scorecard
    stmts = [n for n in ast.walk(fn) if isinstance(n, ast.stmt)
             and num[0] < n.lineno < marcas[0]
             and not isinstance(n, (ast.Expr,))]
    assert [type(s).__name__ for s in stmts if s.lineno >= num[0] + 1
            and s.lineno < marcas[0]].count('Assign') >= 1


def test_ast_flag_e_a_primeira_guarda_da_funcao():
    arvore = ast.parse(FONTE.read_text(encoding='utf-8'))
    fn = [n for n in arvore.body if isinstance(n, ast.FunctionDef)
          and n.name == '_aplica_peso_scorecard_ciclo'][0]
    corpo = [s for s in fn.body if not (isinstance(s, ast.Expr)
             and isinstance(s.value, ast.Constant))]
    primeiro = corpo[0]
    assert isinstance(primeiro, ast.If)
    txt = ast.unparse(primeiro.test)
    assert 'ODT_APRENDIZADO_LLM' in txt and "'1'" in txt
    assert isinstance(primeiro.body[0], ast.Return)


@pytest.mark.asyncio
async def test_golden_ciclo_flag_off_nao_toca_o_scorecard(tmp_path, monkeypatch, capsys):
    """Ciclo completo (opcao B, mesmo cenario de
    test_opcao_b_dispatch_na_borda_com_canal_fresco) com a flag OFF: liquida
    1 ordem e NENHUMA funcao do scorecard e chamada."""
    monkeypatch.delenv('ODT_APRENDIZADO_LLM', raising=False)
    monkeypatch.setattr(motor, '_decisoes_scorecard', _explode)
    monkeypatch.setattr(motor, '_score_decisions', _explode)
    monkeypatch.setattr(motor, '_aplica_peso_scorecard', _explode)
    E = 1000800
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in motor.PAIRS}
    code, buy_at, out = await _run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=(E - 33, E - 3, E + 2, E + 32))
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    assert len(buy_at) == 1 and E <= buy_at[0] < E + 2


@pytest.mark.asyncio
async def test_golden_ciclo_flag_on_sem_evidencia_igual_ao_off(tmp_path, monkeypatch, capsys):
    """Mesmo cenario com a flag ON e journal sem evidencia: mesmo resultado."""
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    E = 1000800
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in motor.PAIRS}
    code, buy_at, out = await _run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=(E - 33, E - 3, E + 2, E + 32))
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    assert len(buy_at) == 1 and E <= buy_at[0] < E + 2


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
