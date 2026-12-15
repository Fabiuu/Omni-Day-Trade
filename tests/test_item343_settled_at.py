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


@pytest.mark.asyncio
async def test_chegada_repetida_com_observed_maior_nao_sobrescreve(tmp_path):
    # Idempotencia pela chegada: segunda chegada valida do MESMO contrato,
    # com observed_ms posterior, e replay e NUNCA regrava o settled_at.
    con, ctx, binding, kw = await terminal(tmp_path)
    apply_demo_profit_table(**kw)
    kw2 = dict(kw)
    kw2['observed_ms'] = CHEGADA + 5000
    again = apply_demo_profit_table(**kw2)
    assert again['replay'] is True and again['settled_at'] == CHEGADA
    rows = con.execute(
        'SELECT intent_key, settled_at FROM forex_demo_terminal_outbox').fetchall()
    assert rows == [(binding.key, CHEGADA)]
    con.close()


def _segundo_contrato_gbp(con, ctx, binding, *, key_sufixo, cid, created_ms,
                          recibo=True):
    """Segundo contrato real no MESMO banco, escopo frxGBPUSD: linhas de
    signal/decision copiadas do fixture, intent exata inserida, UNKNOWN e
    recibo pelo caminho oficial do ledger. Devolve (binding_b, kw_raw)."""
    from engine.application.forex_demo_dispatch_ledger import (
        ReservedDemoIntent, persist_demo_unknown, persist_demo_buy_receipt)
    from test_forex_demo_dispatch_ledger import receipt
    from test_forex_session_net_risk import risk
    new_sid = con.execute('SELECT max(id)+1 FROM signals').fetchone()[0]
    new_did = con.execute('SELECT max(id)+1 FROM decisions').fetchone()[0]
    cols_s = [r[1] for r in con.execute('PRAGMA table_info(signals)')]
    row_s = dict(zip(cols_s, con.execute(
        'SELECT * FROM signals WHERE id=1').fetchone()))
    row_s['id'] = new_sid
    row_s['symbol'] = 'frxGBPUSD'
    con.execute('INSERT INTO signals (%s) VALUES (%s)' % (
        ','.join(cols_s), ','.join('?' * len(cols_s))),
        tuple(row_s[c] for c in cols_s))
    cols_d = [r[1] for r in con.execute('PRAGMA table_info(decisions)')]
    row_d = dict(zip(cols_d, con.execute(
        'SELECT * FROM decisions WHERE id=1').fetchone()))
    row_d['id'] = new_did
    if 'signal_id' in row_d:
        row_d['signal_id'] = new_sid
    con.execute('INSERT INTO decisions (%s) VALUES (%s)' % (
        ','.join(cols_d), ','.join('?' * len(cols_d))),
        tuple(row_d[c] for c in cols_d))
    dec = con.execute(
        'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
        'd.duration_s,d.approved,d.stake FROM decisions d'
        ' JOIN signals s ON s.id=d.signal_id WHERE d.id=?', (new_did,)).fetchone()
    ref = binding.scope.split(':forex:')[0]
    scope_b = ref + ':forex:frxGBPUSD'
    key_b = binding.key + key_sufixo
    con.execute(
        "INSERT INTO order_intents (idempotency_key, scope, decision_id,"
        " proposal_id, ask_price, created_ms, state)"
        " VALUES(?,?,?,?,?,?,'intent')",
        (key_b, scope_b, dec[0], 'p2-' + key_sufixo, 1.0, created_ms))
    binding_b = ReservedDemoIntent(
        key_b, scope_b, 'p2-' + key_sufixo, 'frxGBPUSD', dec, created_ms,
        binding.stake_usd)
    assert persist_demo_unknown(
        con, binding=binding_b, context=ctx, risk=risk(),
        now_ms=created_ms) is True
    if recibo:
        assert persist_demo_buy_receipt(
            con, binding=binding_b, context=ctx,
            receipt=receipt(ref, cid)) is True
    return binding_b


@pytest.mark.asyncio
async def test_replay_fora_de_ordem_walk_forward_sem_vazamento(tmp_path):
    # Aplicações de primeira vez seguem a ordem de fechamento (o ledger de
    # streak é fail-closed fora dela). O que chega FORA DE ORDEM são os
    # REPLAYS — e replay nunca regrava: nem settled_at, nem streak, nem a
    # linha da outbox. Walk-forward por settled_at segue a chegada real,
    # sem vazar futuro.
    con, ctx, binding, kw = await terminal(tmp_path)
    binding_b = _segundo_contrato_gbp(
        con, ctx, binding, key_sufixo=':b', cid=805, created_ms=NOW + 1000)
    CHEG_A = NOW + 2000000
    CHEG_B = NOW + 2500000
    kw_a = dict(kw)
    kw_a['observed_ms'] = CHEG_A
    first_a = apply_demo_profit_table(**kw_a)
    assert first_a['replay'] is False and first_a['settled_at'] == CHEG_A
    kw_b = dict(kw)
    kw_b['binding'] = binding_b
    kw_b['raw'] = raw(contract_id=805, sell_time=NOW // 1000 + 1500)
    kw_b['observed_ms'] = CHEG_B
    first_b = apply_demo_profit_table(**kw_b)
    assert first_b['replay'] is False and first_b['settled_at'] == CHEG_B
    chegadas = dict(con.execute(
        'SELECT contract_id, settled_at FROM forex_demo_terminal_outbox').fetchall())
    fechos = dict(con.execute(
        'SELECT contract_id, settle_epoch FROM order_intents').fetchall())
    assert chegadas == {804: CHEG_A, 805: CHEG_B}
    # chegada (settled_at) e fechamento (settle_epoch) sao eixos distintos
    assert fechos[804] < fechos[805] and chegadas[804] < chegadas[805]
    assert chegadas[804] != fechos[804] and chegadas[805] != fechos[805]
    streak_antes = con.execute(
        'SELECT count(*) FROM forex_streak_events').fetchone()[0]
    # replays FORA DE ORDEM e com observed maiores: nada se move
    kw_b['observed_ms'] = CHEG_B + 500000
    again_b = apply_demo_profit_table(**kw_b)
    assert again_b['replay'] is True and again_b['settled_at'] == CHEG_B
    kw_a['observed_ms'] = CHEG_B + 400000
    again_a = apply_demo_profit_table(**kw_a)
    assert again_a['replay'] is True and again_a['settled_at'] == CHEG_A
    assert dict(con.execute(
        'SELECT contract_id, settled_at FROM forex_demo_terminal_outbox').fetchall()
        ) == {804: CHEG_A, 805: CHEG_B}
    assert con.execute(
        'SELECT count(*) FROM forex_streak_events').fetchone()[0] == streak_antes
    con.close()


@pytest.mark.asyncio
async def test_contract_id_repetido_falha_fechado_sem_sobrescrever(tmp_path):
    # Chave pelo contract_id: uma segunda intent com o MESMO contract_id nao
    # grava por cima — a UNIQUE fail-closed aborta tudo e a linha original
    # (com a chegada real) fica intacta.
    import pytest as _pt
    from engine.application.forex_demo_dispatch_ledger import (
        persist_demo_buy_receipt)
    from test_forex_demo_dispatch_ledger import receipt
    con, ctx, binding, kw = await terminal(tmp_path)
    # segunda intent (escopo GBP), MESMO contract_id: o recibo ja e recusado
    # fail-closed ('duplicate_contract_id') — nada grava por cima.
    ref = binding.scope.split(':forex:')[0]
    binding_c = _segundo_contrato_gbp(
        con, ctx, binding, key_sufixo=':c', cid=804, created_ms=NOW + 2000,
        recibo=False)
    apply_demo_profit_table(**kw)
    with _pt.raises(ValueError, match='duplicate_contract_id'):
        persist_demo_buy_receipt(
            con, binding=binding_c, context=ctx,
            receipt=receipt(ref, 804))  # MESMO contract_id do A
    rows = con.execute(
        'SELECT intent_key, contract_id, settled_at'
        ' FROM forex_demo_terminal_outbox').fetchall()
    assert rows == [(binding.key, 804, CHEGADA)]  # original intacto
    # e a intent intrusa NAO avançou para compra
    assert con.execute(
        "SELECT state FROM order_intents WHERE idempotency_key=?",
        (binding_c.key,)).fetchone()[0] == 'unknown'
    con.close()

@pytest.mark.asyncio
async def test_migracao_reversivel_volta_as_4_colunas(tmp_path):
    # Reversivel: sem nenhuma chegada gravada e sem ACK, a migracao desfaz
    # o ADD COLUMN e volta ao schema de 4 colunas, preservando os registros
    # antigos (NULL); subir de novo e idempotente.
    from engine.application.forex_demo_terminal import (
        desfaz_settled_at_outbox)
    con, ctx, binding, kw = await terminal(tmp_path)
    con.execute("INSERT INTO forex_demo_terminal_outbox VALUES(?,?,?,?,NULL)",
                ('old_intent', 999, 'digest_antigo', '{}'))
    assert desfaz_settled_at_outbox(con) is True
    cols = {r[1] for r in con.execute(
        'PRAGMA table_info(forex_demo_terminal_outbox)')}
    assert 'settled_at' not in cols
    row = con.execute(
        "SELECT intent_key, contract_id, settlement_digest, payload"
        " FROM forex_demo_terminal_outbox WHERE intent_key='old_intent'"
        ).fetchone()
    assert row == ('old_intent', 999, 'digest_antigo', '{}')
    assert desfaz_settled_at_outbox(con) is False  # ja revertido: no-op
    install_demo_terminal_outbox(con)  # sobe de novo, idempotente
    cols = {r[1] for r in con.execute(
        'PRAGMA table_info(forex_demo_terminal_outbox)')}
    assert 'settled_at' in cols
    assert con.execute(
        "SELECT settled_at FROM forex_demo_terminal_outbox"
        " WHERE intent_key='old_intent'").fetchone() == (None,)
    con.close()


@pytest.mark.asyncio
async def test_reversa_recusada_com_chegada_gravada_rollback_atomico(tmp_path):
    # Com QUALQUER chegada gravada (settled_at nao nulo) a reversa e
    # impossivel: historico verificavel nunca se apaga. E o rollback e
    # atomico — o schema e a linha ficam exatamente como estavam.
    from engine.application.forex_demo_terminal import (
        desfaz_settled_at_outbox)
    con, ctx, binding, kw = await terminal(tmp_path)
    apply_demo_profit_table(**kw)
    import pytest as _pt
    with _pt.raises(ValueError, match='reversa_impossivel_com_chegadas'):
        desfaz_settled_at_outbox(con)
    cols = {r[1] for r in con.execute(
        'PRAGMA table_info(forex_demo_terminal_outbox)')}
    assert 'settled_at' in cols
    rows = con.execute(
        'SELECT intent_key, settled_at FROM forex_demo_terminal_outbox').fetchall()
    assert rows == [(binding.key, CHEGADA)]
    con.close()


@pytest.mark.asyncio
async def test_reversa_recusada_com_ack_pendente(tmp_path):
    # ACK existente (mesmo em registro antigo, settled_at NULL) tambem trava
    # a reversa: a outbox nao pode mudar de schema com projecao reconhecida.
    from engine.application.forex_demo_terminal import (
        desfaz_settled_at_outbox)
    con, ctx, binding, kw = await terminal(tmp_path)
    con.execute("INSERT INTO forex_demo_terminal_outbox VALUES(?,?,?,?,NULL)",
                ('old_intent', 999, 'digest_antigo', '{}'))
    con.execute("INSERT INTO forex_demo_json_ack VALUES(?,?,?,?)",
                ('old_intent', 'digest_antigo', 'op:999:agente', 'd1'))
    import pytest as _pt
    with _pt.raises(ValueError, match='reversa_impossivel_com_ack'):
        desfaz_settled_at_outbox(con)
    cols = {r[1] for r in con.execute(
        'PRAGMA table_info(forex_demo_terminal_outbox)')}
    assert 'settled_at' in cols
    con.close()
