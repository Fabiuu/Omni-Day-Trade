"""Fiacao do item 17 no runner: _aplica_peso_regime_ciclo (flag
ODT_APRENDIZADO_LLM, default OFF) aplica o peso por regime depois do peso do
scorecard. Provas: flag OFF nao chama nada; regime invalido nao le o
journal; ON com evidencia gravada PELO PROPRIO RUNNER
(_persist_agent_settlement_memories_core) com os rotulos do runner
(deriv/options/demo) e achada e muda o peso."""
import ast
import sqlite3
from pathlib import Path

import pytest

from scripts import aceite_1_live_demo as motor
from tests.test_aceite1_fixes_driver import _BatchFeed, _run_opcao_b

SCHEMA_VIVO = Path(__file__).parent / "fixtures" / "omni_live_schema.sql"
SIMBOLO = 'frxEURUSD'
FONTE = Path(motor.__file__)
PW = (('analyst_technical', '1'), ('analyst_trend', '1'))
CTX_TREND = {'analyst_volatility': {'regime': 'trend'}}


def _journal(tmp_path, n_ops, regime='trend'):
    """DB com o schema vivo + n_ops liquidadas (todas win, CALL, no regime)."""
    conn = sqlite3.connect(str(tmp_path / "journal.db"))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    for i in range(n_ops):
        cid = 1000 + i
        decided = 1700000000 + i * 900
        payout = (1.80, 1.95, 2.10)[i % 3]
        cur = conn.execute(
            "INSERT INTO signals (symbol, epoch, regime, indicators, conta)"
            " VALUES (?, ?, ?, ?, ?)", (SIMBOLO, decided, regime, "{}", "DEMO"))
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


def _chama(conn, tmp_path, contexts=CTX_TREND, pw=PW, versao='aprendido_v1'):
    return motor._aplica_peso_regime_ciclo(
        pw, versao, conn, tmp_path, contexts=contexts, conta='DEMO',
        extra_symbols=None)


class _ChamouModulo(BaseException):
    """BaseException: o except Exception da fiacao NAO engole (senao um
    mutante que chamasse o modulo passaria despercebido)."""


def _explode(*a, **k):
    raise _ChamouModulo('modulo do regime nao deveria ser chamado')


def test_flag_off_identico_e_sem_chamada(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_APRENDIZADO_LLM', raising=False)
    monkeypatch.setattr(motor, '_decisoes_regime', _explode)
    monkeypatch.setattr(motor, '_aplica_peso_regime', _explode)
    pw, ver = _chama(None, tmp_path)
    assert pw is PW and ver == 'aprendido_v1'
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '0')
    pw, ver = _chama(None, tmp_path)
    assert pw is PW and ver == 'aprendido_v1'


@pytest.mark.parametrize('contexts', [
    None, {}, {'a': {}}, {'a': {'regime': None}}, {'a': {'regime': ''}},
    {'a': {'regime': 'unknown'}}, {'a': 'x'}])
def test_regime_ausente_ou_invalido_nao_le_o_journal(tmp_path, monkeypatch,
                                                     contexts):
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    monkeypatch.setattr(motor, '_decisoes_regime', _explode)
    monkeypatch.setattr(motor, '_aplica_peso_regime', _explode)
    pw, ver = _chama(None, tmp_path, contexts=contexts)
    assert pw is PW and ver == 'aprendido_v1'


def test_flag_on_sem_evidencia_identico(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 0)
    pw, ver = _chama(conn, tmp_path)
    assert pw == PW and ver == 'aprendido_v1'


def test_flag_on_abaixo_da_amostra_minima_identico(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 29)
    _grava_votos_pelo_runner(tmp_path, monkeypatch, 29)
    pw, ver = _chama(conn, tmp_path)
    assert pw == PW and ver == 'aprendido_v1'


def test_flag_on_com_evidencia_do_runner_sobe_peso_vezes_sqrt_mult(
        tmp_path, monkeypatch):
    """35 wins do analyst_technical gravadas pelo writer do runner no regime
    trend, com os rotulos do runner (deriv/options/demo/demo_verified): o
    modulo ACHA a evidencia (mult 2,0 no cap) e o peso vira 1*sqrt(2)=1,4142;
    o outro agente (sem evidencia) fica em 1; versao igual."""
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 35)
    _grava_votos_pelo_runner(tmp_path, monkeypatch, 35)
    ds = motor._decisoes_regime(
        conn, tmp_path, broker='deriv', product='options',
        environment='demo', provenance=motor._prov_conta('DEMO'),
        extra_symbols=None, conta='DEMO')
    assert len(ds) == 35, 'modulo nao achou a evidencia gravada pelo runner'
    assert {d.environment for d, _r in ds} == {'demo'}
    assert {d.provenance for d, _r in ds} == {'demo_verified'}
    assert {r for _d, r in ds} == {'trend'}
    pw, ver = _chama(conn, tmp_path)
    assert dict(pw)['analyst_technical'] == '1.4142'
    assert dict(pw)['analyst_trend'] == '1'
    assert ver == 'aprendido_v1'
    assert pw != PW


def test_regime_do_ciclo_diferente_do_gravado_identico(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 35)
    _grava_votos_pelo_runner(tmp_path, monkeypatch, 35)
    pw, ver = _chama(conn, tmp_path,
                     contexts={'analyst_volatility': {'regime': 'sideways'}})
    assert pw == PW and ver == 'aprendido_v1'


def test_composicao_com_scorecard_ja_aplicado_respeita_clamp(
        tmp_path, monkeypatch):
    """Peso de entrada ja com o scorecard (2,0): 2*sqrt(2) cortado em 2,0; o
    agente sem evidencia fica intacto."""
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 35)
    _grava_votos_pelo_runner(tmp_path, monkeypatch, 35)
    alto = (('analyst_technical', '2'), ('analyst_trend', '0.5'))
    pw, ver = _chama(conn, tmp_path, pw=alto, versao='v')
    assert dict(pw)['analyst_technical'] == '2'
    assert dict(pw)['analyst_trend'] == '0.5'
    assert ver == 'v'


def test_composicao_sqrt_sobre_peso_do_scorecard(tmp_path, monkeypatch):
    """Entrada 1,2 (scorecard ja aplicado) * sqrt(2) = 1,6971 (sem clamp)."""
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 35)
    _grava_votos_pelo_runner(tmp_path, monkeypatch, 35)
    entrada = (('analyst_technical', '1.2'), ('analyst_trend', '1'))
    pw, _ver = _chama(conn, tmp_path, pw=entrada)
    assert dict(pw)['analyst_technical'] == '1.6971'


@pytest.mark.parametrize('quebra', ['_decisoes_regime', '_aplica_peso_regime'])
def test_falha_do_modulo_devolve_pesos_originais(tmp_path, monkeypatch,
                                                 quebra):
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    conn = _journal(tmp_path, 35)
    _grava_votos_pelo_runner(tmp_path, monkeypatch, 35)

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


def test_ast_chamada_logo_apos_scorecard_e_antes_de_prep_numerico():
    fn = _run_fn()
    sc = _linhas_chamada(fn, '_aplica_peso_scorecard_ciclo')
    rg = _linhas_chamada(fn, '_aplica_peso_regime_ciclo')
    assert len(sc) == 1 and len(rg) == 1
    assert rg[0] > sc[0]
    marcas = sorted(
        n.lineno for n in ast.walk(fn)
        if isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Subscript)
            and isinstance(t.value, ast.Name) and t.value.id == '_prep_marks'
            and isinstance(t.slice, ast.Constant)
            and t.slice.value == 'prep_numerico_s' for t in n.targets))
    assert len(marcas) == 1 and rg[0] < marcas[0]
    # Issue 342: depois do regime entra o piso 0,90 do ciclo noturno,
    # ainda antes da marca de prep; nada mais entre scorecard e a marca.
    piso = _linhas_chamada(fn, '_aplica_piso_cerebro_ciclo')
    # item 17: piso so no peso final; pre/pos-regime auditados ficam
    # pre-piso para o delta medir o fator de regime sem sumir no piso
    assert len(piso) == 1 and rg[0] < piso[0] < marcas[0]
    entre = [n for n in ast.walk(fn) if isinstance(n, ast.stmt)
             and sc[0] < n.lineno < marcas[0]]
    assert [type(s).__name__ for s in entre if s.lineno > sc[0]] == [
        'Assign', 'Assign', 'Assign']


def test_ast_flag_e_a_primeira_guarda_da_funcao():
    arvore = ast.parse(FONTE.read_text(encoding='utf-8'))
    fn = [n for n in arvore.body if isinstance(n, ast.FunctionDef)
          and n.name == '_aplica_peso_regime_ciclo'][0]
    corpo = [s for s in fn.body if not (isinstance(s, ast.Expr)
             and isinstance(s.value, ast.Constant))]
    primeiro = corpo[0]
    assert isinstance(primeiro, ast.If)
    txt = ast.unparse(primeiro.test)
    assert 'ODT_APRENDIZADO_LLM' in txt and "'1'" in txt
    assert isinstance(primeiro.body[0], ast.Return)


def test_ponta_a_ponta_regime_vem_do_contexts_real_do_runner(
        tmp_path, monkeypatch):
    """Mesma montagem de run(): build_team com as flags do runner ->
    _feed_contexts com 60 velas -> o regime esta em contexts (condicao de
    aceite) e a funcao ACHA a evidencia gravada pelo runner no regime."""
    from engine.agents.llm import FakeLlmClient
    from engine.agents.team import build_team
    from tests.test_v20_failover import _fake_feed_com_candles
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    team = build_team(
        FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"f"}'),
        'fake', profile='forex_v1', directional_enabled=True,
        numeric_directional_enabled=True, azathoth_directional_enabled=True,
        memory_enabled=False)
    ctx = motor._feed_contexts(
        team, {SIMBOLO: _fake_feed_com_candles(payout=1.95)})
    regime = motor._regime_do_ciclo(ctx)
    assert regime in ('trend', 'sideways', 'volatile')
    conn = _journal(tmp_path, 35, regime=regime)
    _grava_votos_pelo_runner(tmp_path, monkeypatch, 35)
    pw, _ver = _chama(conn, tmp_path, contexts=ctx)
    assert dict(pw)['analyst_technical'] == '1.4142'


@pytest.mark.asyncio
async def test_golden_ciclo_flag_off_nao_toca_o_regime(
        tmp_path, monkeypatch, capsys):
    monkeypatch.delenv('ODT_APRENDIZADO_LLM', raising=False)
    monkeypatch.setattr(motor, '_decisoes_regime', _explode)
    monkeypatch.setattr(motor, '_aplica_peso_regime', _explode)
    E = 1000800
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in motor.PAIRS}
    code, buy_at, out = await _run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=(E - 33, E - 3, E + 2, E + 32))
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    assert len(buy_at) == 1 and E <= buy_at[0] < E + 2


@pytest.mark.asyncio
async def test_golden_ciclo_flag_on_sem_evidencia_igual_ao_off(
        tmp_path, monkeypatch, capsys):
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
