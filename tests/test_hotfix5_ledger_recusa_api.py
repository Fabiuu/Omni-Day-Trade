"""Guardas do persist_demo_recusa_api_no_buy (hotfix 5, v22x38).

unknown -> resolved_no_buy SOMENTE com a recusa explicita da corretora
(erro com codigo sanitizado, classe ErroApi, sem contract_id). Qualquer
outra forma = ValueError e o intent segue unknown (manual_review).
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.application.forex_demo_dispatch_ledger import (
    persist_demo_recusa_api_no_buy, persist_demo_unknown)
from test_forex_demo_dispatch_ledger import reserved
from test_forex_decision_evidence import NOW
from test_forex_session_net_risk import risk

RECUSA = {'codigo': 'InvalidtoBuy', 'classe': 'ErroApi',
          'contract_id': None}


async def _unknown(tmp_path):
    con, ctx, binding, ref = await reserved(tmp_path)
    assert persist_demo_unknown(con, binding=binding, context=ctx,
                                risk=risk(), now_ms=NOW) is True
    return con, ctx, binding


@pytest.mark.asyncio
async def test_recusa_explicita_resolve_com_evidencia(tmp_path):
    con, ctx, binding = await _unknown(tmp_path)
    assert persist_demo_recusa_api_no_buy(
        con, binding=binding, context=ctx, now_ms=NOW + 1,
        recusa=dict(RECUSA)) is True
    row = con.execute('SELECT state, contract_id FROM order_intents'
                      ).fetchone()
    assert row == ('resolved_no_buy', None)
    ev = con.execute('SELECT evidence FROM unknown_resolution_evidence'
                     ).fetchall()
    assert len(ev) == 1 and 'InvalidtoBuy' in ev[0][0]
    con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('recusa', [
    None, 'InvalidtoBuy', {},
    {'codigo': None, 'classe': 'ErroApi', 'contract_id': None},
    {'codigo': 'InvalidtoBuy!', 'classe': 'ErroApi', 'contract_id': None},
    {'codigo': 'InvalidtoBuy', 'classe': 'TimeoutError',
     'contract_id': None},
    {'codigo': 'InvalidtoBuy', 'classe': 'ErroApi', 'contract_id': 804},
])
async def test_sem_prova_exata_nunca_resolve(recusa, tmp_path):
    con, ctx, binding = await _unknown(tmp_path)
    with pytest.raises(ValueError, match='recusa_api_proof_required'):
        persist_demo_recusa_api_no_buy(
            con, binding=binding, context=ctx, now_ms=NOW + 1,
            recusa=recusa)
    assert con.execute('SELECT state FROM order_intents'
                       ).fetchone()[0] == 'unknown'
    con.close()


@pytest.mark.asyncio
async def test_estado_nao_unknown_recusa(tmp_path):
    # intent ainda 'intent' (nada escrito): o caminho desta funcao e
    # SO o pos-write desprovado de recibo; estado errado = ValueError.
    con, ctx, binding, ref = await reserved(tmp_path)
    with pytest.raises(ValueError,
                       match='recusa_api_requires_exact_unknown'):
        persist_demo_recusa_api_no_buy(
            con, binding=binding, context=ctx, now_ms=NOW + 1,
            recusa=dict(RECUSA))
    assert con.execute('SELECT state FROM order_intents'
                       ).fetchone()[0] == 'intent'
    con.close()
