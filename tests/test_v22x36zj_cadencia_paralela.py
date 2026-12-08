"""v22x36zj (decisão registrada, desenho aprovado 00:16): cadencia paralela da
DEMO no perfil 96/dia - a compra da borda nova sai na hora da borda,
sem esperar a liquidacao do contrato anterior; teto de 2 contratos de
USD 1 abertos; borda pulada com 2 abertos registrada com motivo
proprio; NENHUM limite diario bloqueia a DEMO (removido no 4daa5569,
decisão registrada. REAL e o caminho sem a flag
seguem byte-identicos (coberto pelas suites existentes).
"""
from collections import Counter
from decimal import Decimal
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner

_FD = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness', _FD)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

E = 1000800
E2 = E + 900
E3 = E + 1800


def _feeds():
    return {s: fx._BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}


def _motivos_cycle_log(clog):
    # Contagem curta dos motivos do cycle-log (cabe nos primeiros 500
    # caracteres do atributo message do junit).
    contagem = Counter()
    for bruta in clog.splitlines():
        try:
            reg = json.loads(bruta)
        except ValueError:
            continue
        if not isinstance(reg, dict):
            continue
        for chave in sorted(reg):
            if any(p in chave for p in ('gate', 'reason', 'motivo', 'evento', 'event')):
                contagem['%s=%s' % (chave, reg[chave])] += 1
    return '; '.join('%s x%d' % (k, n) for k, n in contagem.most_common())[:300]


def _resumo_cycle_log(clog):
    # Resumo curto do cycle-log para a mensagem de falha (uma linha por
    # evento: ts_epoch e os campos de motivo/evento/contratos).
    linhas = []
    for bruta in clog.splitlines():
        try:
            reg = json.loads(bruta)
        except ValueError:
            continue
        if not isinstance(reg, dict):
            continue
        campos = ['ts_epoch=%s' % reg.get('ts_epoch')]
        for chave in sorted(reg):
            if any(p in chave for p in ('gate', 'reason', 'motivo', 'evento', 'event')):
                campos.append('%s=%s' % (chave, reg[chave]))
        for chave in ('contratos_abertos', 'segundos_desde_borda'):
            if chave in reg:
                campos.append('%s=%s' % (chave, reg[chave]))
        linhas.append(' '.join(campos))
    return '\n'.join(linhas[-60:])


def _rx_ate(*edges):
    rx = []
    for e in edges:
        rx += [e - 33, e - 3, e + 2, e + 32]
    return tuple(rx)


def _intents(db_path):
    with sqlite3.connect(str(db_path)) as conn:
        return dict(conn.execute(
            "SELECT contract_id, state FROM order_intents"
            " WHERE contract_id IS NOT NULL").fetchall())


def _ops(tmp_path):
    out = {}
    for o in (tmp_path / 'work' / 'ops' / 'DEMO').glob('*.json'):
        c = json.loads(o.read_text())
        out[c.get('operation_id')] = c
    return out


@pytest.mark.asyncio
async def test_dois_edges_duas_compras_sem_esperar_liquidacao(
        tmp_path, monkeypatch, capsys):
    # (i) a borda E+900 compra na hora, com o contrato da borda E
    # ainda em voo; as DUAS liquidacoes saem pelas tasks paralelas.
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(),
        rx_schedule=_rx_ate(E, E2),
        bar_schedule=((E2 - 33, E + 780),),
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    assert code == 0, out
    assert len(buy_at) == 2, buy_at
    assert E <= buy_at[0] < E + 2
    assert E2 <= buy_at[1] < E2 + 2
    assert out['status'] == 'settled' and out['orders_sent'] == 2, out
    # decisão registrada: par ocupado pulado com motivo registrado.
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    assert 'par_ocupado_contrato_aberto' in clog
    intents = _intents(tmp_path / 'a.sqlite')
    assert intents.get(804) == 'settled' and intents.get(805) == 'settled', intents


@pytest.mark.asyncio
async def test_teto_dois_contratos_pula_borda_com_motivo(
        tmp_path, monkeypatch, capsys):
    # (ii) com 2 contratos ABERTOS (liquidam so em E+1900) a 3a borda
    # (E+1800) NAO compra: gate_reason proprio no cycle-log, com a
    # quantidade de contratos abertos. Os 2 liquidam na saida.
    tarde = {804: dict(sell_time=E + 1900),
             805: dict(sell_time=E + 1900)}
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(),
        rx_schedule=_rx_ate(E, E2, E3),
        bar_schedule=((E2 - 33, E2 - 120), (E3 - 33, E3 - 120)),
        poc_overrides=tarde,
        extra_argv=('--perfil-demo-96', '--max-minutes', '32'))
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    # diagnostico permanente (#165, #211): na falha mostra o resumo do cycle-log.
    if len(buy_at) != 2:
        pytest.fail('buy_at=%r motivos: %s\n%s' % (
            buy_at, _motivos_cycle_log(clog), _resumo_cycle_log(clog)))
    assert E <= buy_at[0] < E + 2
    assert E2 <= buy_at[1] < E2 + 2
    assert 'exposicao_maxima_2' in clog
    assert '"contratos_abertos": 2' in clog
    intents = _intents(tmp_path / 'a.sqlite')
    assert intents.get(804) == 'settled' and intents.get(805) == 'settled', intents


@pytest.mark.asyncio
async def test_liquidacoes_paralelas_aplicam_cada_lucro_no_contrato_certo(
        tmp_path, monkeypatch, capsys):
    # (iii) A liquida ~E+900 com B aberto; B liquida depois (E+1900).
    # Cada liquidacao aplica no PROPRIO contrato: op:<cid> com o
    # decided_at da SUA borda e os dois intents settled.
    tarde_b = {805: dict(sell_time=E + 1900)}
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(),
        rx_schedule=_rx_ate(E, E2),
        bar_schedule=((E2 - 33, E + 780),),
        poc_overrides=tarde_b,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    assert code == 0, out
    assert len(buy_at) == 2, buy_at
    assert out['status'] == 'settled', out
    intents = _intents(tmp_path / 'a.sqlite')
    assert intents.get(804) == 'settled' and intents.get(805) == 'settled', intents
    ops = _ops(tmp_path)
    assert 'op:804' in ops and 'op:805' in ops, sorted(ops)
    assert ops['op:804']['decided_at'] < ops['op:805']['decided_at']
    assert abs(ops['op:804']['decided_at'] - E) < 60
    assert abs(ops['op:805']['decided_at'] - E2) < 60
    assert ops['op:804']['result'] == 'win' and ops['op:805']['result'] == 'win'


@pytest.mark.asyncio
async def test_stop_durante_settlement_paralelo_sem_compra_nem_trava(
        tmp_path, monkeypatch, capsys):
    # (iv) STOP do dono com a liquidacao em voo: nenhuma compra nova,
    # a task sai sozinha (regra v22x34 preservada: a sentinela do dono
    # interrompe o poll) e o run encerra sem travar; o contrato fica
    # bought_unrecorded para o drain do proximo boot.
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(),
        rx_schedule=_rx_ate(E, E2),
        bar_schedule=((E2 - 33, E + 780),),
        profit_mode='empty', stop_file_after_buy=True,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    assert code == 4, out
    assert len(buy_at) == 1, buy_at
    assert out['status'] in ('stopped_by_owner', 'shutdown_endpoint'), out
    assert out['orders_sent'] == 1, out
    intents = _intents(tmp_path / 'a.sqlite')
    assert intents.get(804) == 'bought_unrecorded', intents


@pytest.mark.asyncio
async def test_nenhum_par_elegivel_edge_pulado_com_motivo(
        tmp_path, monkeypatch, capsys):
    # decisão registrada: com o UNICO par do universo ocupado por um
    # contrato aberto, o edge e pulado com motivo explicito
    # (nenhum_par_elegivel) e NENHUMA compra nova sai.
    tarde = {804: dict(sell_time=E + 1900)}
    feeds1 = {'frxEURUSD': fx._BatchFeed([E - 120], last_rx=E - 33)}
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds1,
        rx_schedule=_rx_ate(E, E2),
        bar_schedule=((E2 - 33, E + 780),),
        poc_overrides=tarde,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25',
                    '--symbols', 'frxEURUSD'))
    assert len(buy_at) == 1, buy_at
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    assert 'nenhum_par_elegivel' in clog


@pytest.mark.asyncio
async def test_restart_com_dois_abertos_drain_reconcilia(
        tmp_path, monkeypatch, capsys):
    # (v) restart com 2 contratos abertos: o drain de boot reconcilia
    # os DOIS (POC vendida, sell_time ja passado no 2o boot).
    # 1o run: os 2 contratos ficam ABERTOS (POC is_sold=0, status
    # open - a Deriv ainda nao vendeu); as tasks esgotam o prazo e o
    # run sai sem liquidar nada.
    # A vende so em E+1900 (longo); o STOP cai em E2+5 (fake,
    # deterministico) com os DOIS ainda abertos.
    tarde = {804: dict(sell_time=E + 1900)}
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(),
        rx_schedule=_rx_ate(E, E2),
        bar_schedule=((E2 - 33, E + 780),),
        poc_overrides=tarde, stop_at_clock=E2 + 5,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    assert code == 4, out
    assert len(buy_at) == 2, buy_at
    intents = _intents(tmp_path / 'a.sqlite')
    assert intents.get(804) == 'bought_unrecorded', intents
    assert intents.get(805) == 'bought_unrecorded', intents
    # 2o boot no MESMO tmp_path, relogio ja depois do sell_time
    # anunciado; o STOP do 1o run e removido (dono rearmou).
    (tmp_path / 'work' / 'STOP').unlink()
    # 2o boot no MESMO DIA UTC (late_cross_day_settlement e guard
    # real), DEPOIS do sell_time; o drain reconcilia pela profit_table.
    feeds2 = {s: fx._BatchFeed([E3 + 780], last_rx=E3 + 867)
              for s in runner.PAIRS}
    code2, buy_at2, out2 = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds2,
        rx_schedule=(), profit_all=True,
        clock_start=E3 + 867.0, seed_buys={804: E, 805: E2},
        extra_argv=('--perfil-demo-96', '--max-minutes', '5'))
    assert len(buy_at2) == 0, buy_at2
    intents = _intents(tmp_path / 'a.sqlite')
    assert intents.get(804) == 'settled', (intents, out2)
    assert intents.get(805) == 'settled', (intents, out2)


@pytest.mark.asyncio
async def test_sem_limite_diario_bloqueando_demo_e2e(
        tmp_path, monkeypatch, capsys):
    # (vii) e2e da ordem 22/11 (4daa5569): perda diaria ALEM do limiar
    # fica REGISTRADA (loss_latched) mas NUNCA bloqueia a compra na
    # DEMO. Prova de ponta a ponta: o banco ja nasce latchado e a
    # borda compra mesmo assim. O kill_switch do dono NAO e este
    # teste (coberto na camada de reserva).
    import sqlite3 as _sq
    from engine.risk.forex_persistent_session import load_or_create_risk_context
    from engine.risk.forex_control import install_control, observe_net, read_control
    from engine.execution.executor import _tx, install_intent_schema
    ref = 'dot-f6019648308bded3e7d4e371ab251c4d'
    scopes = {s2: ref + ':forex:' + s2 for s2 in sorted(runner.PAIRS)}
    db = tmp_path / 'a.sqlite'
    conn = _sq.connect(str(db), isolation_level=None)
    install_intent_schema(conn)
    ctx = load_or_create_risk_context(conn, pair_scopes=scopes,
                                      now_ms=(E - 30) * 1000)
    install_control(conn, ctx.control_session_id, (E - 30) * 1000)
    with _tx(conn):
        st = observe_net(conn, ctx.control_session_id, (E - 30) * 1000, -15,
                        limite_perda_diaria_usd=Decimal("10"))
    assert st['loss_latched'] is True
    conn.close()
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(),
        rx_schedule=_rx_ate(E),
        extra_argv=('--perfil-demo-96', '--max-minutes', '15'))
    assert len(buy_at) == 1, (buy_at, out)
    conn = _sq.connect(str(db), isolation_level=None)
    with _tx(conn):
        assert read_control(conn, ctx.control_session_id,
                            (E + 100) * 1000)['loss_latched'] is True
    conn.close()


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
