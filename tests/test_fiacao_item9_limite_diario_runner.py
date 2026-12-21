"""Item 9 (stake fixo, sem martingale, limite diario de perda configuravel):
prova ponta a ponta no RUNNER real (ciclo unico, opcao B). O journal e
pre-semeado com o contexto de risco persistente e perdas liquidadas HOJE
(dia BRT) no escopo da conta do runner; o limite vem de
ODT_FOREX_LIMITE_PERDA_DIARIA_USD. Limite atingido = zero compra, vazio = sem limite, stake sempre fixo (sem martingale)."""
import ast
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from scripts import aceite_1_live_demo as motor
from tests.test_aceite1_fixes_driver import _BatchFeed, _run_opcao_b

ENV_DIA = 'ODT_FOREX_LIMITE_PERDA_DIARIA_USD'
REF = 'dot-f6019648308bded3e7d4e371ab251c4d'
SIMBOLOS = ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')
PARES = {s: '%s:forex:%s' % (REF, s) for s in SIMBOLOS}
E = 1000800
HOJE = 1000650
ONTEM = 960200
FONTE = Path(motor.__file__)


def _semeia(tmp_path, perdas, settle_epoch=HOJE):
    """a.sqlite com schema, contexto de risco persistente (o mesmo que o
    runner cria) e uma perda liquidada por item de perdas."""
    conn = sqlite3.connect(str(tmp_path / 'a.sqlite'), isolation_level=None)
    conn.executescript(motor.SCHEMA_SQL.read_text(encoding='utf-8'))
    motor.install_intent_schema(conn)
    motor.load_or_create_risk_context(
        conn, pair_scopes=PARES, now_ms=1000600000)
    for i, perda in enumerate(perdas):
        conn.execute(
            "INSERT INTO order_intents(idempotency_key, scope, decision_id,"
            " proposal_id, ask_price, created_ms, state, settle_profit,"
            " settle_epoch, settle_digest, settle_status)"
            " VALUES (?, ?, ?, ?, 1, ?, 'settled', ?, ?, 'digest', 'lost')",
            ('perda:%d' % i, PARES['frxGBPUSD'], 100 + i, 'fixture:%d' % i,
             settle_epoch * 1000, str(perda), settle_epoch))
    conn.close()


async def _ciclo(tmp_path, monkeypatch, capsys, *, limite=None, perdas=(),
                 settle_epoch=HOJE):
    if limite is not None:
        monkeypatch.setenv(ENV_DIA, limite)
    else:
        monkeypatch.delenv(ENV_DIA, raising=False)
    _semeia(tmp_path, perdas, settle_epoch)
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in motor.PAIRS}
    return await _run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds, clock_start=E - 30,
        rx_schedule=(E - 33, E - 3, E + 2, E + 32))


def _linhas_log(tmp_path):
    caminho = tmp_path / 'work' / 'cycle-log.jsonl'
    return [json.loads(x) for x in caminho.read_text(
        encoding='utf-8').splitlines() if x.strip()]


def _recusas(tmp_path):
    return [d for d in _linhas_log(tmp_path)
            if d.get('gate_reason') == 'reservation_refused']


def _recusas_limite(tmp_path):
    return [d for d in _recusas(tmp_path)
            if 'forex_daily' in d.get('gate_erro_tb_full', '')]


def _intents(tmp_path):
    conn = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        return conn.execute(
            "SELECT idempotency_key, state, contract_id FROM order_intents"
            " ORDER BY created_ms, idempotency_key").fetchall()
    finally:
        conn.close()


def _stakes_decisoes(tmp_path):
    conn = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        return [float(r[0]) for r in conn.execute(
            "SELECT stake FROM decisions WHERE approved=1").fetchall()]
    finally:
        conn.close()


def _sem_compra(tmp_path, code, buy_at, out, motivo_final):
    assert code == 8, out
    assert out['status'] == 'no_signal_documented', out
    assert out['orders_sent'] == 0
    assert buy_at == []
    # so a perda semeada: nenhuma intent nova, nenhuma com contract_id
    intents = _intents(tmp_path)
    assert [i[0] for i in intents if i[0].startswith('perda:')] == [
        i[0] for i in intents]
    assert all(i[2] is None for i in intents)
    recusas = _recusas(tmp_path)
    # sem trava de perna/teto, os 3 candidatos chegam ao gate e o
    # limite diario recusa os 3 (zero compra segue provado acima)
    assert len(recusas) == 3
    for r in recusas:
        assert r['gate_erro'] == 'ValueError'
        assert 'manager.py' in r['gate_erro_tb']
        ultima = r['gate_erro_tb_full'].strip().splitlines()[-1]
        assert ultima == 'ValueError: ' + motivo_final


@pytest.mark.asyncio
async def test_t1_limite_atingido_nao_compra_e_motivo_chega_ao_log(
        tmp_path, monkeypatch, capsys):
    """Perda de US$1 hoje e limite diario US$1: zero compra, motivo no log,
    runner vivo (exit 8, sem HALT). A recusa so acontece se o runner leu a
    perda semeada pelo MESMO escopo/dia que ele usa (sem no-op silencioso)."""
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys, limite='1', perdas=[-1])
    _sem_compra(tmp_path, code, buy_at, out, 'forex_daily_net_loss_limit')
    conn = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        visto = motor.net_dia_conta(
            conn, REF, motor.inicio_dia_brt_s(E))
    finally:
        conn.close()
    assert visto == Decimal('-1')


@pytest.mark.asyncio
async def test_t2_exposicao_reservada_estoura_o_limite(
        tmp_path, monkeypatch, capsys):
    """Limite 1,5 com perda de 1: a proxima entrada de US$1 levaria a perda
    a 2 (> 1,5) e o limite recusa antes de comprar."""
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys, limite='1.5', perdas=[-1])
    _sem_compra(tmp_path, code, buy_at, out, 'forex_daily_reserved_exposure')


@pytest.mark.asyncio
@pytest.mark.parametrize('limite', [None, ''])
async def test_t3_vazio_e_sem_limite_mesmo_com_perda_enorme(
        tmp_path, monkeypatch, capsys, limite):
    """Limite ausente ou vazio = DESLIGADO: mesma perda gigante, compra
    normal na borda."""
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys, limite=limite, perdas=[-1000])
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    assert len(buy_at) == 1 and E <= buy_at[0] < E + 2
    assert _recusas_limite(tmp_path) == []


@pytest.mark.asyncio
@pytest.mark.parametrize('perdas', [[-1], [-1, -1, -1]])
async def test_t4_abaixo_do_limite_compra_com_stake_fixo_sem_martingale(
        tmp_path, monkeypatch, capsys, perdas):
    """Limite 10 nao estourado: compra normal e o stake continua o fixo
    configurado (1.0) mesmo apos 1 ou 3 perdas seguidas (nunca dobra)."""
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys, limite='10', perdas=perdas)
    # stake conferido ANTES da reserva/compra: dobra pos-perda morre aqui
    stakes = _stakes_decisoes(tmp_path)
    reais = [x for x in stakes if x > 0]
    assert reais and set(reais) == {1.0}, stakes
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    assert len(buy_at) == 1 and E <= buy_at[0] < E + 2


@pytest.mark.asyncio
@pytest.mark.parametrize('limite', ['0', '-1', 'abc', 'nan'])
async def test_t5_limite_invalido_recusa_no_boot_sem_comprar(
        tmp_path, monkeypatch, capsys, limite):
    """Limite configurado invalido nunca vira 'sem limite': o runner recusa
    a configuracao no boot (status error, exit 1) e nada e comprado."""
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys, limite=limite, perdas=[-1])
    assert code == 1, out
    assert out['status'] == 'error'
    assert out['code'] == 'ValueError'
    assert 'forex_stake_cfg.py' in out['error_diag']['site']
    assert buy_at == []
    assert all(i[2] is None for i in _intents(tmp_path))


@pytest.mark.asyncio
async def test_t6_perda_de_ontem_nao_conta_hoje(
        tmp_path, monkeypatch, capsys):
    """A perda liquidada ANTES da virada do dia BRT nao entra no limite de
    hoje: mesmo limite 1 e perda 1, a compra sai normal."""
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys, limite='1', perdas=[-1],
        settle_epoch=ONTEM)
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    assert len(buy_at) == 1 and E <= buy_at[0] < E + 2
    assert _recusas_limite(tmp_path) == []


def test_t7_cfg_boot_le_o_limite_do_env(monkeypatch):
    monkeypatch.setenv(ENV_DIA, '7.5')
    assert motor._forex_cfg_boot().limite_perda_diaria_usd == Decimal('7.5')
    monkeypatch.setenv(ENV_DIA, '')
    assert motor._forex_cfg_boot().limite_perda_diaria_usd is None
    monkeypatch.delenv(ENV_DIA, raising=False)
    assert motor._forex_cfg_boot().limite_perda_diaria_usd is None


def test_t7_ast_risk_manager_do_runner_recebe_o_cfg_do_env_e_o_gate_le_o_limite():
    arvore = ast.parse(FONTE.read_text(encoding='utf-8'))
    com_cfg = [
        n for n in ast.walk(arvore)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        and n.func.id == 'RiskManager'
        and any(k.arg == 'forex_cfg' for k in n.keywords)]
    assert len(com_cfg) >= 2
    for chamada in com_cfg:
        valor = [k.value for k in chamada.keywords
                 if k.arg == 'forex_cfg'][0]
        assert isinstance(valor, ast.Call)
        assert isinstance(valor.func, ast.Name)
        assert valor.func.id == '_forex_cfg_boot'
    gate = [n for n in arvore.body if isinstance(n, ast.FunctionDef)
            and n.name == '_gate_3b_motivo'][0]
    assert 'limite_perda_diaria_usd' in ast.unparse(gate)


@pytest.fixture(autouse=True)
def _item8_multi_par_off(request, monkeypatch):
    # Item 8: so t3/t4/t6 pinam o legado (2a compra legitima do multi);
    # t1/t2 exigem o multi ligado.
    if request.node.name.startswith(
            ('test_t3_', 'test_t4_', 'test_t6_')):
        monkeypatch.setenv('ODT_MULTI_PAR', '0')
