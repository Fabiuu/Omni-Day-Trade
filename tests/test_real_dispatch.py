# v22x36g (assistente): dispatch REAL parametrizado pela conta pinada.
# Prova estrutural exigida: REAL DESLIGADO => a sessao NUNCA e criada
# com a conta REAL (logo nenhum buy sai com o account_id REAL); REAL
# ligado => a sessao nasce na conta REAL pinada, com o stake da config,
# e o guard bloqueia o buy quando o limite diario e atingido.
import sys
sys.path.insert(0, '.')
import sqlite3
import time
import types

import pytest

from scripts.aceite_1_live_demo import _real_session_factory, _perda_real_hoje
from engine.ops import real_config
from engine.ops.real_executor import RealExecutor
from engine.ops.real_guard import RealGuardBlocked


def _args(work_root, pin='VRTC999'):
    return types.SimpleNamespace(service='svc', username='user', pin=pin,
                                 work_root=str(work_root),
                                 synthetic_r100=False)


def test_real_desligado_sessao_demo_nunca_conta_real(tmp_path):
    # Sem config REAL: executor inativo, factory usa o pin DEMO e o
    # ambiente demo - estruturalmente nenhum buy com account_id REAL.
    assert not RealExecutor(root=tmp_path).ativo()
    args = _args(tmp_path)
    sess = _real_session_factory(args)
    assert args.pin == 'VRTC999'
    assert args.expected_env == 'demo'
    assert sess._DemoReadOnlySession__pin == 'VRTC999'
    assert sess._DemoReadOnlySession__expected_env == 'demo'


def test_real_ligado_sessao_na_conta_real_pinada(tmp_path):
    real_config.ativar(5, 20, 'CR555', root=tmp_path, now=1000)
    assert RealExecutor(root=tmp_path).ativo()
    args = _args(tmp_path)
    sess = _real_session_factory(args)
    assert args.pin == 'CR555'
    assert args.expected_env == 'real'
    assert sess._DemoReadOnlySession__pin == 'CR555'
    assert sess._DemoReadOnlySession__expected_env == 'real'


def test_ambiente_invalido_recusado(tmp_path):
    real_config.ativar(5, 20, 'CR555', root=tmp_path, now=1000)
    args = _args(tmp_path)
    sess = _real_session_factory(args)
    # A sessao aceita so 'demo' ou 'real' (fail-closed no construtor).
    with pytest.raises(Exception):
        type(sess)(token_provider=lambda: None, account_pin='CR555',
                   expected_environment='production')


def test_guard_bloqueia_buy_quando_limite_atingido(tmp_path):
    real_config.ativar(5, 20, 'CR555', root=tmp_path, now=1000)
    ex = RealExecutor(root=tmp_path)
    with pytest.raises(RealGuardBlocked):
        ex.guard_compra(perda_hoje=20.0, stake_operacao=5,
                        conta_real_existe=True)
    ok = ex.guard_compra(perda_hoje=3.0, stake_operacao=5,
                         conta_real_existe=True)
    assert ok['account_pin'] == 'CR555'
    assert ok['stake']


def test_perda_real_hoje_soma_so_do_scope_do_dia():
    conn = sqlite3.connect(':memory:')
    conn.execute("CREATE TABLE order_intents (scope TEXT, state TEXT,"
                 " settle_profit TEXT, settle_epoch INTEGER)")
    hoje = int(time.time() // 86400 * 86400)
    conn.execute("INSERT INTO order_intents VALUES ('dot-a','settled','-5',?)",
                 (hoje + 10,))
    conn.execute("INSERT INTO order_intents VALUES ('dot-a','settled','3',?)",
                 (hoje + 20,))
    conn.execute("INSERT INTO order_intents VALUES ('dot-a','settled','-9',?)",
                 (hoje - 90000,))  # ontem: fora da janela
    conn.execute("INSERT INTO order_intents VALUES ('dot-b','settled','-7',?)",
                 (hoje + 30,))  # outro scope
    conn.execute("INSERT INTO order_intents VALUES ('dot-a','intent','-4',?)",
                 (hoje + 40,))  # nao liquidada
    assert _perda_real_hoje(conn, 'dot-a') == 5.0
    assert _perda_real_hoje(conn, 'dot-b') == 7.0
