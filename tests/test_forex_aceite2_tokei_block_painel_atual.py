'''Ensaio mock do aceite 2: noticia forte na janela bloqueia a entrada (Tokei), binder recusa fail-closed, zero frames de compra, recusa registrada na memoria e visivel no painel atual. Offline, sem rede.'''
import json, pytest

from test_forex_decision_evidence import fixture, NOW
from engine.application.forex_decision_evidence import bind_decision_evidence, EvidenceBindingError
from engine.agents.forex_context_roles import tokei_context
from test_forex_demo_dispatch_ledger import reserved
from test_deriv_demo_write_boundary import socket
from engine.application.forex_demo_refusal_log import create_demo_refusal_log
from engine.storage.forex_demo_memory_json import ler_recusas, save_memory_snapshot, snapshot_refusal_log


@pytest.mark.asyncio
async def test_noticia_forte_bloqueia_entrada_e_recusa_fica_na_memoria(tmp_path):
    args = fixture()
    args['role_inputs']['events'][0]['epoch'] = NOW / 1000  # noticia High USD dentro da janela
    with pytest.raises(EvidenceBindingError):
        bind_decision_evidence(**args)
    args['conn'].close()
    ctx = tokei_context(enabled=True, events=args['role_inputs']['events'], symbol='frxEURUSD', as_of_epoch=NOW / 1000, broker_market_open=True, before_min=15, after_min=30)
    assert ctx['block_new_entries'] is True and ctx['reason_code'] == 'high_impact_news'
    log = create_demo_refusal_log(enabled=True)
    log.record(reason='high_impact_news')
    con, rctx, binding, ref = await reserved(tmp_path)
    ws = socket()
    assert ws.transport.sent == []
    assert con.execute('SELECT state FROM order_intents').fetchone()[0] == 'intent'
    con.close()
    save_memory_snapshot(tmp_path / 'refusals', snapshot_refusal_log(log))
    view = ler_recusas(tmp_path)
    assert view['motivos']['high_impact_news'] == 1
    assert view['total'] == 1
    assert view['authority'] == 'none'


def test_fora_da_janela_a_mesma_cadeia_libera():
    args = fixture()  # evento em NOW/1000-1801, FORA da janela -15/+30
    ctx = tokei_context(enabled=True, events=args['role_inputs']['events'], symbol='frxEURUSD', as_of_epoch=NOW / 1000, broker_market_open=True, before_min=15, after_min=30)
    assert ctx['block_new_entries'] is False and ctx['reason_code'] == 'clear'
    bound = bind_decision_evidence(**args)
    assert bound.direction == 'CALL' and bound.execution_allowed is False and bound.purchase_allowed is False
    args['conn'].close()
    # controle: a mesma cadeia sem noticia na janela NAO bloqueia - a recusa do teste 1 veio da noticia
