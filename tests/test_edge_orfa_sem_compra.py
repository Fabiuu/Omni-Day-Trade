# fix (c): decisao materializada DEPOIS da borda (pipeline lento) estourava
# o frescor de 2s do snapshot da reserva (fresh_exact_intent_required ->
# risk_session_edge_error) e a reserva ficava pendente ate a reconciliacao
# de boot - e o launcher HALTAVA no fim do episodio (terminal_sem_prova).
# Agora o handler fecha a reserva na hora (resolved_no_buy, MESMA transicao
# exata do corte da variante) e o audit segue limpo. Repro do mecanismo +
# variantes fail-closed. A tabela orders (vazia no caminho Forex) e criada
# no fixture porque o audit do launcher a exige com exige_db=True.

import pytest
from decimal import Decimal

from engine.application.forex_demo_reservation import prepare_demo_reservation
from engine.application.forex_demo_dispatch_ledger import (
    snapshot_reserved_demo_intent)
from scripts.aceite_1_live_demo import _resolve_intent_orfa_sem_compra
from scripts.launcher_demo_continuo import (
    _audit_episodio_limpo, _prova_terminal_db)
from test_forex_persistent_reservation import persistent
from test_forex_demo_reservation import setup
from test_forex_decision_evidence import NOW


async def _reservado(tmp_path):
    args, con, h, port, kwargs = setup(tmp_path)
    kwargs = persistent(kwargs)
    await port.connect_and_verify()
    result = await prepare_demo_reservation(**kwargs)
    await port.close()
    scope, proposal = con.execute(
        'SELECT scope,proposal_id FROM order_intents').fetchone()
    ref = scope.split(':forex:')[0]
    scopes = {p: ref + ':forex:' + p
              for p in ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')}
    row = con.execute(
        'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
        'd.duration_s,d.approved,d.stake FROM decisions d'
        ' JOIN signals s ON s.id=d.signal_id WHERE d.id=1').fetchone()
    con.execute(
        'CREATE TABLE IF NOT EXISTS orders('
        'epoch_open INTEGER, status TEXT)')
    return con, result, scopes, row, proposal, str(tmp_path / 'local.sqlite')


@pytest.mark.asyncio
async def test_repro_decisao_depois_da_borda_sem_halt(tmp_path):
    con, result, scopes, row, proposal, db_path = await _reservado(tmp_path)
    ctx = result['risk_context']
    # REPRO do mecanismo: snapshot 2s apos a reserva (= a decisao que so
    # saiu depois da borda) - recusa por frescor, como no incidente.
    with pytest.raises(ValueError, match='fresh_exact_intent_required'):
        snapshot_reserved_demo_intent(
            con, context=ctx, symbol=row[2], decision_row=row,
            proposal_id=proposal, now_ms=NOW + 2000, stake_usd=Decimal('1'))
    # ANTES do fix: a reserva orfa reprovava a prova terminal -> HALT.
    assert _prova_terminal_db(db_path, rc=8, desde_s=0) is False
    assert _audit_episodio_limpo(db_path, exige_db=True) is False
    # COM o fix (sem ctx passado: cobre o fallback que recarrega o
    # risk context dentro do helper).
    rc = _resolve_intent_orfa_sem_compra(
        con, decision_id=row[0], now_ms=NOW + 2000, pair_scopes=scopes)
    assert rc == 'resolved_no_buy'
    assert con.execute(
        'SELECT state,contract_id,order_id FROM order_intents').fetchone() == (
        'resolved_no_buy', None, None)
    assert con.execute('PRAGMA quick_check').fetchall() == [('ok',)]
    # E o launcher NAO entra em HALT no episodio: audit e prova limpos.
    assert _audit_episodio_limpo(db_path, exige_db=True) is True
    assert _prova_terminal_db(db_path, rc=8, desde_s=0) is True


@pytest.mark.asyncio
async def test_sem_intent_para_a_decisao_e_noop(tmp_path):
    con, result, scopes, row, proposal, db_path = await _reservado(tmp_path)
    rc = _resolve_intent_orfa_sem_compra(
        con, decision_id=999, now_ms=NOW, pair_scopes=scopes,
        risk_context=result['risk_context'])
    assert rc == 'sem_intent'
    # a reserva da decisao existente segue intacta
    assert con.execute('SELECT state FROM order_intents').fetchone() == (
        'intent',)


@pytest.mark.asyncio
async def test_ja_resolvida_e_noop(tmp_path):
    con, result, scopes, row, proposal, db_path = await _reservado(tmp_path)
    rc = _resolve_intent_orfa_sem_compra(
        con, decision_id=row[0], now_ms=NOW + 2000, pair_scopes=scopes,
        risk_context=result['risk_context'])
    assert rc == 'resolved_no_buy'
    # segunda passada: nada a fazer
    assert _resolve_intent_orfa_sem_compra(
        con, decision_id=row[0], now_ms=NOW + 3000, pair_scopes=scopes,
        risk_context=result['risk_context']) == 'nao_reservada'


@pytest.mark.asyncio
async def test_unknown_nunca_e_tocado(tmp_path):
    con, result, scopes, row, proposal, db_path = await _reservado(tmp_path)
    con.execute("UPDATE order_intents SET state='unknown'")
    rc = _resolve_intent_orfa_sem_compra(
        con, decision_id=row[0], now_ms=NOW + 2000, pair_scopes=scopes,
        risk_context=result['risk_context'])
    assert rc == 'nao_reservada'
    # unknown segue para a reconciliacao com prova da corretora
    assert con.execute('SELECT state FROM order_intents').fetchone() == (
        'unknown',)


@pytest.mark.asyncio
async def test_estado_divergente_falha_fail_closed(tmp_path):
    con, result, scopes, row, proposal, db_path = await _reservado(tmp_path)
    # stake da decisao diverge da reserva: o persist recusa (fail-closed)
    con.execute('UPDATE decisions SET stake=? WHERE id=?', ('2', row[0]))
    rc = _resolve_intent_orfa_sem_compra(
        con, decision_id=row[0], now_ms=NOW + 2000, pair_scopes=scopes,
        risk_context=result['risk_context'])
    assert rc == 'falha'
    # a reserva segue pendente: audit sujo -> HALT preservado
    assert con.execute('SELECT state FROM order_intents').fetchone() == (
        'intent',)
    assert _prova_terminal_db(db_path, rc=8, desde_s=0) is False


def test_handler_da_borda_chama_o_helper_antes_de_abortar():
    # Guarda de ligacao (ordem registrada): o mutante 'remove a chamada
    # do helper no except do bloco da borda' TEM que morrer aqui - os
    # testes de banco nao cobrem a ligacao no handler.
    import ast
    import inspect
    import scripts.aceite_1_live_demo as aceite
    arvore = ast.parse(inspect.getsource(aceite))
    achou = False
    for no in ast.walk(arvore):
        if not isinstance(no, ast.ExceptHandler):
            continue
        helper = marca = None
        for sub in ast.walk(no):
            if not isinstance(sub, ast.Call):
                continue
            nome = getattr(sub.func, 'id', None)
            if nome == '_resolve_intent_orfa_sem_compra' and helper is None:
                helper = sub.lineno
            if nome == '_marca_decisao_abortada' and marca is None:
                for arg in sub.args:
                    if (isinstance(arg, ast.Constant)
                            and arg.value == 'risk_session_edge_error'):
                        marca = sub.lineno
        if helper is not None and marca is not None and helper < marca:
            achou = True
    assert achou, ('chamada a _resolve_intent_orfa_sem_compra ausente ou '
                   'depois de _marca_decisao_abortada no except da borda')
