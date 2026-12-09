# Chave idempotente por slot (ordem Fabin 13:35:04 item 1) — DESENHO (nao implementado ainda)

HOJE: idempotency_key = f'{scope}:decision:{decision_id}'
- engine/risk/manager.py L466 (reserve_forex_intent, INSERT real)
- engine/application/forex_demo_dispatch_ledger.py L116 (snapshot_reserved_demo_intent, re-computa a MESMA chave pra bind)
- engine/execution/executor.py L563 (caminho nao-forex usa mesma forma)
PROBLEMA: restart no meio do slot gera decision_id novo -> chave nova -> 2a compra no mesmo slot.

DESENHO:
1. Helper compartilhado em engine/execution/executor.py (ambos ja importam _tx dali):
   def slot_intent_key(scope, symbol, signal_epoch, duration_s):
       slot_open = -((-signal_epoch) // duration_s) * duration_s  # ceil p/ fronteira do slot
       return f'{scope}:{symbol}:slot:{slot_open}'
   - signal epoch ~E-4 (ex.: 1001696 -> slot 1001700); duration_s=900 vem da decision.
   - PROVAR no teste: signal epoch exatamente na fronteira pertence ao proprio slot.
2. reserve_forex_intent (manager.py): derivar slot de expected_decision_row[3] (s.epoch) e [6] (d.duration_s)
   quando presente; SENAO query SELECT s.epoch,d.duration_s via decision_id dentro da tx.
   Chave = slot_intent_key(...). Envolver o INSERT em try/except sqlite3.IntegrityError
   -> raise ValueError('slot_ja_reservado') (semantica de denial: NENHUM buy). Importar sqlite3.
3. snapshot_reserved_demo_intent (dispatch_ledger.py L116): mesma formula via decision_row[3]/[6]
   (o runner passa a 9-tupla d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,d.duration_s,
   d.approved,d.stake — ver runner L13786-89). Checagem fresh_exact_intent_required inalterada
   (colunas scope/decision_id/proposal_id/stake continuam gravadas).
4. executor.py L563: mesmo helper (consistencia).
5. Intents antigas com chave decision: ficam historicas; reconcile le chave do DB (inalterado).

CUIDADOS:
- n_borda=2 compra 2 PARES distintos por borda -> chaves distintas OK.
- Mesmo par em slots consecutivos -> slot_open diferente OK.
- Intent resolvida resolved_no_buy no mesmo slot OCUPA a PK -> retry no mesmo slot bloqueado
  (correto: reconciliacao de unknown so acontece no boot seguinte, slot ja virou).
- Testes de restart existentes DEVEM continuar verdes (test_e2e_restart_*).

TESTES A ESCREVER:
a) Unit: reserve 1x (decision A, slot S) ok; 2a reserva (decision B NOVA, mesmo par/slot)
   -> ValueError('slot_ja_reservado'), so 1 linha na tabela, NENHUM buy disparado.
b) Unit do helper: fronteira exata, epoch-1, epoch-899.
c) e2e restart no meio do slot (harness _run_opcao_b, 2 boots mesmo tmp_path):
   boot2 no mesmo slot NAO compra de novo (buy_at sem duplicata no slot).
