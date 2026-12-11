"""Item 343: settled_at = hora de chegada (UTC, observed_ms) da primeira
persistencia valida da liquidacao DEMO, gravado na outbox. Replays preservam
o valor; registros antigos ficam NULL (nunca preenchidos com fechamento,
replay ou migracao). Sem efeito no fluxo de compra, no recibo nem no ACK.
"""
import pytest
from engine.application.forex_demo_terminal import (
    apply_demo_profit_table, install_demo_terminal_outbox)
from test_forex_demo_terminal import raw, terminal
from test_forex_decision_evidence import NOW

CHEGADA = NOW + 910000


@pytest.mark.asyncio
async def test_primeira_gravacao_registra_chegada_utc(tmp_path):
    con, ctx, binding, kw = await terminal(tmp_path)
    first = apply_demo_profit_table(**kw)
    assert first['replay'] is False and first['settled_at'] == CHEGADA
    row = con.execute(
        'SELECT settled_at FROM forex_demo_terminal_outbox').fetchone()
    assert row == (CHEGADA,)
    # chegada (settled_at) e fechamento do contrato (settle_epoch) sao
    # coisas distintas — e o ponto do item 343 para o walk-forward.
    close = con.execute(
        'SELECT settle_epoch FROM order_intents').fetchone()[0]
    assert close == NOW // 1000 + 900 != CHEGADA
    con.close()


@pytest.mark.asyncio
async def test_replay_preserva_settled_at(tmp_path):
    con, ctx, binding, kw = await terminal(tmp_path)
    apply_demo_profit_table(**kw)
    again = apply_demo_profit_table(**kw)
    assert again['replay'] is True and again['settled_at'] == CHEGADA
    rows = con.execute(
        'SELECT intent_key, settled_at FROM forex_demo_terminal_outbox').fetchall()
    assert rows == [(binding.key, CHEGADA)]  # 1 linha, valor intacto
    con.close()


@pytest.mark.asyncio
async def test_registros_antigos_ficam_sem_timestamp(tmp_path):
    con, ctx, binding, kw = await terminal(tmp_path)
    # Simula o banco antigo (4 colunas, como o omni.db do PC): recria a
    # outbox sem settled_at e insere um registro "antigo".
    con.execute('DROP TABLE forex_demo_terminal_outbox')
    con.execute('''CREATE TABLE forex_demo_terminal_outbox (
        intent_key TEXT PRIMARY KEY, contract_id INTEGER NOT NULL UNIQUE,
        settlement_digest TEXT NOT NULL, payload TEXT NOT NULL)''')
    con.execute("INSERT INTO forex_demo_terminal_outbox VALUES(?,?,?,?)",
                ('old_intent', 999, 'digest_antigo', '{}'))
    install_demo_terminal_outbox(con)  # migracao idempotente
    cols = {r[1] for r in con.execute(
        'PRAGMA table_info(forex_demo_terminal_outbox)')}
    assert 'settled_at' in cols
    old = con.execute(
        "SELECT settled_at FROM forex_demo_terminal_outbox"
        " WHERE intent_key='old_intent'").fetchone()
    assert old == (None,)  # nunca preenchido pela migracao
    # segunda instalacao nao muda nada
    install_demo_terminal_outbox(con)
    assert con.execute(
        "SELECT settled_at FROM forex_demo_terminal_outbox"
        " WHERE intent_key='old_intent'").fetchone() == (None,)
    con.close()


@pytest.mark.asyncio
async def test_rollback_atomico_nao_grava_settled_at(tmp_path):
    con, ctx, binding, kw = await terminal(tmp_path)
    apply_demo_profit_table(**kw)
    kw['raw'] = raw('1.90')  # digest divergente no replay
    with pytest.raises(ValueError, match='terminal_replay_conflict'):
        apply_demo_profit_table(**kw)
    rows = con.execute(
        'SELECT intent_key, settled_at FROM forex_demo_terminal_outbox').fetchall()
    assert rows == [(binding.key, CHEGADA)]  # original intocado
    con.close()
