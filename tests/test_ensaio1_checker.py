"""Aceite do checker dedicado do ensaio 1 (scripts/check_ensaio1_live_demo.py).

t1c (Driver na revisao do t1b; decisão registrada, verificados na
fonte): cadeia ligada pelo MESMO ciclo com a cycle_id REAL da linha
dispatch_validated (producao: ancora no fechamento do candle de 60s
confirmado em E-60, reserva ANTES da borda em E-1,5s, dispatch em
E..E+5 — fixture derivada desse fluxo, nunca escrita a mao), TODAS as
ordens contadas, INCONCLUSIVO auditado (0 ordem/0 pendencia), modo DRY
(fluxo real ate o dispatch_validated, 0 ordens, reserva resolvida sem
compra), gate --audit-empty para relancamento, evidencia cruzada com o
banco (simbolo/direcao/decisao/sinal do P&L), stake EFETIVO (modulo
importado, sem override) e identidade amarrada ao despacho via
account_ref derivado do pin. Fixtures sinteticas; nada toca rede,
keyring ou Deriv.
"""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.agents.directional_contract import AGENT_IDS
from engine.storage.forex_operation_json import save_operation
from scripts.check_ensaio1_live_demo import (DRY_EVIDENCE_SCHEMA,
                                             PAPEIS_VOTANTES,
                                             _parse_cycle_id,
                                             account_ref_esperado,
                                             resolve_symbol,
                                             valida_dry_evidence,
                                             verifica_post, verifica_pre,
                                             verifica_stake_runner, main)

SCHEMA = Path(__file__).resolve().parents[1] / 'engine' / 'storage' / 'schema.sql'
BORDA = 8910000                     # multiplo de 900
# Timing de PRODUCAO (t1c): reserva em E-1,5s (epoch persistido antes da
# borda) e ancora no fechamento do candle de 60s confirmado em E-60.
EPOCH_SINAL = BORDA - 2
CYCLE_ID = 'R_100:%d:%d' % (BORDA - 60, BORDA)
PIN = 'VRTC123456'
SCOPE = account_ref_esperado(PIN) + ':synthetic_index:R_100'


class _SessaoOk:
    async def connect_and_verify(self):
        return dict(environment='demo', currency='USD', verified=True,
                    can_buy=False)

    async def balance(self):
        return dict(environment='demo', currency='USD', balance='10000.00',
                    can_buy=False, response_schema={})

    async def close(self):
        return None


class _SessaoFalha:
    async def connect_and_verify(self):
        from engine.data.deriv_demo_readonly import DemoReadOnlyError
        raise DemoReadOnlyError()

    async def close(self):
        return None


class _SessaoAmbienteErrado:
    async def connect_and_verify(self):
        return dict(environment='real', verified=True, can_buy=False)

    async def close(self):
        return None


@pytest.fixture
def runner_ok(tmp_path):
    alvo = tmp_path / 'runner.py'
    alvo.write_text('STAKE = 1\n', encoding='utf-8')
    return alvo


@pytest.mark.asyncio
async def test_pre_aborta_quando_login_id_sem_forma(runner_ok):
    # t1e (decisão registrada): a trava de prefixo saiu; o que resta e a
    # FORMA do identificador (a prova de demo e a resposta autenticada).
    ok, motivos = await verifica_pre('CR 123', runner_path=runner_ok,
                                     session_factory=_SessaoOk)
    assert not ok and 'login_id_invalido' in motivos


@pytest.mark.asyncio
async def test_pre_aceita_pin_vrw_com_sessao_demo_verificada(runner_ok):
    # t1e (decisão registrada): pin VRW (wallet demo nova) NAO aborta na
    # forma; a sessao verificada e a prova.
    ok, motivos = await verifica_pre('VRW987654', runner_path=runner_ok,
                                     session_factory=_SessaoOk)
    assert ok and motivos == []


@pytest.mark.asyncio
async def test_pre_aborta_quando_stake_diferente_de_1(tmp_path):
    ruim = tmp_path / 'runner.py'
    ruim.write_text('STAKE = 2\n', encoding='utf-8')
    ok, motivos = await verifica_pre(PIN, runner_path=ruim,
                                     session_factory=_SessaoOk)
    assert not ok and 'stake_diferente_de_1' in motivos


@pytest.mark.asyncio
async def test_pre_aborta_quando_ha_override_de_stake(tmp_path):
    ruim = tmp_path / 'runner.py'
    ruim.write_text("STAKE = 1\n# add_argument('--stake')\n", encoding='utf-8')
    ok, motivos = await verifica_pre(PIN, runner_path=ruim,
                                     session_factory=_SessaoOk)
    assert not ok and 'stake_diferente_de_1' in motivos


@pytest.mark.asyncio
async def test_pre_aborta_quando_sessao_nao_verifica(runner_ok):
    ok, motivos = await verifica_pre(PIN, runner_path=runner_ok,
                                     session_factory=_SessaoFalha)
    assert not ok and 'sessao_demo_nao_verificada' in motivos


@pytest.mark.asyncio
async def test_pre_aborta_quando_ambiente_nao_e_demo(runner_ok):
    ok, motivos = await verifica_pre(PIN, runner_path=runner_ok,
                                     session_factory=_SessaoAmbienteErrado)
    assert not ok and 'sessao_demo_nao_verificada' in motivos


@pytest.mark.asyncio
async def test_pre_libera_sessao_vrtc_stake_1(runner_ok):
    ok, motivos = await verifica_pre(PIN, runner_path=runner_ok,
                                     session_factory=_SessaoOk)
    assert ok and motivos == []


def test_stake_runner_exige_modulo_importavel(tmp_path):
    ruim = tmp_path / 'runner.py'
    ruim.write_text('STAKE = int("1")\n', encoding='utf-8')
    assert verifica_stake_runner(ruim)        # int("1") == 1 efetivo: ok
    ruim.write_text('STAKE = "1"\n', encoding='utf-8')
    assert not verifica_stake_runner(ruim)    # string nao e stake numerico
    ruim.write_text('def x(:\n', encoding='utf-8')
    assert not verifica_stake_runner(ruim)    # modulo quebrado: fail-closed


def _fixture_subida(tmp_path, *, conta='DEMO', stake=1.0, n_decisoes=1,
                    order_status='won', intent_state='settled',
                    lucro='0.95', papeis=None, news_reason=True,
                    ciclo_aprovado=True, espelho=True, resultado='win',
                    lucro_intent=None, contract_id=777001,
                    votes_cycle_id=CYCLE_ID, scope=SCOPE,
                    ev_extra=None, n_ordens=1, tem_dispatch=True,
                    disp_ciclo=CYCLE_ID, disp_atraso=0.5, dry=False,
                    controles_bloco=True, symbol='R_100'):
    if dry:
        lucro = None
        lucro_intent = None
    work = tmp_path / 'work'
    (work / 'evidence').mkdir(parents=True)
    db = tmp_path / 'run.sqlite'
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA.read_text(encoding='utf-8'))
    conn.executescript(
        'CREATE TABLE order_intents ('
        'idempotency_key TEXT PRIMARY KEY, scope TEXT NOT NULL,'
        ' decision_id INTEGER NOT NULL, proposal_id TEXT NOT NULL,'
        ' ask_price REAL NOT NULL, created_ms INTEGER NOT NULL,'
        " state TEXT NOT NULL CHECK (state IN ('intent','unknown',"
        " 'bought_unrecorded','bought','settled','resolved_no_buy')),"
        ' contract_id INTEGER, order_id INTEGER, settle_profit TEXT,'
        ' settle_status TEXT, settle_epoch INTEGER, settle_digest TEXT);'
        'CREATE TABLE forex_demo_terminal_outbox ('
        ' intent_key TEXT PRIMARY KEY, contract_id INTEGER NOT NULL UNIQUE,'
        ' settlement_digest TEXT NOT NULL, payload TEXT NOT NULL);')
    conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators) "
                 "VALUES(?,?,'r','{}')", (symbol, EPOCH_SINAL,))
    for i in range(n_decisoes):
        conn.execute(
            'INSERT INTO decisions(signal_id,direction,payout,duration_s,'
            "approved,stake,reasons,conta) VALUES(1,'CALL',1.75,900,1,?,'[]',?)",
            (stake, conta))
    for i in range(n_ordens):
        conn.execute(
            'INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,'
            'duration_s,status) VALUES(1,?,1.0,1000,900,?)',
            (contract_id + i, order_status))
    if dry:
        # Dry real: reserva resolvida SEM ordem (contract/order/P&L NULL).
        conn.execute(
            "INSERT INTO order_intents VALUES('k1',?,1,'p',1.0,1000000,?,"
            'NULL,NULL,NULL,NULL,NULL,NULL)',
            (scope, intent_state))
    else:
        conn.execute(
            "INSERT INTO order_intents VALUES('k1',?,1,'p',1.0,1000000,?,?,1,?,?,1,'d')",
            (scope, intent_state, contract_id,
             lucro_intent if lucro_intent is not None else lucro, resultado))
    conn.commit()
    conn.close()
    ev = dict(schema_version=1, conta=conta, symbol=symbol, direction='CALL',
              decision_numeric_id=1, environment='demo',
              profit_table={'transactions': [{'contract_id': contract_id}]},
              result=resultado, profit=lucro, contract_id=contract_id,
              drained_at_startup=False)
    if ev_extra:
        ev.update(ev_extra)
    if not dry:
        (work / 'evidence' / 'evidence-1.json').write_text(
            json.dumps(ev), encoding='utf-8')
    if espelho:
        save_operation(work / 'ops', dict(
            schema_version=1, operation_id='op:%d' % contract_id, conta=conta,
            symbol=symbol, direction='CALL', decided_at=1000,
            result=resultado, profit=float(lucro), confidence=None,
            provenance='demo_verified', code_hash='a' * 40),
            extra_symbols=(None if symbol != 'R_100'
                           else frozenset((symbol,))))
    # Export de votos no formato REAL (t1d, decisão registrada): os 9
    # votantes em 'votes' + Tokei/Atlas no bloco SEPARADO 'controles',
    # na mesma linha (mesma cycle_id).
    votos = {}
    for papel in (papeis if papeis is not None else PAPEIS_VOTANTES):
        if papel == 'analyst_news':
            votos[papel] = dict(
                direction=None, confidence=None, rationale=None, model='m',
                latency_s=0.1, status='unavailable',
                reason_code=('no_news_for_synthetic' if news_reason else None))
        else:
            votos[papel] = dict(direction='CALL', confidence=0.8,
                                rationale='r', model='m', latency_s=0.1,
                                status='available', reason_code='call')
    linha_votes = dict(cycle_id=votes_cycle_id,
                       ts='2026-11-22T00:00:00+00:00', votes=votos)
    if controles_bloco:
        linha_votes['controles'] = dict(
            entry_timer=dict(agent='entry_timer', role='guard',
                             enabled=True, calibrated=False,
                             block_new_entries=False, reason_code='clear'),
            analyst_context_score=dict(agent='analyst_context_score',
                                       role='confidence_modifier',
                                       enabled=True, calibrated=False,
                                       available=True, adjustment=-0.05,
                                       adjusted_confidence=0.75,
                                       reason='opposed'))
    (work / 'votes-2026-11-22.jsonl').write_text(
        json.dumps(linha_votes) + '\n', encoding='utf-8')
    # Cycle-log no formato REAL da producao (t1c): a linha aprovada da
    # reserva NAO tem cycle_id propria (vai no dispatch_validated); o
    # dispatch_validated leva a cycle_id real + atraso_s em [0,5].
    linhas = []
    if ciclo_aprovado:
        linhas.append(dict(approved=True,
                           signal=dict(id=1, epoch=EPOCH_SINAL),
                           cycle_id='%s:%d:%d' % (symbol, BORDA - 60, BORDA),
                           symbol=symbol,
                           direction='CALL'))
        if tem_dispatch:
            linhas.append(dict(approved=True, gate_reason='dispatch_validated',
                               cycle_id=disp_ciclo, atraso_s=disp_atraso,
                               symbol=symbol, direction='CALL'))
    else:
        linhas.append(dict(approved=False, gate_reason='no_quorum'))
    (work / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(l) for l in linhas) + '\n', encoding='utf-8')
    stdout = tmp_path / 'stdout.json'
    if dry:
        stdout.write_text(json.dumps(dict(status='dry_dispatch_validated',
                                          orders_sent=0, startup_drain={})),
                          encoding='utf-8')
    else:
        stdout.write_text(json.dumps(dict(status='settled', orders_sent=1,
                                          startup_drain={})),
                          encoding='utf-8')
    return work, db, stdout


def test_post_cadeia_completa_verde(tmp_path):
    work, db, out = _fixture_subida(tmp_path)
    status, motivos = verifica_post(work, db, out, pin=PIN)
    assert status == 'settled' and motivos == []


def test_post_sem_sinal_e_inconclusivo_auditado(tmp_path):
    work, db, out = _fixture_subida(tmp_path)
    # Sem sinal: banco sem decisao aprovada nem ordem.
    conn = sqlite3.connect(db)
    conn.execute('DELETE FROM decisions')
    conn.execute('DELETE FROM orders')
    conn.execute("UPDATE order_intents SET state='resolved_no_buy',"
                 ' contract_id=NULL')
    conn.commit()
    conn.close()
    (work / 'cycle-log.jsonl').write_text(
        json.dumps(dict(approved=False, gate_reason='no_quorum')) + '\n',
        encoding='utf-8')
    out.write_text(json.dumps(dict(status='no_signal_documented',
                                   orders_sent=0)), encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'inconclusive' and motivos == []


def test_post_inconclusivo_com_intent_pendente_reprova(tmp_path):
    work, db, out = _fixture_subida(tmp_path, intent_state='unknown')
    out.write_text(json.dumps(dict(status='no_signal_documented',
                                   orders_sent=0)), encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed'
    assert 'inconclusivo_com_intent_pendente' in motivos
    assert 'inconclusivo_com_decisao_aprovada' in motivos


def test_post_cycle_id_dos_votos_diferente_reprova(tmp_path):
    work, db, out = _fixture_subida(tmp_path,
                                    votes_cycle_id='R_100:999999:1000899')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'cycle_id_sem_votos' in motivos


def test_post_segunda_ordem_aberta_reprova(tmp_path):
    work, db, out = _fixture_subida(tmp_path, n_ordens=2)
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'ordens_diferente_de_1' in motivos


def test_post_metadados_da_evidencia_divergentes_reprova(tmp_path):
    work, db, out = _fixture_subida(tmp_path, ev_extra=dict(
        result='loss', decision_numeric_id=999, symbol='frxEURUSD',
        direction='PUT', profit_table={}))
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed'
    for m in ('evidencia_decisao_diverge', 'evidencia_direcao_diverge',
              'evidencia_simbolo_diverge', 'evidencia_sem_profit_table',
              'resultado_incoerente_com_pnl'):
        assert m in motivos, m


def test_post_conta_do_despacho_diverge_do_pin(tmp_path):
    work, db, out = _fixture_subida(
        tmp_path, scope=account_ref_esperado('VRTC999999')
        + ':synthetic_index:R_100')
    status, motivos = verifica_post(work, db, out, pin=PIN)
    assert status == 'failed' and 'conta_despacho_diverge_do_pin' in motivos


def test_post_dispatch_fora_da_janela_reprova(tmp_path):
    # atraso_s fora da janela de entrada E..E+5 reprova (t1c: o atraso
    # REAL da linha dispatch_validated e o que conta).
    work, db, out = _fixture_subida(tmp_path, disp_atraso=9)
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'dispatch_fora_da_janela_de_entrada' in motivos


def test_post_reprova_evidencia_conta_real(tmp_path):
    work, db, out = _fixture_subida(tmp_path, conta='REAL', espelho=False)
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed'
    assert 'evidencia_conta_nao_demo' in motivos
    assert 'decisao_conta_nao_demo' in motivos


def test_post_reprova_papel_faltando(tmp_path):
    work, db, out = _fixture_subida(
        tmp_path, papeis=[p for p in AGENT_IDS if p != 'risk_debate'])
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'papeis_faltando' in motivos


def test_post_reprova_abstencao_sem_reason_code(tmp_path):
    # t1d: abstencao = direction None exige confidence None + reason_code
    # na colecao ABSENCE (shape real do export); voto sem nenhum dos dois
    # reprova.
    work, db, out = _fixture_subida(tmp_path)
    alvo = work / 'votes-2026-11-22.jsonl'
    linha = json.loads(alvo.read_text(encoding='utf-8'))
    linha['votes']['synthesis'] = dict(direction=None, confidence=None,
                                       status='unavailable',
                                       reason_code=None)
    alvo.write_text(json.dumps(linha) + '\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'voto_sem_direcao_nem_abstencao' in motivos


def test_post_reprova_controles_ausentes(tmp_path):
    # Sem o bloco 'controles' (gate Tokei + modificador Atlas) na linha
    # do ciclo, os 11 papeis NAO estao cobertos (decisão registrada).
    work, db, out = _fixture_subida(tmp_path, controles_bloco=False)
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'papeis_faltando' in motivos


def test_post_reprova_gate_tokei_faltando(tmp_path):
    work, db, out = _fixture_subida(tmp_path)
    alvo = work / 'votes-2026-11-22.jsonl'
    linha = json.loads(alvo.read_text(encoding='utf-8'))
    del linha['controles']['entry_timer']
    alvo.write_text(json.dumps(linha) + '\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'papeis_faltando' in motivos


def test_post_reprova_gate_tokei_sem_reason(tmp_path):
    work, db, out = _fixture_subida(tmp_path)
    alvo = work / 'votes-2026-11-22.jsonl'
    linha = json.loads(alvo.read_text(encoding='utf-8'))
    linha['controles']['entry_timer']['reason_code'] = ''
    alvo.write_text(json.dumps(linha) + '\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'gate_tokei_sem_pass_ou_reason' in motivos


def test_post_reprova_modificador_atlas_faltando(tmp_path):
    work, db, out = _fixture_subida(tmp_path)
    alvo = work / 'votes-2026-11-22.jsonl'
    linha = json.loads(alvo.read_text(encoding='utf-8'))
    del linha['controles']['analyst_context_score']
    alvo.write_text(json.dumps(linha) + '\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'papeis_faltando' in motivos


def test_post_reprova_modificador_atlas_sem_valor(tmp_path):
    work, db, out = _fixture_subida(tmp_path)
    alvo = work / 'votes-2026-11-22.jsonl'
    linha = json.loads(alvo.read_text(encoding='utf-8'))
    linha['controles']['analyst_context_score'] = dict(
        agent='analyst_context_score', available=True)
    alvo.write_text(json.dumps(linha) + '\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'modificador_atlas_sem_valor' in motivos


def test_post_aceita_atlas_nao_aplicado_com_motivo(tmp_path):
    # t1e (registro:26 item 2): Atlas sem ajuste (0.0) com o motivo
    # exato documentado e registro VALIDO (valor aplicado = sem ajuste).
    work, db, out = _fixture_subida(tmp_path)
    alvo = work / 'votes-2026-11-22.jsonl'
    linha = json.loads(alvo.read_text(encoding='utf-8'))
    linha['controles']['analyst_context_score'] = dict(
        agent='analyst_context_score', role='confidence_modifier',
        enabled=True, calibrated=False, available=False,
        adjustment=0.0, adjusted_confidence=None,
        reason='usd_unavailable')
    alvo.write_text(json.dumps(linha) + '\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'settled', motivos


def test_post_reprova_atlas_ajuste_sem_confianca(tmp_path):
    # Ajuste real (!= 0) exige a confianca efetivamente usada.
    work, db, out = _fixture_subida(tmp_path)
    alvo = work / 'votes-2026-11-22.jsonl'
    linha = json.loads(alvo.read_text(encoding='utf-8'))
    linha['controles']['analyst_context_score'] = dict(
        agent='analyst_context_score', available=True,
        adjustment=-0.05, reason='opposed')
    alvo.write_text(json.dumps(linha) + '\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'modificador_atlas_sem_valor' in motivos


def test_post_reprova_atlas_sem_motivo(tmp_path):
    # Ajuste 0 SEM o motivo exato reprova (decisão registrada: o motivo
    # precisa ficar registrado).
    work, db, out = _fixture_subida(tmp_path)
    alvo = work / 'votes-2026-11-22.jsonl'
    linha = json.loads(alvo.read_text(encoding='utf-8'))
    linha['controles']['analyst_context_score'] = dict(
        agent='analyst_context_score', available=False, adjustment=0.0)
    alvo.write_text(json.dumps(linha) + '\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'modificador_atlas_sem_valor' in motivos


def test_post_reprova_abstencao_news_reason_errado(tmp_path):
    work, db, out = _fixture_subida(tmp_path)
    alvo = work / 'votes-2026-11-22.jsonl'
    linha = json.loads(alvo.read_text(encoding='utf-8'))
    linha['votes']['analyst_news']['reason_code'] = 'stale'
    alvo.write_text(json.dumps(linha) + '\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'abstencao_news_sem_reason_code' in motivos


def _reescreve_reason_news(work, valor):
    alvo = work / 'votes-2026-11-22.jsonl'
    linha = json.loads(alvo.read_text(encoding='utf-8'))
    linha['votes']['analyst_news']['reason_code'] = valor
    alvo.write_text(json.dumps(linha) + '\n', encoding='utf-8')


def test_dry_forex_abstencao_news_no_fresh_news_verde(tmp_path):
    # Driver 04:31 (DRY 04:30 reprovado injustamente): em Forex o
    # runtime (Fumi) abstem com no_fresh_news - legitimo, nao erro.
    # Mesmo cenario do DRY reprovado, agora pelo caminho corrigido.
    work, db, out = _fixture_forex(tmp_path, dry=True, n_ordens=0,
                                   intent_state='resolved_no_buy',
                                   espelho=False)
    _reescreve_reason_news(work, 'no_fresh_news')
    status, motivos = verifica_post(work, db, out, symbol='frxEURUSD',
                                    pin=PIN, dry=True)
    assert status == 'dry_ok' and motivos == []


def test_post_forex_abstencao_news_legitimos_verde(tmp_path):
    # Os demais reason_codes legitimos do runtime Forex (collect_timeout,
    # news_stale) tambem passam; o post completo segue settled.
    for razao in ('collect_timeout', 'news_stale'):
        work, db, out = _fixture_forex(tmp_path / razao)
        _reescreve_reason_news(work, razao)
        status, motivos = verifica_post(work, db, out,
                                        symbol='frxEURUSD', pin=PIN)
        assert status == 'settled' and motivos == [], (razao, motivos)


def test_post_forex_abstencao_news_reason_sintetico_reprova(tmp_path):
    # O reason do SINTETICO (no_news_for_synthetic) nao vaza p/ Forex:
    # nao e reason legitimo do runtime Forex, reprova pelo MESMO motivo.
    work, db, out = _fixture_forex(tmp_path)
    _reescreve_reason_news(work, 'no_news_for_synthetic')
    status, motivos = verifica_post(work, db, out, symbol='frxEURUSD',
                                    pin=PIN)
    assert status == 'failed' and 'abstencao_news_sem_reason_code' in motivos


def test_post_forex_abstencao_news_reason_ausente_reprova(tmp_path):
    # Forex sem reason_code nenhum segue reprovando (nada afrouxado).
    work, db, out = _fixture_forex(tmp_path)
    _reescreve_reason_news(work, None)
    status, motivos = verifica_post(work, db, out, symbol='frxEURUSD',
                                    pin=PIN)
    assert status == 'failed' and 'abstencao_news_sem_reason_code' in motivos


def test_post_reprova_stake_2(tmp_path):
    work, db, out = _fixture_subida(tmp_path, stake=2.0)
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'stake_decisao_diferente_de_1' in motivos


def test_post_reprova_duas_decisoes_aprovadas(tmp_path):
    work, db, out = _fixture_subida(tmp_path, n_decisoes=2)
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'decisoes_aprovadas_diferente_de_1' in motivos


def test_post_reprova_ordem_nao_terminal(tmp_path):
    work, db, out = _fixture_subida(tmp_path, order_status='open')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'ordem_nao_terminal' in motivos


def test_post_reprova_intent_nao_terminal(tmp_path):
    work, db, out = _fixture_subida(tmp_path, intent_state='unknown')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed'
    assert 'intent_nao_terminal' in motivos
    assert 'intent_settled_nao_casa_com_ordem' in motivos


def test_post_reprova_pnl_divergente(tmp_path):
    work, db, out = _fixture_subida(tmp_path, lucro_intent='0.50')
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'pnl_evidencia_diverge_da_intent' in motivos


def test_post_reprova_sem_espelho_ops(tmp_path):
    work, db, out = _fixture_subida(tmp_path, espelho=False)
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'espelho_ops_ausente' in motivos


def test_post_reprova_cycle_log_sem_aprovado(tmp_path):
    work, db, out = _fixture_subida(tmp_path, ciclo_aprovado=False)
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'cycle_log_sem_ciclo_aprovado' in motivos


def test_post_manual_review_do_runner(tmp_path):
    work, db, out = _fixture_subida(tmp_path)
    out.write_text(json.dumps(dict(status='manual_review_unknown',
                                   orders_sent=1)), encoding='utf-8')
    status, motivos = verifica_post(work, db, out)
    assert status == 'manual_review'


def test_cli_exige_um_modo():
    assert main([]) == 1


def test_controlador_ps1_bom_ascii_e_sem_variaveis_automaticas():
    alvo = (Path(__file__).resolve().parents[1] / 'ops' / 'host'
            / 'controlador-ensaio1-live-demo.ps1')
    bruto = alvo.read_bytes()
    assert bruto[:3] == b'\xef\xbb\xbf'
    texto = bruto.decode('utf-8-sig')
    assert all(ord(c) < 128 for c in texto)
    import re
    for var in ('Pid', 'Host', 'Error', 'Args', 'Input', 'Home', 'Matches'):
        assert not re.search(r'\$' + var + r'\s*[=,)]', texto), var
    assert '--pre' in texto and '--post' in texto


# --- t1b: controlador como camada fina sobre o supervisor de PRODUCAO ---

CONTROLADOR_PS1 = (Path(__file__).resolve().parents[1] / 'ops' / 'host'
                   / 'controlador-ensaio1-live-demo.ps1').read_text(
    encoding='utf-8-sig')
SUPERVISOR_PS1 = (Path(__file__).resolve().parents[1] / 'ops' / 'host'
                  / 'supervisor_producao.ps1').read_text(
    encoding='utf-8-sig')


def test_controlador_t1b_usa_o_supervisor_de_producao():
    # O controlador do ensaio E o supervisor de producao: dot-source do
    # MESMO script + Invoke-SupervisorProducao; nenhum lancador proprio.
    assert ". (Join-Path $PSScriptRoot 'supervisor_producao.ps1')" in CONTROLADOR_PS1
    assert 'Invoke-SupervisorProducao $cfg' in CONTROLADOR_PS1
    assert 'function Build-RunnerArgv' not in CONTROLADOR_PS1
    assert 'Start-Process' not in CONTROLADOR_PS1


def test_controlador_t1b_flags_de_producao_vem_do_supervisor():
    # As flags obrigatorias de producao (Driver no t1: llm, code-hash,
    # credenciais, caminhos) sao montadas SO pelo Build-RunnerArgv do
    # supervisor; o controlador nao as repete nem omite.
    for flag in ("'--aceite1-live-demo'", "'--code-hash'", "'--max-minutes'",
                 "'--db-path'", "'--work-root'", "'--service'",
                 "'--username'", "'--pin'", "'--llm-service'",
                 "'--llm-username'",
                 "'-X', 'utf8', '-I', '-B'"):
        assert flag in SUPERVISOR_PS1, flag


def test_controlador_t1b_runner_extra_args_igual_f7c_menos_persist_panel():
    # Teste de equivalencia de argv (decisão registrada): as flags do teste
    # sao EXATAMENTE o conjunto validado do f7c menos --persist-panel-db
    # (que saltaria a ordem). Reprova se faltar ou sobrar flag.
    import re
    # O comentario do cabecalho cita RunnerExtraArgs=@() (producao); a
    # lista do ensaio vive em $extrasEnsaio (t1c: o $cfg recebe por
    # etapa - dry/compra - a partir dela).
    blocos = [b for b in re.findall(r'\$extrasEnsaio=@\(([^)]*)\)', CONTROLADOR_PS1) if b.strip()]
    assert len(blocos) == 1, 'esperada UMA lista $extrasEnsaio nao vazia'
    extra = re.findall(r"'([^']*)'", blocos[0])
    esperado = ['--feed-reconnect', 'on', '--feed-tick-watchdog-s', '10',
                '--e4-memory-enabled', '--feed-tick-log',
                '--export-votes-jsonl', '--prompt-variant', 'anti_bias']
    assert extra == esperado
    assert '--persist-panel-db' not in extra
    # Fora da lista, a flag so pode aparecer em COMENTARIO (documentacao
    # da exclusao); nunca em codigo executavel.
    for linha in CONTROLADOR_PS1.splitlines():
        codigo = linha.split('#', 1)[0]
        assert '--persist-panel-db' not in codigo, linha


def test_controlador_t1b_teto_de_tempo_com_stop_gracioso():
    # Janelas seguidas COM teto (decisão registrada): deadline padrao 2h,
    # STOP gracioso; sem sinal o desfecho e INCONCLUSIVO, nunca forcado.
    assert '[int]$DeadlineSeconds=7200' in CONTROLADOR_PS1
    assert 'deadline_stop' in CONTROLADOR_PS1
    assert "'STOP'" in CONTROLADOR_PS1
    assert 'ENSAIO1_INCONCLUSIVO' in CONTROLADOR_PS1


def test_controlador_t1b_manual_review_para_sem_repetir():
    # BUY incerto: STOP imediato + REVISAO; o ensaio NUNCA relanca apos
    # manual_review (o STOP do hook antecede o relancamento).
    assert 'manual_review' in CONTROLADOR_PS1
    assert 'ENSAIO1_REVISAO_MANUAL' in CONTROLADOR_PS1


def test_controlador_t1b_ausencia_de_processo_exigida():
    # Revisao do Driver no t1: ausencia so registrada NAO basta.
    assert 'AUSENCIA_NAO_CONFIRMADA' in CONTROLADOR_PS1
    assert 'Assert-NoRunner' in CONTROLADOR_PS1
    assert 'EXCLUSIVIDADE_VIOLADA' in CONTROLADOR_PS1


def test_controlador_t1b_nonadmin_codehash_e_credenciais_env():
    assert "throw 'NONADMIN_REQUIRED'" in CONTROLADOR_PS1
    assert "if($CodeHash -notmatch '^[0-9a-f]{40}$'){throw 'CONFIG_INVALID:CodeHash'}" in CONTROLADOR_PS1
    for v in ('ODT_CFG_SERVICE', 'ODT_CFG_USERNAME', 'ODT_CFG_PIN',
              'ODT_CFG_LLM_SERVICE', 'ODT_CFG_LLM_USERNAME'):
        assert v in CONTROLADOR_PS1, v


# ---------------- t1c: cycle_id REAL, dry, gate e argv efetivo ----------------


def test_post_cycle_id_deslocado_na_grade_de_60s_reprova(tmp_path):
    # t1c (decisão registrada): ancora deslocada REPROVA; a real APROVA.
    for i, ciclo_ruim in enumerate((
            'R_100:%d:%d' % (BORDA - 120, BORDA),   # fora do ultimo minuto
            'R_100:%d:%d' % (BORDA - 61, BORDA),    # nao e fechamento de 60s
            'R_100:%d:%d' % (BORDA - 900, BORDA),   # grade de 900s (bug t1b)
            'R_100:%d:%d' % (BORDA, BORDA))):       # ancora na propria borda
        work, db, out = _fixture_subida(tmp_path / str(i),
                                        disp_ciclo=ciclo_ruim)
        status, motivos = verifica_post(work, db, out, pin=PIN)
        assert status == 'failed', ciclo_ruim
        assert 'cycle_id_invalido' in motivos, ciclo_ruim
    work, db, out = _fixture_subida(tmp_path / 'real')
    status, motivos = verifica_post(work, db, out, pin=PIN)
    assert status == 'settled' and 'cycle_id_invalido' not in motivos


def test_parse_cycle_id_ancora_forex_universo_completo():
    # Bug 7: universo forex completo ancora a cycle_id em E-120
    # (candle alvo de 120s); legado forex segue E-60. Outras ancoras
    # e o sintetico em E-120 seguem rejeitados.
    assert _parse_cycle_id('frxEURJPY:%d:%d' % (BORDA - 120, BORDA),
                           'frxEURJPY') == (BORDA - 120, BORDA)
    assert _parse_cycle_id('frxEURJPY:%d:%d' % (BORDA - 60, BORDA),
                           'frxEURJPY') == (BORDA - 60, BORDA)
    for ruim in (BORDA - 180, BORDA - 61, BORDA - 900, BORDA):
        assert _parse_cycle_id('frxEURJPY:%d:%d' % (ruim, BORDA),
                               'frxEURJPY') is None
    assert _parse_cycle_id('R_100:%d:%d' % (BORDA - 120, BORDA),
                           'R_100') is None


def test_dry_verde(tmp_path):
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'dry_ok' and motivos == []


def _add_par_aprovado(db, work, *, symbol='frxEURUSD', com_coleta=True,
                      stake=1.0, reasons='[]'):
    """Segundo par aprovado no dry (layout v22x37zz28t: a borda vota
    TODOS os pares da fila, decisão registrada 13:31:22)."""
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators) "
                 "VALUES(?,?,'r','{}')", (symbol, EPOCH_SINAL,))
    sid = conn.execute('SELECT max(id) FROM signals').fetchone()[0]
    conn.execute(
        'INSERT INTO decisions(signal_id,direction,payout,duration_s,'
        "approved,stake,reasons,conta) VALUES(?,'CALL',1.75,900,1,?,"
        "?,'DEMO')", (sid, stake, reasons))
    conn.commit()
    conn.close()
    if com_coleta:
        with open(work / 'cycle-log.jsonl', 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(dict(
                gate_reason='collect_window', symbol=symbol,
                cycle_id='%s:%d:%d' % (symbol, BORDA - 60, BORDA))) + '\n')
    return sid


def _add_coleta(work, symbol):
    with open(work / 'cycle-log.jsonl', 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(dict(
            gate_reason='collect_window', symbol=symbol,
            cycle_id='%s:%d:%d' % (symbol, BORDA - 60, BORDA))) + '\n')


def test_dry_duas_aprovadas_mesmo_par_reprova(tmp_path):
    # Negativo (decisão registrada 13:31:22): 2 aprovadas no MESMO par.
    work, db, out = _fixture_subida(tmp_path, dry=True, n_decisoes=2,
                                    n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'par_repetido_aprovado' in motivos


def test_dry_par_aprovado_fora_da_fila_reprova(tmp_path):
    # Negativo (decisão registrada 13:31:22): par aprovado FORA da fila
    # coletada na borda (collect_window so do R_100).
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False)
    _add_coleta(work, 'R_100')
    _add_par_aprovado(db, work, com_coleta=False)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'par_aprovado_fora_da_fila' in motivos


def test_dry_sombra_com_stake_reprova(tmp_path):
    # Negativo (decisão registrada 13:36:21): sombra 3B so sai da conta
    # se stake==0 E sem intent/contrato ligado; com stake>0 fica na
    # conta E reprova com 'sombra_com_ordem'.
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False)
    _add_par_aprovado(db, work, com_coleta=False,
                      reasons='["sombra_3b_perna_repetida"]')
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'sombra_com_ordem' in motivos


def test_dry_ciclo_aprovado_sem_votos_reprova(tmp_path):
    # Negativo (decisão registrada 13:31:22): par da fila aprovado cuja
    # coleta NAO tem linha de votos no export.
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False)
    _add_par_aprovado(db, work)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'cycle_id_sem_votos' in motivos


def test_dry_com_ordem_reprova(tmp_path):
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=1,
                                    intent_state='resolved_no_buy',
                                    espelho=False)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'dry_com_ordem' in motivos


def test_dry_sem_dispatch_validated_reprova(tmp_path):
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False, tem_dispatch=False)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'dispatch_validated_ausente' in motivos


def test_dry_intent_nao_resolvida_reprova(tmp_path):
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=0,
                                    intent_state='unknown', espelho=False)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'dry_intent_nao_resolvida' in motivos


def test_dry_com_evidencia_de_ordem_reprova(tmp_path):
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False)
    (work / 'evidence' / 'evidence-9.json').write_text('{}',
                                                       encoding='utf-8')
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'dry_com_evidencia_de_ordem' in motivos


def test_dry_com_orders_sent_reprova(tmp_path):
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False)
    out.write_text(json.dumps(dict(status='dry_dispatch_validated',
                                   orders_sent=1)), encoding='utf-8')
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'dry_com_orders_sent' in motivos


def test_audit_empty_limpo_e_sujo(tmp_path):
    # Gate de relancamento (t1c): janela SEM SINAL tem banco vazio.
    work, db, out = _fixture_subida(tmp_path / 'limpo', dry=True,
                                    n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False)
    conn = sqlite3.connect(db)
    conn.execute('DELETE FROM decisions')
    conn.execute('DELETE FROM order_intents')
    conn.commit()
    conn.close()
    assert main(['--audit-empty', '--db-path', str(db)]) == 0
    # Banco com ordem/intent (BUY): NUNCA relancar.
    work2, db2, out2 = _fixture_subida(tmp_path / 'sujo')
    assert main(['--audit-empty', '--db-path', str(db2)]) == 1


def test_runner_dry_dispatch_nunca_compra():
    # Guard estrutural (t1c): no modo --dry-dispatch o kernel.dispatch_once
    # e INALCANCAVEL (o desvio resolve a reserva e sai ANTES), orders_sent
    # so vira 1 depois de dispatch_once, e a flag e opt-in (default OFF).
    alvo = (Path(__file__).resolve().parents[1] / 'scripts'
            / 'aceite_1_live_demo.py')
    src = alvo.read_text(encoding='utf-8')
    i_flag = src.index("add_argument('--dry-dispatch'")
    assert 'store_true' in src[i_flag:i_flag + 160]
    i_guard = src.index("getattr(args, 'dry_dispatch', False)")
    i_disp = src.index('kernel.dispatch_once()')
    assert i_guard < i_disp
    trecho = src[i_guard:i_disp]
    # a saida do desvio e um `return 'stop_borda'` (antes era `break`); qualquer
    # uma das duas sai ANTES de kernel.dispatch_once, mas exige uma saida explicita.
    assert 'persist_demo_dry_no_buy(' in trecho
    bloco = trecho[:trecho.index('evidence_dir = ')]  # o bloco do desvio, ate a 1a linha depois dele
    assert 'persist_demo_dry_no_buy(' in bloco and "return 'stop_borda'" in bloco
    assert "outcome = 'dry_dispatch_validated'" in trecho
    assert 'orders_sent = 1' not in trecho
    assert "'dry_dispatch_validated': 0" in src


def test_controlador_t1c_gate_dry_e_teto():
    alvo = (Path(__file__).resolve().parents[1] / 'ops' / 'host'
            / 'controlador-ensaio1-live-demo.ps1')
    texto = alvo.read_bytes().decode('utf-8-sig')
    # Gate de relancamento LIGADO (nunca null): status exato no_signal +
    # audit-empty + pre novo, nessa ordem.
    assert 'OnBeforeRelaunch={param($ctx)Gate-AntesDeRelancar $ctx}' in texto
    i_gate = texto.index('function Gate-AntesDeRelancar')
    i_status = texto.index("if($status -ne 'no_signal_documented')", i_gate)
    i_audit = texto.index('--audit-empty', i_gate)
    i_pre = texto.index('--pre --service', i_gate)
    assert i_gate < i_status < i_audit < i_pre
    # Teto por etapa: visto dispatch_validated, deadline NUNCA escreve STOP.
    assert 'DispatchVisto' in texto
    assert '-and -not $script:DispatchVisto)' in texto
    assert 'DryDeadlineSeconds' in texto
    # DRY antes do BUY; o dry leva --dry-dispatch por cima dos extras.
    assert "$extrasDry=@($extrasEnsaio)+@('--dry-dispatch')" in texto
    i_cfg_dry = texto.index('$cfg.RunnerExtraArgs=$extrasDry')
    i_cfg_buy = texto.index('$cfg.RunnerExtraArgs=$extrasEnsaio')
    assert i_cfg_dry < i_cfg_buy
    # MaxAttempts baixo: o gate e o controle real.
    assert 'MaxAttempts=24' in texto
    # rc 3 do supervisor (gate/alerta) vira REVISAO MANUAL nas duas etapas.
    assert '$rcDry -eq 3' in texto and '$rc -eq 3' in texto
    assert '--post --dry' in texto


EXTRAS_F7C = ['--feed-reconnect', 'on', '--feed-tick-watchdog-s', '10',
              '--e4-memory-enabled', '--feed-tick-log',
              '--export-votes-jsonl', '--prompt-variant', 'anti_bias']


def _tokens_ps_array(bloco):
    import re
    toks = []
    for raw in bloco.replace('\n', ' ').split(','):
        t = raw.strip()
        if not t:
            continue
        m = re.fullmatch(r"'([^']*)'", t)
        toks.append(m.group(1) if m else '<' + t + '>')
    return toks


def test_argv_efetivo_producao_mais_extras_exatos():
    # t1c : comparar o argv EFETIVO por avaliacao estrutural do
    # bloco REAL do Build-RunnerArgv (modo producao vs modo ensaio), nao
    # por busca textual de flags. Sem pwsh no ambiente dev: no host o
    # Driver pode executar o Build-RunnerArgv real via dot-source.
    repo = Path(__file__).resolve().parents[1]
    sup = (repo / 'ops' / 'host' / 'supervisor_producao.ps1'
           ).read_bytes().decode('utf-8-sig')
    i = sup.index('$argv = @(')
    j = sup.index('\n  )', i)
    base = _tokens_ps_array(sup[i + len('$argv = @('):j])
    esperado_base = ['-X', 'utf8', '-I', '-B', '<$Cfg.StreamWrapper>',
                     '--log', '<$Att.Log>', '--', '<$Runner>',
                     '--aceite1-live-demo', '--code-hash', '<$Cfg.CodeHash>',
                     '--max-minutes', '<"$($Cfg.MaxMinutes)">', '--db-path',
                     '<$Trial.DbPath>', '--work-root', '<$Trial.WorkRoot>',
                     '--service', '<$Cfg.Service>', '--username',
                     '<$Cfg.Username>', '--pin', '<$Cfg.PinPlain>',
                     '--llm-service', '<$Cfg.LlmService>', '--llm-username',
                     '<$Cfg.LlmUsername>']
    assert base == esperado_base
    # Ordem estrutural real: bloco base -> ramo synthetic (sem Symbols no
    # controlador) -> RunnerExtraArgs -> (FeedReconnectMaxTotalS ausente).
    assert '--synthetic-r100' not in sup
    producao = base
    ctl = (repo / 'ops' / 'host' / 'controlador-ensaio1-live-demo.ps1'
           ).read_bytes().decode('utf-8-sig')
    k = ctl.index('$extrasEnsaio=@(')
    extras = _tokens_ps_array(
        ctl[k + len('$extrasEnsaio=@('):ctl.index(')', k)])
    assert extras == EXTRAS_F7C
    compra = producao + extras
    dry = producao + extras + ['--dry-dispatch']
    # Teste = producao + extras exatos (prefixo identico, nada a menos).
    assert compra[:len(producao)] == producao
    assert dry[:len(compra)] == compra
    assert 'FeedReconnectMaxTotalS' not in ctl
    # Toda flag do argv efetivo existe no argparse REAL do runner.
    import re as _re
    src_runner = (repo / 'scripts' / 'aceite_1_live_demo.py'
                  ).read_text(encoding='utf-8')
    flags = set(_re.findall(r"add_argument\('(--[a-z0-9-]+)'", src_runner))
    i_runner = compra.index('<$Runner>')
    for tok in compra[i_runner + 1:] + ['--dry-dispatch']:
        if tok.startswith('--'):
            assert tok in flags, tok


# ---------------- t1d: evidencia dry verificavel  ----------------

import hashlib as _hashlib_t1d
from scripts.check_ensaio1_live_demo import (emite_dry_evidence,
                                             valida_dry_evidence)

CODE_HASH_T1D = 'b' * 40


def _fixture_dry_evidence(tmp_path, **over):
    zip_path = tmp_path / 'ensaio1-evidencia.zip'
    zip_path.write_bytes(b'zip-conteudo-dry')
    man = dict(schema='ensaio1-dry-evidence/v1', status='dry_ok',
               checker_rc=0, code_hash=CODE_HASH_T1D,
               account_ref=account_ref_esperado(PIN), trial_id='trial_dry_1',
               zip_name='ensaio1-evidencia.zip',
               zip_sha256=_hashlib_t1d.sha256(
                   b'zip-conteudo-dry').hexdigest(),
               created=1)
    man.update(over)
    ev = tmp_path / 'ensaio1-dry-evidence.json'
    ev.write_text(json.dumps(man), encoding='utf-8')
    return ev, zip_path


def _zip_de_trial(trial_dir, zip_path, sep='/'):
    import zipfile as _zf
    with _zf.ZipFile(str(zip_path), 'w') as z:
        for p in sorted(trial_dir.rglob('*')):
            if p.is_file():
                arc = p.relative_to(trial_dir.parent).as_posix()
                z.write(str(p), arc.replace('/', sep) if sep != '/' else arc)


def _trial_zip_real(tmp_path, trial_id='trial_dry_1'):
    # t1e (Driver item 1): trial dry REAL zipeado; a validacao
    # reexecuta o post-dry nos artefatos extraidos.
    trial = tmp_path / trial_id
    trial.mkdir()
    _fixture_subida(trial, dry=True, n_ordens=0,
                    intent_state='resolved_no_buy', espelho=False)
    zip_path = tmp_path / (trial_id + '.zip')
    _zip_de_trial(trial, zip_path)
    return trial, zip_path


def test_dry_evidence_roundtrip_verde(tmp_path):
    # EMENDA t1e (registro:26 item 1): roundtrip exige trial real
    # no zip, porque a validacao REEXECUTA o post-dry nos artefatos.
    trial, zip_path = _trial_zip_real(tmp_path)
    ev = tmp_path / 'ensaio1-dry-evidence.json'
    status, motivos = emite_dry_evidence(
        str(ev), pin=PIN, code_hash=CODE_HASH_T1D, trial_id='trial_dry_1',
        zip_path=str(zip_path), stdout_rel='stdout.json', symbol='R_100')
    assert status == 'dry_evidence_emitida' and motivos == []
    status, motivos = valida_dry_evidence(ev, pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'dry_evidence_ok' and motivos == []


def _trial_sem_sinal_zip(tmp_path, votos=11):
    trial = tmp_path / 'trial_sem_sinal'
    trial.mkdir()
    work, db, out = _fixture_subida(
        trial, dry=True, n_ordens=0, intent_state='resolved_no_buy',
        espelho=False)
    conn = sqlite3.connect(db)
    conn.execute('DELETE FROM decisions')
    conn.execute('DELETE FROM order_intents')
    for i in range(votos):
        conn.execute(
            "INSERT INTO votes(signal_id,agent_name,approve,confidence,"
            "rationale) VALUES(1,?,0,0.5,'sem quorum')", ('agente%d' % i,))
    conn.commit(); conn.close()
    out.write_text(json.dumps(dict(status='no_signal_documented',
                                   orders_sent=0)), encoding='utf-8')
    zip_path = tmp_path / 'trial_sem_sinal.zip'
    _zip_de_trial(trial, zip_path)
    return trial, db, zip_path


def test_dry_evidence_sem_sinal_com_votos_roundtrip(tmp_path):
    trial, db, zip_path = _trial_sem_sinal_zip(tmp_path)
    ev = tmp_path / 'ensaio1-dry-evidence.json'
    status, motivos = emite_dry_evidence(
        str(ev), pin=PIN, code_hash=CODE_HASH_T1D,
        trial_id='trial_sem_sinal', zip_path=str(zip_path),
        stdout_rel='stdout.json', symbol='R_100',
        resultado_trial='no_signal_documented', db_path=str(db))
    assert status == 'dry_evidence_emitida' and motivos == []
    man = json.loads(ev.read_text(encoding='utf-8'))
    assert man['status'] == 'dry_no_signal_ok'
    assert man['checker_rc'] == 2 and man['votos_gravados'] == 11
    status, motivos = valida_dry_evidence(
        ev, pin=PIN, code_hash=CODE_HASH_T1D)
    assert status == 'dry_evidence_ok' and motivos == []


def test_dry_evidence_sem_sinal_sem_votos_reprova(tmp_path):
    trial, db, zip_path = _trial_sem_sinal_zip(tmp_path, votos=0)
    ev = tmp_path / 'ensaio1-dry-evidence.json'
    status, motivos = emite_dry_evidence(
        str(ev), pin=PIN, code_hash=CODE_HASH_T1D,
        trial_id='trial_sem_sinal', zip_path=str(zip_path),
        stdout_rel='stdout.json', symbol='R_100',
        resultado_trial='no_signal_documented', db_path=str(db))
    assert status == 'failed'
    assert 'sem_sinal_sem_votos_gravados' in motivos
    assert not ev.exists()


def test_dry_evidence_ausente_reprova(tmp_path):
    status, motivos = valida_dry_evidence(tmp_path / 'nada.json', pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed' and motivos == ['evidencia_ausente']


def test_dry_evidence_outro_commit_reprova(tmp_path):
    ev, _ = _fixture_dry_evidence(tmp_path)
    status, motivos = valida_dry_evidence(ev, pin=PIN, code_hash='c' * 40)
    assert status == 'failed' and 'evidencia_de_outro_commit' in motivos


def test_dry_evidence_outro_pin_reprova(tmp_path):
    ev, _ = _fixture_dry_evidence(tmp_path)
    status, motivos = valida_dry_evidence(ev, pin='VRTC999999',
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed' and 'evidencia_de_outro_pin' in motivos


def test_dry_evidence_dry_ok_falso_reprova(tmp_path):
    ev, _ = _fixture_dry_evidence(tmp_path, status='failed')
    status, motivos = valida_dry_evidence(ev, pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed' and 'dry_ok_falso' in motivos


def test_dry_evidence_adulterada_reprova(tmp_path):
    ev, zip_path = _fixture_dry_evidence(tmp_path)
    zip_path.write_bytes(b'zip-adulterado')
    status, motivos = valida_dry_evidence(ev, pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed' and 'evidencia_adulterada' in motivos


def test_dry_evidence_emite_e_valida(tmp_path):
    # EMENDA t1e (Driver item 1): emissao agora exige stdout_rel e o
    # zip precisa conter o trial real para a reexecucao passar.
    trial, zip_path = _trial_zip_real(tmp_path, trial_id='trial_1')
    out = tmp_path / 'ensaio1-dry-evidence.json'
    status, motivos = emite_dry_evidence(
        str(out), pin=PIN, code_hash=CODE_HASH_T1D, trial_id='trial_1',
        zip_path=str(zip_path), stdout_rel='stdout.json', symbol='R_100')
    assert status == 'dry_evidence_emitida' and motivos == []
    status, motivos = valida_dry_evidence(str(out), pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'dry_evidence_ok'
    # pin NUNCA no manifesto
    assert PIN not in out.read_text(encoding='utf-8')


def test_dry_evidence_sem_stdout_rel_reprova(tmp_path):
    # Manifesto antigo (t1d): sem stdout_rel a reexecucao nao amarra o
    # log do trial, entao reprova (o DRY roda de novo no commit t1e).
    ev, _ = _fixture_dry_evidence(tmp_path)
    status, motivos = valida_dry_evidence(ev, pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed' and 'evidencia_sem_stdout_rel' in motivos


def test_dry_evidence_zip_invalido_reprova(tmp_path):
    # Arquivo com nome .zip mas conteudo que NAO e zip.
    zip_path = tmp_path / 'ensaio1-evidencia.zip'
    zip_path.write_bytes(b'isto-nao-e-zip')
    out = tmp_path / 'ensaio1-dry-evidence.json'
    status, motivos = emite_dry_evidence(
        str(out), pin=PIN, code_hash=CODE_HASH_T1D, trial_id='trial_1',
        zip_path=str(zip_path), stdout_rel='stdout.json')
    assert status == 'dry_evidence_emitida'
    status, motivos = valida_dry_evidence(str(out), pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed' and 'evidencia_zip_invalido' in motivos


def test_dry_evidence_trial_ausente_reprova(tmp_path):
    # Zip valido, mas sem o diretorio do trial declarado.
    outro = tmp_path / 'outro'
    outro.mkdir()
    (outro / 'x.txt').write_text('x', encoding='utf-8')
    zip_path = tmp_path / 'z.zip'
    _zip_de_trial(outro, zip_path)
    out = tmp_path / 'ev.json'
    status, _ = emite_dry_evidence(
        str(out), pin=PIN, code_hash=CODE_HASH_T1D, trial_id='trial_dry_1',
        zip_path=str(zip_path), stdout_rel='stdout.json')
    assert status == 'dry_evidence_emitida'
    status, motivos = valida_dry_evidence(str(out), pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed' and 'evidencia_trial_ausente' in motivos


def test_dry_evidence_zip_formato_windows_aceito(tmp_path):
    # t1f (Driver 03:55): Compress-Archive grava separador '\\'; a
    # evidencia gerada pelo PROPRIO controlador precisa ser aceita.
    trial = tmp_path / 'trial_dry_1'
    trial.mkdir()
    _fixture_subida(trial, dry=True, n_ordens=0,
                    intent_state='resolved_no_buy', espelho=False)
    zip_path = tmp_path / 'win.zip'
    _zip_de_trial(trial, zip_path, sep='\\')
    out = tmp_path / 'ev.json'
    status, motivos = emite_dry_evidence(
        str(out), pin=PIN, code_hash=CODE_HASH_T1D, trial_id='trial_dry_1',
        zip_path=str(zip_path), stdout_rel='stdout.json', symbol='R_100')
    assert status == 'dry_evidence_emitida', motivos
    status, motivos = valida_dry_evidence(str(out), pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'dry_evidence_ok', motivos


@pytest.mark.parametrize('entrada', ['trial_dry_1\\..\\evil.txt',
                                     'trial_dry_1/../evil.txt',
                                     'C:\\evil.txt',
                                     '\\\\unc\\share\\x.txt',
                                     '/abs.txt'])
def test_dry_evidence_zip_caminho_invalido_reprova(tmp_path, entrada):
    # t1f (Driver 03:55): traversal/absoluto/drive/UNC seguem rejeitados
    # mesmo com separador '\\' (normalizado antes dos guards).
    import zipfile as _zf
    zip_path = tmp_path / 'z.zip'
    with _zf.ZipFile(str(zip_path), 'w') as z:
        z.writestr(entrada, 'x')
    out = tmp_path / 'ev.json'
    status, _ = emite_dry_evidence(
        str(out), pin=PIN, code_hash=CODE_HASH_T1D, trial_id='trial_dry_1',
        zip_path=str(zip_path), stdout_rel='stdout.json')
    assert status == 'dry_evidence_emitida'
    status, motivos = valida_dry_evidence(str(out), pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed' and 'evidencia_zip_caminho' in motivos


def test_dry_evidence_fixture_nativa_compress_archive(tmp_path):
    # t1f : fixture NATIVA do Compress-Archive PS5.1 do host
    # (sha256 6fb79f44ce70c720eadf164c44d777758ed4396a7ed91d7fc9c28b13
    # cf07a94b). A entrada com separador invertido passa o guard e e
    # extraida pelo nome normalizado; a falha semantica (sem artefatos
    # dry) vem DEPOIS, provando que o zip foi aceito e lido.
    import shutil as _sh
    import zipfile as _zf
    src = (Path(__file__).resolve().parent / 'fixtures'
           / 'fixture-compress-archive-windows-ps51.zip')
    zip_path = tmp_path / 'nativa.zip'
    _sh.copyfile(str(src), str(zip_path))
    with _zf.ZipFile(str(zip_path)) as z:
        # tripwire: a fixture continua sendo o formato Windows
        assert any('\\' in i.filename for i in z.infolist())
    out = tmp_path / 'ev.json'
    status, motivos = emite_dry_evidence(
        str(out), pin=PIN, code_hash=CODE_HASH_T1D, trial_id='trial',
        zip_path=str(zip_path), stdout_rel='stdout.json')
    assert status == 'dry_evidence_emitida', motivos
    status, motivos = valida_dry_evidence(str(out), pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed'
    assert 'evidencia_zip_caminho' not in motivos
    assert any(m.startswith('evidencia_reexecucao') for m in motivos)


def test_dry_evidence_zip_duplicata_reprova(tmp_path):
    # t1f (Driver 03:56): entradas que NORMALIZAM para o mesmo caminho
    # sao rejeitadas (zip-slip via duplicata).
    import zipfile as _zf
    zip_path = tmp_path / 'z.zip'
    with _zf.ZipFile(str(zip_path), 'w') as z:
        z.writestr('trial_dry_1/work/a.txt', 'x')
        z.writestr('trial_dry_1\\work\\a.txt', 'y')
    out = tmp_path / 'ev.json'
    status, _ = emite_dry_evidence(
        str(out), pin=PIN, code_hash=CODE_HASH_T1D, trial_id='trial_dry_1',
        zip_path=str(zip_path), stdout_rel='stdout.json')
    assert status == 'dry_evidence_emitida'
    status, motivos = valida_dry_evidence(str(out), pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed' and 'evidencia_zip_duplicata' in motivos


def test_zip_evidencia_posix_roundtrip(tmp_path):
    # t1f (decisão registrada): o controlador gera o ZIP pelo Python de
    # producao - entradas SEMPRE POSIX e aceitas pela validacao.
    import subprocess as _sp
    import sys as _sys
    import zipfile as _zf
    trial = tmp_path / 'trial_dry_1'
    trial.mkdir()
    _fixture_subida(trial, dry=True, n_ordens=0,
                    intent_state='resolved_no_buy', espelho=False)
    extra = tmp_path / 'diag.json'
    extra.write_text('{}', encoding='utf-8')
    zip_path = tmp_path / 'evidencia.zip'
    script = (Path(__file__).resolve().parent.parent / 'ops' / 'host'
              / 'zip_evidencia.py')
    rc = _sp.call([_sys.executable, str(script), str(zip_path),
                   str(extra), str(trial)])
    assert rc == 0
    with _zf.ZipFile(str(zip_path)) as z:
        nomes = z.namelist()
    assert nomes and all('\\' not in n for n in nomes)
    assert 'diag.json' in nomes
    assert 'trial_dry_1/stdout.json' in nomes
    out = tmp_path / 'ev.json'
    status, motivos = emite_dry_evidence(
        str(out), pin=PIN, code_hash=CODE_HASH_T1D, trial_id='trial_dry_1',
        zip_path=str(zip_path), stdout_rel='stdout.json', symbol='R_100')
    assert status == 'dry_evidence_emitida', motivos
    status, motivos = valida_dry_evidence(str(out), pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'dry_evidence_ok', motivos


def test_dry_evidence_artefato_adulterado_reprova(tmp_path):
    # Zip integro (sha confere) mas com artefato adulterado: a
    # REEXECUCAO do post-dry reprova.
    trial = tmp_path / 'trial_dry_1'
    trial.mkdir()
    _fixture_subida(trial, dry=True, n_ordens=0,
                    intent_state='resolved_no_buy', espelho=False)
    (trial / 'run.sqlite').write_bytes(b'nao-e-sqlite')
    zip_path = tmp_path / 'trial_dry_1.zip'
    _zip_de_trial(trial, zip_path)
    out = tmp_path / 'ev.json'
    status, _ = emite_dry_evidence(
        str(out), pin=PIN, code_hash=CODE_HASH_T1D, trial_id='trial_dry_1',
        zip_path=str(zip_path), stdout_rel='stdout.json')
    assert status == 'dry_evidence_emitida'
    status, motivos = valida_dry_evidence(str(out), pin=PIN,
                                          code_hash=CODE_HASH_T1D)
    assert status == 'failed'
    assert any(m.startswith('evidencia_reexecucao') for m in motivos)


def test_dry_evidence_cli_modos(tmp_path):
    trial, zip_path = _trial_zip_real(tmp_path, trial_id='t1')
    out = tmp_path / 'm.json'
    assert main(['--emite-dry-evidence', '--pin', PIN, '--code-hash',
                 CODE_HASH_T1D, '--trial-id', 't1', '--zip-path',
                 str(zip_path), '--stdout-rel', 'stdout.json', '--out',
                 str(out)]) == 0
    assert main(['--valida-dry-evidence', '--evidence', str(out), '--pin',
                 PIN, '--code-hash', CODE_HASH_T1D]) == 0
    assert main(['--pre', '--valida-dry-evidence']) == 1


def test_controlador_t1d_etapa_obrigatoria_sem_fluxo_automatico():
    texto = CONTROLADOR_PS1
    # -Etapa OBRIGATORIA com ValidateSet (alias -Stage); sem ela, recusa.
    assert ("[Parameter(Mandatory=$true)][Alias('Stage')]"
            "[ValidateSet('Dry','Buy')][string]$Etapa") in texto
    # Buy EXIGE evidencia ANTES de subir o runner de compra.
    i_ev = texto.index('--valida-dry-evidence')
    i_buy = texto.index('$cfg.RunnerExtraArgs=$extrasEnsaio')
    assert 'ENSAIO1_DRY_EVIDENCIA_AUSENTE' in texto
    assert 'ENSAIO1_DRY_EVIDENCIA_INVALIDA' in texto
    assert i_ev < i_buy
    # Dry PARA com evidencia: manifesto DEPOIS do zip, no finally.
    # EMENDA t1f (decisão registrada): o zip e gerado pelo Python de
    # producao (zip_evidencia.py, entradas POSIX), nao Compress-Archive.
    assert 'Compress-Archive -Path' not in texto
    assert 'ENSAIO1_SEM_PYTHON_ZIP' in texto
    i_zip = texto.index('$script:ZipEvidenciaPath $zipPath')
    i_emit = texto.index('--emite-dry-evidence')
    assert i_zip < i_emit
    assert 'ENSAIO1_DRY_OK' in texto
    # NADA de fluxo automatico: cada etapa tem o SEU branch.
    assert "if($etapaSel -eq 'Dry'){" in texto
    i_dry = texto.index('$cfg.RunnerExtraArgs=$extrasDry')
    assert i_dry < i_buy
    # pin removido SO depois do manifesto (o manifesto usa ODT_CFG_PIN).
    assert texto.index('Remove-Item Env:ODT_CFG_PIN') > i_emit


def test_controlador_t1e_param_etapa_nunca_sobrescrito():
    # t1e (Driver 03:15): a variavel de estado da etapa colidia com o
    # param $Etapa (mesmo namespace no PS) e -Etapa Buy caia no ramo Dry.
    texto = CONTROLADOR_PS1
    # selecao capturada ANTES de qualquer estado, nome sem colisao
    cap = texto.index('$etapaSel=$Etapa')
    branch = texto.index("if($etapaSel -eq 'Dry'){")
    assert cap < branch
    # NENHUMA referencia a variavel de estado antiga (so a renomeada)
    import re
    assert re.search(r'\$script:Etapa(?!Atual)', texto) is None
    # os DOIS ramos usam a selecao capturada, nunca o param cru depois
    # do estado inicializado
    assert texto.count('$etapaSel') >= 2
    i_dry = texto.index("$script:EtapaAtual='dry'")
    i_buy = texto.index("$script:EtapaAtual='buy'")
    assert branch < i_dry < i_buy


# ---- t1d : dry sem sinal/teto = INCONCLUSIVO auditado ----


def _fixture_dry_sem_sinal(tmp_path, status):
    work, db, out = _fixture_subida(tmp_path, dry=True, n_ordens=0,
                                    intent_state='resolved_no_buy',
                                    espelho=False, ciclo_aprovado=False)
    # Janela sem sinal: banco vazio (sem decisao/intent), stdout com o
    # status de parada.
    conn = sqlite3.connect(db)
    conn.execute('DELETE FROM decisions')
    conn.execute('DELETE FROM order_intents')
    conn.commit()
    conn.close()
    out.write_text(json.dumps(dict(status=status, orders_sent=0)),
                   encoding='utf-8')
    return work, db, out


def test_dry_sem_sinal_e_inconclusivo_auditado(tmp_path):
    for i, st in enumerate(('no_signal_documented', 'stopped_by_owner',
                            'market_closed', 'feed_unavailable_persistent')):
        work, db, out = _fixture_dry_sem_sinal(tmp_path / str(i), st)
        status, motivos = verifica_post(work, db, out, dry=True)
        assert status == 'inconclusive' and motivos == [], (st, motivos)


def test_dry_sem_sinal_com_intent_reservado_REPROVA(tmp_path):
    # STOP do teto com reserva viva (intent): segue FALHANDO (Driver:
    # nunca ignorar intent reservado).
    work, db, out = _fixture_dry_sem_sinal(tmp_path, 'stopped_by_owner')
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO order_intents VALUES('k9',?,1,'p',1.0,"
                 "1000000,'intent',NULL,NULL,NULL,NULL,NULL,NULL)",
                 (SCOPE,))
    conn.commit()
    conn.close()
    status, motivos = verifica_post(work, db, out, dry=True)
    assert status == 'failed'
    assert 'inconclusivo_com_intent_pendente' in motivos


def test_dry_sem_sinal_com_ordem_REPROVA(tmp_path):
    work, db, out = _fixture_dry_sem_sinal(tmp_path, 'no_signal_documented')
    conn = sqlite3.connect(db)
    conn.execute('INSERT INTO orders(decision_id,contract_id,buy_price,'
                 "epoch_open,duration_s,status) VALUES(1,9001,1.0,1000,"
                 "900,'won')")
    conn.commit()
    conn.close()
    status, motivos = verifica_post(work, db, out, dry=True)
    assert status == 'failed' and 'inconclusivo_com_ordem' in motivos


def test_dry_sem_sinal_cli_rc2(tmp_path):
    work, db, out = _fixture_dry_sem_sinal(tmp_path, 'stopped_by_owner')
    rc = main(['--post', '--dry', '--work-root', str(work), '--db-path',
               str(db), '--stdout-json', str(out)])
    assert rc == 2


def test_controlador_t1d_dry_inconclusivo_mapeado():
    texto = CONTROLADOR_PS1
    assert '$rcDryPost -eq 2' in texto
    i2 = texto.index('$rcDryPost -eq 2')
    i_reprov = texto.index("throw 'ENSAIO1_DRY_REPROVADO'")
    assert i2 < i_reprov
    # catch preserva o INCONCLUSIVO (nao vira REPROVADO)
    assert ("-and $script:Resultado -ne 'ENSAIO1_INCONCLUSIVO'"
            ) in texto


def _fixture_forex(tmp_path, **kw):
    # t2b (decisão registrada): MESMA cadeia do R_100, com symbol/namespace
    # forex. O restante da fixture segue identico (byte no R_100).
    ciclo = 'frxEURUSD:%d:%d' % (BORDA - 60, BORDA)
    escopo = kw.pop('scope', account_ref_esperado(PIN) + ':forex:frxEURUSD')
    work, db, out = _fixture_subida(tmp_path, symbol='frxEURUSD',
                                    scope=escopo, votes_cycle_id=ciclo,
                                    disp_ciclo=ciclo, **kw)
    # registro: o runtime Forex (Fumi) abstem com reason legitimo de
    # Forex (no_fresh_news), NUNCA com o reason do sintetico - a fixture
    # espelha o runtime real (o default de _fixture_subida e o sintetico).
    _reescreve_reason_news(work, 'no_fresh_news')
    return work, db, out


def test_post_forex_cadeia_completa_verde(tmp_path):
    # t2b: o MESMO caminho aceita frxEURUSD (namespace ':forex:').
    work, db, out = _fixture_forex(tmp_path)
    status, motivos = verifica_post(work, db, out, symbol='frxEURUSD',
                                    pin=PIN)
    assert status == 'settled' and motivos == []


def test_post_forex_namespace_sintetico_reprova(tmp_path):
    # t2b: namespace errado (':synthetic_index:') reprova mesmo com a
    # conta certa - match EXATO de classe+simbolo, nada afrouxado.
    work, db, out = _fixture_forex(
        tmp_path, scope=account_ref_esperado(PIN)
        + ':synthetic_index:frxEURUSD')
    status, motivos = verifica_post(work, db, out, symbol='frxEURUSD',
                                    pin=PIN)
    assert status == 'failed' and 'conta_despacho_diverge_do_pin' in motivos


def test_dry_forex_verde(tmp_path):
    # t2b: etapa DRY em frxEURUSD pelo MESMO caminho (0 ordens).
    work, db, out = _fixture_forex(tmp_path, dry=True, n_ordens=0,
                                   intent_state='resolved_no_buy',
                                   espelho=False)
    status, motivos = verifica_post(work, db, out, symbol='frxEURUSD',
                                    pin=PIN, dry=True)
    assert status == 'dry_ok' and motivos == []


def test_post_forex_sufixo_reprovado(tmp_path):
    # t2b : scope e IGUALDADE exata - sufixo nao cola no BUY.
    work, db, out = _fixture_forex(
        tmp_path, scope=account_ref_esperado(PIN) + ':forex:frxEURUSDEVIL')
    status, motivos = verifica_post(work, db, out, symbol='frxEURUSD',
                                    pin=PIN)
    assert status == 'failed' and 'conta_despacho_diverge_do_pin' in motivos


def test_dry_forex_sufixo_reprovado(tmp_path):
    # t2b : sufixo ':other' tambem reprova no DRY.
    work, db, out = _fixture_forex(
        tmp_path, dry=True, n_ordens=0, intent_state='resolved_no_buy',
        espelho=False,
        scope=account_ref_esperado(PIN) + ':forex:frxEURUSD:other')
    status, motivos = verifica_post(work, db, out, symbol='frxEURUSD',
                                    pin=PIN, dry=True)
    assert status == 'failed' and 'conta_despacho_diverge_do_pin' in motivos


def _manifesto_dry(tmp_path, **kw):
    man = dict(schema=DRY_EVIDENCE_SCHEMA, status='dry_ok', checker_rc=0,
               code_hash='b' * 40, account_ref=account_ref_esperado(PIN),
               trial_id='t1', zip_name='z.zip', zip_sha256='a' * 64,
               stdout_rel='stdout.json', created=1)
    man.update(kw)
    ev = tmp_path / 'ev.json'
    ev.write_text(json.dumps(man), encoding='utf-8')
    return ev


def test_valida_dry_evidence_simbolo_divergente_reprova(tmp_path):
    # t2b : manifesto de R_100 NAO libera BUY em frxEURUSD.
    ev = _manifesto_dry(tmp_path, symbol='R_100')
    status, motivos = valida_dry_evidence(
        str(ev), pin=PIN, code_hash='b' * 40, symbol='frxEURUSD')
    assert status == 'failed' and 'evidencia_de_outro_simbolo' in motivos


def test_valida_dry_evidence_mistura_de_pares_reprova(tmp_path):
    # t2b : frxGBPUSD no manifesto NAO libera BUY em frxEURUSD.
    ev = _manifesto_dry(tmp_path, symbol='frxGBPUSD')
    status, motivos = valida_dry_evidence(
        str(ev), pin=PIN, code_hash='b' * 40, symbol='frxEURUSD')
    assert status == 'failed' and 'evidencia_de_outro_simbolo' in motivos


def test_valida_dry_evidence_legado_sem_simbolo_so_r100(tmp_path):
    # t2b : legado SEM simbolo nunca vale para forex por
    # inferencia; para o default R_100 nao reprova por simbolo.
    ev = _manifesto_dry(tmp_path)
    status, motivos = valida_dry_evidence(
        str(ev), pin=PIN, code_hash='b' * 40, symbol='frxEURUSD')
    assert status == 'failed' and 'evidencia_sem_simbolo' in motivos
    status2, motivos2 = valida_dry_evidence(
        str(ev), pin=PIN, code_hash='b' * 40)
    assert 'evidencia_sem_simbolo' not in motivos2 \
        and 'evidencia_de_outro_simbolo' not in motivos2


def test_controlador_amarracao_de_simbolo_no_contrato():
    # t2b : o controlador valida a DryEvidence COM --symbol e
    # liga SyntheticMode=$false + Symbols para forex; R_100 default.
    # v22x2 (Driver 00:28): a chamada passa --symbol $symbolEvid -
    # default $Symbol; no modo -UniversoForexCompleto, o simbolo LIDO
    # do proprio manifesto. A amarracao por --symbol se mantem.
    assert '--valida-dry-evidence --evidence $DryEvidence --pin ' \
        '$env:ODT_CFG_PIN --code-hash $CodeHash --symbol $symbolEvid' \
        in CONTROLADOR_PS1
    assert '$symbolEvid=$Symbol' in CONTROLADOR_PS1
    assert "$cfg.SyntheticMode=$false;$cfg.Symbols=@($Symbol)" in CONTROLADOR_PS1
    sup = (Path(__file__).resolve().parents[1] / 'ops' / 'host'
           / 'supervisor_producao.ps1').read_text(encoding='utf-8')
    assert "$argv += @('--symbols', ($symbols -join ','))" in sup


def test_valida_dry_evidence_conta_divergente_reprova(tmp_path):
    # t2b (decisão registrada): BUY exige conta + commit + simbolo iguais ao
    # manifesto - conta divergente reprova.
    ev = _manifesto_dry(tmp_path, symbol='frxEURUSD')
    status, motivos = valida_dry_evidence(
        str(ev), pin='VRTC999999', code_hash='b' * 40, symbol='frxEURUSD')
    assert status == 'failed' and 'evidencia_de_outro_pin' in motivos


def test_valida_dry_evidence_commit_divergente_reprova(tmp_path):
    # t2b (decisão registrada): commit divergente reprova.
    ev = _manifesto_dry(tmp_path, symbol='frxEURUSD')
    status, motivos = valida_dry_evidence(
        str(ev), pin=PIN, code_hash='c' * 40, symbol='frxEURUSD')
    assert status == 'failed' and 'evidencia_de_outro_commit' in motivos


def test_controlador_v22w2_parametros_versionados_flags_e_watchdog():
    # v22w2 (Driver 00:06 item 1): flags NOVAS do runner entram por
    # parametro versionado -RunnerExtraFlags (nunca patch hibrido no
    # host); -UsarWatchdog liga o watchdog versionado via
    # cfg.WatchdogPath. Padrao = conjunto f7c byte-identico.
    assert '[string[]]$RunnerExtraFlags=@()' in CONTROLADOR_PS1
    assert '[switch]$UsarWatchdog' in CONTROLADOR_PS1
    assert ("$cfg.WatchdogPath=(Join-Path $RepoDir "
            "'scripts\\runner_watchdog.py')") in CONTROLADOR_PS1
    assert ('$extrasEnsaio=$extrasEnsaio+$RunnerExtraFlags'
            in CONTROLADOR_PS1)


def test_supervisor_v22w2_wrap_watchdog_aditivo():
    # v22w2: o wrap do watchdog e opt-in (cfg.WatchdogPath), honra o
    # STOP sentinel da tentativa, le o DB de intents e devolve o
    # stdout do filho ao MESMO log da tentativa (--child-log $Att.Log)
    # para os gates de drain. Sem a chave, argv byte-identico.
    assert "$Cfg.ContainsKey('WatchdogPath')" in SUPERVISOR_PS1
    assert "'--child-log', $Att.Log" in SUPERVISOR_PS1
    assert ("'--stop-file', (Join-Path $Trial.WorkRoot 'STOP')"
            in SUPERVISOR_PS1)
    assert "'--db-path', $Trial.DbPath" in SUPERVISOR_PS1


def test_controlador_v22x_universo_forex_completo():
    # v22x (Driver 00:20, commit 6): caminho versionado de forex com
    # universo COMPLETO (sem --symbols e sem synthetic) - o runner
    # rejeita --feed-fallback-par com universo estreito (gate
    # feed_fallback_par: booleano; --symbols ou --synthetic-r100 =
    # config_invalid). O modo e exclusivo com -Symbol.
    assert '[switch]$UniversoForexCompleto' in CONTROLADOR_PS1
    assert "throw 'UNIVERSO_EXCLUI_SYMBOL'" in CONTROLADOR_PS1
    i_modo = CONTROLADOR_PS1.index('if($UniversoForexCompleto){')
    i_set = CONTROLADOR_PS1.index('$cfg.Symbols=@()', i_modo)
    assert CONTROLADOR_PS1.index('$cfg.SyntheticMode=$false',
                                 i_modo) < i_set
    # O modo roda ANTES de invocar o supervisor (cfg ja fechada).
    assert i_set < CONTROLADOR_PS1.index('Invoke-SupervisorProducao $cfg')
    # v22x36h fix (Driver 16:49): a flag entra nos DOIS arrays de
    # extras - os ramos Dry/Buy REATRIBUEM cfg.RunnerExtraArgs, e
    # injetar so no cfg ja montado perdia a flag nos dois ramos.
    i_e = CONTROLADOR_PS1.index(
        "$extrasEnsaio=$extrasEnsaio+@('--universo-forex-25')", i_modo)
    i_d = CONTROLADOR_PS1.index(
        "$extrasDry=$extrasDry+@('--universo-forex-25')", i_modo)
    i_sup = CONTROLADOR_PS1.index('Invoke-SupervisorProducao $cfg')
    assert i_e < i_sup and i_d < i_sup


def test_supervisor_sem_symbols_sem_synthetic_e_universo_completo():
    # Semantica do supervisor que sustenta o modo (ja existente,
    # pinada aqui como contrato do caminho do fallback):
    # SyntheticMode=$false + Symbols vazio = NENHUM --symbols e
    # NENHUM --synthetic-r100 no argv (universo PAIRS original).
    assert '--synthetic-r100' not in SUPERVISOR_PS1
    i_if = SUPERVISOR_PS1.index('if ($symbols.Count -gt 0) {')
    i_elif = SUPERVISOR_PS1.index('} elseif ($syntheticMode) {')
    assert i_if < i_elif


# v22x2 (Driver 00:28, commit 7): --resolve-symbol devolve o simbolo
# REALMENTE operado (unica linha dispatch_validated do cycle-log) para
# o modo -UniversoForexCompleto do controlador ligar gates, manifesto
# e validacao do BUY ao par certo, sem hardcode.
def _work_com_dispatch(tmp_path, linhas):
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(l) for l in linhas) + '\n', encoding='utf-8')
    return work


def _linha_dispatch(symbol, **kw):
    base = dict(approved=True, gate_reason='dispatch_validated',
                cycle_id=(symbol or 'x') + ':1:2', direction='CALL')
    base.update(kw)
    if symbol is not None:
        base['symbol'] = symbol
    return base


def test_resolve_symbol_devolve_par_operado(tmp_path):
    work = _work_com_dispatch(tmp_path, [
        dict(approved=False, gate_reason='no_quorum',
             symbol='frxEURUSD'),
        _linha_dispatch('frxGBPUSD')])
    status, det = resolve_symbol(str(work))
    assert status == 'symbol_ok' and det == ['frxGBPUSD']


def test_resolve_symbol_r100_sintetico(tmp_path):
    work = _work_com_dispatch(tmp_path, [_linha_dispatch('R_100')])
    status, det = resolve_symbol(str(work))
    assert status == 'symbol_ok' and det == ['R_100']


def test_resolve_symbol_sem_dispatch_falha(tmp_path):
    work = _work_com_dispatch(tmp_path, [
        dict(approved=False, gate_reason='no_quorum',
             symbol='frxEURUSD')])
    status, motivos = resolve_symbol(str(work))
    assert status == 'failed' and motivos == ['dispatch_validated_ausente']


def test_resolve_symbol_dispatch_multiplo_distinto_devolve_primeiro(tmp_path):
    # Bug 7: universo forex completo despacha N pares distintos na
    # mesma borda; o simbolo do manifesto e o do primeiro despacho e
    # o post-dry audita todos os pares.
    work = _work_com_dispatch(tmp_path, [
        _linha_dispatch('frxEURJPY'), _linha_dispatch('frxAUDUSD'),
        _linha_dispatch('frxAUDCAD')])
    status, det = resolve_symbol(str(work))
    assert status == 'symbol_ok' and det == ['frxEURJPY']


def test_resolve_symbol_dispatch_duplicado_no_mesmo_par_falha(tmp_path):
    work = _work_com_dispatch(tmp_path, [
        _linha_dispatch('frxEURUSD'), _linha_dispatch('frxEURUSD')])
    status, motivos = resolve_symbol(str(work))
    assert status == 'failed' and motivos == ['dispatch_validated_multiplo']


def test_resolve_symbol_sem_campo_falha(tmp_path):
    work = _work_com_dispatch(tmp_path, [_linha_dispatch(None)])
    status, motivos = resolve_symbol(str(work))
    assert status == 'failed' and motivos == ['dispatch_sem_simbolo']


def test_resolve_symbol_desconhecido_falha(tmp_path):
    work = _work_com_dispatch(tmp_path, [_linha_dispatch('frxXXXXXX')])
    status, motivos = resolve_symbol(str(work))
    assert status == 'failed' and motivos == ['dispatch_simbolo_desconhecido']


def test_resolve_symbol_cycle_log_ilegivel_falha(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'cycle-log.jsonl').write_text('nao-json\n', encoding='utf-8')
    status, motivos = resolve_symbol(str(work))
    assert status == 'failed' and motivos == ['cycle_log_ilegivel']


def test_main_resolve_symbol_rc0_e_json(tmp_path, capsys):
    work = _work_com_dispatch(tmp_path, [_linha_dispatch('frxUSDJPY')])
    rc = main(['--resolve-symbol', '--work-root', str(work)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out['status'] == 'symbol_ok'
    assert out['symbol'] == 'frxUSDJPY'


def test_main_resolve_symbol_exclusivo_e_fechado(tmp_path, capsys):
    rc = main(['--resolve-symbol', '--post'])
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out['motivos'] == ['escolha_exatamente_um_modo']
    capsys.readouterr()
    rc = main(['--resolve-symbol'])
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out['motivos'] == ['resolve_sem_caminhos']


def test_controlador_v22x2_simbolo_operado_liga_gates_e_manifesto():
    # v22x2 (Driver 00:28): no modo -UniversoForexCompleto o controlador
    # resolve o simbolo operado do cycle-log (checker --resolve-symbol)
    # e liga TODOS os consumidores: post do dry, validacao da evidencia
    # (lida do proprio manifesto), post do buy e emissao do manifesto.
    # Sem o modo, os caminhos seguem $Symbol (byte-identicos).
    ctl = CONTROLADOR_PS1
    assert '--resolve-symbol --work-root' in ctl
    assert "throw 'SYMBOL_OPERADO_FALHOU'" in ctl
    # Post do dry e emissao do manifesto usam o simbolo do DRY:
    assert ctl.count('--symbol $symbolDry') == 2
    # Validacao da evidencia usa o simbolo LIDO do manifesto:
    assert '--symbol $symbolEvid' in ctl
    assert "throw 'ENSAIO1_DRY_EVIDENCIA_SEM_SIMBOLO'" in ctl
    # Post do buy usa o simbolo do BUY:
    assert '--symbol $symbolBuy' in ctl
    # Defaults fora do modo universo: $Symbol (R_100 ou -Symbol).
    for var in ('$symbolDry=$Symbol', '$symbolBuy=$Symbol',
                '$symbolEvid=$Symbol'):
        assert var in ctl, var
    # Nenhum hardcode de par forex novo no controlador.
    assert 'frxAUDCAD' not in ctl


def test_controlador_v22x2_buy_fail_closed_no_par_validado():
    # v22x2 (Driver 00:30): o BUY recebe --par-validado-dry com o
    # simbolo da evidencia e o post do buy e cross-checado contra ele
    # (divergencia = throw, nunca evidencia de par nao validado).
    ctl = CONTROLADOR_PS1
    assert ("$extrasEnsaio=$extrasEnsaio+@('--par-validado-dry', "
            "$symbolEvid)") in ctl
    assert "throw 'ENSAIO1_BUY_SIMBOLO_DIVERGENTE'" in ctl
    # Ordem: pino ANTES do lancamento do buy (RunnerExtraArgs=ensaio).
    i_pino = ctl.index("'--par-validado-dry'")
    i_args = ctl.index('$cfg.RunnerExtraArgs=$extrasEnsaio')
    assert i_pino < i_args
