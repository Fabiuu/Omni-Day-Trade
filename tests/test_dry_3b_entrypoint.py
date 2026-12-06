"""Dry 3B (acelerador 6; cenarios 16:11/16:17 + 19:06) + o achado que
ele revelou (v22x38c): a perda do dia no DEMO multi-par mora em scopes
'ref:forex:<par>' - match exato com o ref lia SEMPRE 0 e o limite
diario do gate 3B nao barria. Fonte unica _gate_3b_motivo (runner e
dry usam a MESMA composicao)."""
import sqlite3
from engine.risk.forex_perda_dia import inicio_dia_brt_s
import time

import scripts.aceite_1_live_demo as runner
from engine.risk.forex_stake_cfg import cfg_do_env
from engine.risk.manager import RiskLimits, RiskManager
from scripts.dry_3b import main as dry_main

REF = 'dot-' + '0' * 32


def _conn(tmp_path):
    conn = sqlite3.connect(str(tmp_path / 'run.sqlite'),
                           isolation_level=None)
    conn.execute('PRAGMA synchronous=FULL')
    conn.executescript(runner.SCHEMA_SQL.read_text(encoding='utf-8'))
    runner.install_intent_schema(conn)
    return conn


_SEED_N = [0]


def _seed(conn, scope, profit, epoch):
    _SEED_N[0] += 1
    conn.execute(
        "INSERT INTO order_intents(idempotency_key,scope,decision_id,"
        "proposal_id,ask_price,created_ms,state,contract_id,"
        "settle_profit,settle_epoch) VALUES(?,?,1,'p',1,?,'settled',9,?,?)",
        ('%s:decision:dry%d' % (scope, _SEED_N[0]), scope,
         epoch * 1000 + _SEED_N[0], profit, epoch))


def test_perda_real_hoje_conta_soma_scopes_por_par(tmp_path):
    conn = _conn(tmp_path)
    hoje = int(time.time() // 86400 * 86400)
    _seed(conn, REF + ':forex:frxAUDUSD', '-4.25', hoje + 10)
    _seed(conn, REF + ':forex:frxUSDCAD', '-4.25', hoje + 20)
    _seed(conn, REF + ':forex:frxAUDUSD', '3.00', hoje + 30)   # ganho: fora
    _seed(conn, REF + ':forex:frxAUDUSD', '-9.00', hoje - 90000)  # ontem
    _seed(conn, 'dot-' + '1' * 32 + ':forex:frxAUDUSD', '-7.00',
          hoje + 40)  # outra conta
    assert runner._perda_real_hoje_conta(conn, REF) == 8.5
    # Match exato legado (REAL, scope = ref puro) segue coberto:
    _seed(conn, REF, '-1.50', hoje + 50)
    assert runner._perda_real_hoje_conta(conn, REF) == 10.0
    assert runner._perda_real_hoje(conn, REF) == 1.5
    conn.close()


def test_gate_3b_motivo_limite_por_compra_e_pausa(tmp_path):
    conn = _conn(tmp_path)
    risk = RiskManager(RiskLimits(), journal_conn=conn, intent_conn=conn,
                       scope=REF,
                       forex_cfg=cfg_do_env({'ODT_FOREX_LIMITE_PERDA_SESSAO_USD': '10',
                                             'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '10'}))  # limite 10 EXPLICITO
    hoje = inicio_dia_brt_s(int(time.time()))
    _seed(conn, REF + ':forex:frxAUDUSD', '-8.50', hoje + 10)
    # -8.5 - 0 reservado - 1 stake = -9.5: a 1a compra CABE.
    assert runner._gate_3b_motivo(conn, risk, REF, tmp_path) is None
    # Reservada a 1a: -8.5 - 1 - 1 = -10.5 -> o gate barra a 2a (F16).
    conn.execute(
        "INSERT INTO order_intents(idempotency_key,scope,decision_id,"
        "proposal_id,ask_price,created_ms,state) VALUES"
        " ('k2',? ,2,'p2',1,?,'intent')",
        (REF + ':forex:frxEURUSD', hoje * 1000))
    assert runner._gate_3b_motivo(conn, risk, REF, tmp_path) == (
        'limite_diario_forex_daily_reserved_exposure')
    # PAUSAR pela fonte unica vence tudo.
    (tmp_path / 'PAUSA_NORMAL').touch()
    assert runner._gate_3b_motivo(conn, risk, REF, tmp_path) == 'pausa_normal'
    conn.close()


def test_gate_3b_usa_a_stake_configurada(tmp_path):
    conn = _conn(tmp_path)
    risk = RiskManager(RiskLimits(), journal_conn=conn, intent_conn=conn,
                       scope=REF,
                       forex_cfg=cfg_do_env({'ODT_FOREX_STAKE_USD': '2.35',
                                             'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '10'}))
    hoje = inicio_dia_brt_s(int(time.time()))
    _seed(conn, REF + ':forex:frxAUDUSD', '-6.00', hoje + 10)
    # -6 - 0 reservado - 2.35 = -8.35: a 1a compra cabe.
    assert runner._gate_3b_motivo(conn, risk, REF, tmp_path) is None
    conn.execute(
        "INSERT INTO order_intents(idempotency_key,scope,decision_id,"
        "proposal_id,ask_price,created_ms,state) VALUES"
        " ('k2',? ,2,'p2',2.35,?,'intent')",
        (REF + ':forex:frxEURUSD', hoje * 1000))
    # -6 - 2.35 - 2.35 = -10.7 estoura; com stake 1 (bug) daria -9 e liberaria.
    assert runner._gate_3b_motivo(conn, risk, REF, tmp_path) == (
        'limite_diario_forex_daily_reserved_exposure')
    conn.close()


def test_dry_3b_todos_os_cenarios_rc0_e_logs(tmp_path):
    logs = tmp_path / 'dry-logs'
    assert dry_main(['--cenario', 'todos', '--logs-dir', str(logs)]) == 0
    for nome in ('tres_aprovados_uma_sombra',
                 'mesma_perna_moeda_segundo_vira_sombra',
                 'limite_diario_quase_atingido_cascata'):
        linhas = (logs / ('cycle-log-%s.jsonl' % nome)).read_text(
            encoding='utf-8').strip().splitlines()
        assert linhas, nome
        assert any('orquestracao_3b' in l for l in linhas), nome
