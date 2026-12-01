# Tarefa 40 — Relay PC ↔ Nuvem: ponte Deriv local com outbox transacional e saúde correlacionada

## Objetivo

Criar um **relay leve** (ponte) que roda no PC da empresa como `.exe` manual (duplo clique, sem auto-start),
conecta ao WebSocket da Deriv, retransmite **ticks e candles agregados** para o motor na nuvem (Render + Turso)
via canal **WSS autenticado por token**, e relaya **ordens de volta** para a Deriv.
O motor na nuvem deve **tolerar a ponte offline** (pausa coleta/operação sem falhar).
PC: **≤ 300MB RAM, <5% CPU**, prioridade baixa. Regra da empresa: escopo mínimo, sem vasculhar rede/empresa.

## Escopo

### O que entra

1. **Novo processo `engine/relay/bridge.py`** — lado PC:
   - Conecta à Deriv via `DerivClient` (reutiliza código existente).
   - Abre **WebSocket cliente** para o motor na nuvem (`RELAY_WSS_URL` + token `RELAY_AUTH_TOKEN` via header/query).
   - **Auth do canal**: token opaco (HMAC-SHA256 ou bearer) — **nunca** o token da Deriv. Token lido de `.env` local (git-ignored). **Nunca** loga token.
   - **Outbox transacional local** (SQLite `bridge.db`): tabela `outbox` com `id`, `kind` (`tick`|`candle`|`order_ack`), `payload_json`, `created_ms`, `sent_ms`, `ack_ms`. Escrita **na mesma transação** do recebimento do tick/candle/ordem.
   - **Reconexão automática com backoff exponencial** (1s, 2s, 4s, 8s, max 60s + jitter) tanto para Deriv quanto para nuvem. Estado retomado do outbox local.
   - **Agregação de candles 1m** local (não depende da nuvem): a cada tick, atualiza candle em memória; no fechamento do minuto, persiste no `bridge.db` e enfileira no outbox.
   - **Relay de ordens**: nuvem → PC (via WSS) mensagem `{"type":"order", "payload":{...}}` → `DerivClient.call({"buy":...})` → resposta → `order_ack` no outbox → ACK para nuvem.
   - **Reconciliação contra portfolio**: a cada reconexão (ou a cada 60s), `DerivClient.call({"portfolio":1})` compara `contract_id` abertos no `bridge.db` (`orders_local` tabela) com portfolio Deriv; divergências → log `journal` + reenvio de `order_ack` pendentes.
   - **Health local**: endpoint HTTP `127.0.0.1:<porta>/health` (ex.: 8765) reporta `ws_deriv`, `ws_cloud`, `outbox_pending`, `last_tick_ms`, `last_candle_ms`, `cpu_pct`, `mem_mb`.

2. **Mudanças no motor na nuvem (`engine/orchestrator.py`, `engine/api/main.py`, `engine/health.py`):**
   - **Novo endpoint WSS `/relay`** no FastAPI (lado nuvem): aceita conexão autenticada (mesmo token `RELAY_AUTH_TOKEN`), recebe ticks/candles/acks, envia ordens.
   - **`RelayHandler`** (classe nova em `engine/relay/handler.py`): gerencia conexão única do relay, fila de ordens para o relay, timeouts, heartbeats.
   - **Tolerância a ponte offline**: `Orchestrator.run_cycle()` checa `relay_connected` (flag em `engine_state` ou `runtime`); se offline, **pula execução de ordens** (log `cycle_skipped_bridge`) mas **continua coletando/analisando** (candles servidos sob consulta ou vindos do outbox quando volta).
   - **Candles sob consulta**: endpoint HTTP `GET /relay/candles?symbol=R_100&granularity=60&count=200` serve candles do Turso (já existem) — **não** requer ponte viva.
   - **Health correlacionado**: `/health` da nuvem inclui `relay_connected`, `relay_last_seen_ms`, `relay_outbox_lag_ms` (se relay reportar).

3. **Tabelas novas no SQLite (nuvem e PC — schemas iguais):**
   - `outbox` (já descrito acima)
   - `orders_local` (PC): `contract_id`, `decision_id`, `symbol`, `direction`, `stake`, `duration_s`, `buy_price`, `epoch_open`, `status`, `created_ms`, `synced_ms`
   - `engine_state` chave `relay_connected` (0/1) e `relay_last_seen_ms` (nuvem)

4. **Configuração (`.env` / `engine/config.py`):**
   - PC: `RELAY_WSS_URL`, `RELAY_AUTH_TOKEN`, `RELAY_HEALTH_PORT` (default 8765), `DERIV_API_TOKEN`, `DERIV_APP_ID`, `DERIV_SYMBOLS`.
   - Nuvem: `RELAY_AUTH_TOKEN` (mesmo valor), `RELAY_HEARTBEAT_S` (default 30).

### O que NÃO entra

- Auto-start do `.exe` no Windows (dono abre manualmente).
- Empacotamento PyInstaller / build do `.exe` (tarefa separada, Fase 0).
- Mudança no `TickRecorder` (continua existindo na nuvem para modo standalone; relay é caminho alternativo).
- mTLS / certificados (token bearer simples basta; canal WSS já é TLS).
- Múltiplos relays simultâneos (um PC, uma conexão).
- Persistência de ticks brutos no PC (apenas candles 1m + outbox); ticks fluem direto para nuvem via WSS.
- Interface visual no PC (só health HTTP local).
- Novas dependências (usa `websockets`, `aiohttp`/`fastapi` já no `requirements.txt`).

## Mudanças por módulo

### 1. `engine/config.py` (adicionar campos)
```python
# Lado PC (lidos no bridge)
relay_wss_url: str = ""           # ex.: wss://seu-app.onrender.com/relay
relay_auth_token: str = ""        # token opaco compartilhado
relay_health_port: int = 8765     # porta do health HTTP local
# Lado nuvem (lidos no handler)
relay_heartbeat_s: int = 30
```

### 2. `engine/relay/__init__.py` (novo arquivo vazio)

### 3. `engine/relay/bridge.py` (novo — lado PC)
```python
class Bridge:
    def __init__(self, settings) -> None:
        # DerivClient, outbox SQLite (bridge.db), WSS client para nuvem,
        # candle_aggregator (dict[symbol] -> CandleBuilder), reconexão backoff,
        # health server (aiohttp em 127.0.0.1:RELAY_HEALTH_PORT)

    async def run_forever(self) -> None:
        # Loop principal: conecta Deriv + nuvem, heartbeats, processa filas,
        # reconciliação portfolio a cada 60s, flush outbox.

    async def _connect_deriv(self) -> None: ...
    async def _connect_cloud(self) -> None: ...
    async def _on_tick(self, tick: Tick) -> None:
        # 1) Envia tick para nuvem (fire-and-forget com ack esperado)
        # 2) Atualiza candle 1m local; se fechou -> persist + outbox
    async def _on_cloud_message(self, msg: dict) -> None:
        # Se type=="order": executa buy na Deriv -> order_ack no outbox
    async def _flush_outbox(self) -> None: ...
    async def _reconcile_portfolio(self) -> None: ...
    async def _health_server(self) -> None: ...  # GET /health JSON
```

### 4. `engine/relay/handler.py` (novo — lado nuvem)
```python
class RelayHandler:
    def __init__(self, app: FastAPI, conn: sqlite3.Connection, executor: Executor, settings) -> None:
        # Registra rota WSS /relay, gerencia conexão única, fila de ordens,
        # heartbeats, atualiza engine_state.relay_connected / relay_last_seen_ms

    async def on_connect(self, ws: WebSocket, token: str) -> None:
        # Valida token; se inválido -> close 4001. Seta flag conectado.

    async def on_message(self, msg: dict) -> None:
        # type=="tick" -> insert_ticks(conn, ...) + touch health
        # type=="candle" -> insert_candles(conn, ...)
        # type=="order_ack" -> update orders table status + log_journal

    async def send_order(self, order_payload: dict) -> None:
        # Envia para relay via WS; timeout 10s; se falha -> requeue + log veto

    async def heartbeat_loop(self) -> None: ...
```

### 5. `engine/orchestrator.py` (mudanças)
- Em `Orchestrator.__init__`: adicionar `relay_handler: RelayHandler | None = None`.
- No topo de `run_cycle()`:
  ```python
  relay_ok = self.relay_handler is not None and self.relay_handler.is_connected()
  if not relay_ok and self.mode == Mode.AUTONOMOUS_DEMO:
      self._log("cycle_skipped", {"reason": "bridge_offline"})
      return  # pula execução de ordens; análise continua se houver candles no banco
  ```
- Na execução de ordem (`approved and self.mode == Mode.AUTONOMOUS_DEMO`):
  ```python
  if self.relay_handler is not None:
      await self.relay_handler.send_order({...})  # assíncrono, não bloqueia ciclo
  else:
      # fallback direto (modo standalone antigo) — mantido para compatibilidade
      order = await self.executor.execute(decision)
  ```

### 6. `engine/api/main.py` (mudanças)
- Novo endpoint `GET /relay/candles` (serve candles do Turso, sem precisar de ponte):
  ```python
  @app.get("/relay/candles")
  def relay_candles(symbol: str, granularity: int = 60, count: int = 200) -> dict:
      with _db() as db:
          rows = db.execute("SELECT epoch,open,high,low,close FROM candles WHERE symbol=? AND granularity_s=? ORDER BY epoch DESC LIMIT ?",
                            (symbol, granularity, count)).fetchall()
      return {"candles": [{"epoch":r[0],"o":r[1],"h":r[2],"l":r[3],"c":r[4]} for r in reversed(rows)]}
  ```
- `/health` estendido: incluir `relay_connected`, `relay_last_seen_ms`, `relay_outbox_lag_ms` (lidos de `engine_state`).

### 7. `engine/storage/schema.sql` (adicionar ao final)
```sql
-- Tabelas do relay (PC e nuvem usam o mesmo schema)
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,              -- 'tick', 'candle', 'order_ack'
    payload_json TEXT NOT NULL,
    created_ms INTEGER NOT NULL,
    sent_ms INTEGER DEFAULT 0,
    ack_ms INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_outbox_pending ON outbox (sent_ms, ack_ms);

CREATE TABLE IF NOT EXISTS orders_local (
    contract_id INTEGER PRIMARY KEY,
    decision_id INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    direction TEXT NOT NULL,
    stake REAL NOT NULL,
    duration_s INTEGER NOT NULL,
    buy_price REAL NOT NULL,
    epoch_open INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',  -- open, won, lost, sold, error, acked
    created_ms INTEGER NOT NULL,
    synced_ms INTEGER DEFAULT 0
);

-- engine_state já existe; chaves extras:
-- INSERT OR IGNORE INTO engine_state (key, value) VALUES ('relay_connected', '0');
-- INSERT OR IGNORE INTO engine_state (key, value) VALUES ('relay_last_seen_ms', '0');
```

### 8. `engine/storage/db.py` (helpers novos)
```python
def insert_outbox(conn, kind: str, payload: dict) -> int:
    cur = conn.execute("INSERT INTO outbox (kind, payload_json, created_ms) VALUES (?,?,?)",
                       (kind, json.dumps(payload), time.time_ns()//1_000_000))
    conn.commit()
    return cur.lastrowid

def mark_outbox_sent(conn, id: int) -> None:
    conn.execute("UPDATE outbox SET sent_ms=? WHERE id=?", (time.time_ns()//1_000_000, id))
    conn.commit()

def mark_outbox_acked(conn, id: int) -> None:
    conn.execute("UPDATE outbox SET ack_ms=? WHERE id=?", (time.time_ns()//1_000_000, id))
    conn.commit()

def get_pending_outbox(conn, limit: int = 100) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM outbox WHERE sent_ms=0 OR ack_ms=0 ORDER BY id LIMIT ?", (limit,)).fetchall()

def upsert_order_local(conn, order: Order, decision_id: int) -> None:
    conn.execute("""INSERT OR REPLACE INTO orders_local
        (contract_id, decision_id, symbol, direction, stake, duration_s, buy_price, epoch_open, status, created_ms)
        VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (order.contract_id, decision_id, order.decision.candidate.signal.symbol,
         order.decision.candidate.direction.value, order.decision.stake,
         order.duration_s, order.buy_price, order.epoch_open, 'open',
         time.time_ns()//1_000_000))
    conn.commit()

def get_open_orders_local(conn) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM orders_local WHERE status='open'").fetchall()

def update_order_local_status(conn, contract_id: int, status: str, synced: bool = False) -> None:
    sql = "UPDATE orders_local SET status=?" + (", synced_ms=? WHERE contract_id=?" if synced else " WHERE contract_id=?")
    params = (status, time.time_ns()//1_000_000, contract_id) if synced else (status, contract_id)
    conn.execute(sql, params)
    conn.commit()
```

### 9. `engine/health.py` (mudança leve)
- `HealthReporter` ganha `relay_connected: bool = False`, `relay_last_seen_ms: int = 0`, `relay_outbox_lag_ms: int = 0`.
- `set_relay(status: bool, last_seen_ms: int = 0, outbox_lag_ms: int = 0)`.
- `/health` JSON inclui esses campos.

### 10. `engine/__main__.py` ou script de entrada do bridge (novo: `scripts/run_bridge.py`)
```python
#!/usr/bin/env python3
"""Entry point do bridge (lado PC). Roda como: python -m scripts.run_bridge"""
import asyncio
from engine.config import get_settings
from engine.relay.bridge import Bridge

async def main():
    settings = get_settings()
    bridge = Bridge(settings)
    await bridge.run_forever()

if __name__ == "__main__":
    asyncio.run(main())
```

## Plano de testes (pytest, sem novas dependências)

### Arquivo: `tests/test_40_relay_pc_nuvem.py`

**Fixtures**: SQLite temporário (`tmp_path`), `FakeDerivWS` (mock `websockets`), `FakeCloudWS` (mock), `Bridge` instanciado com mocks.

**Casos de teste**:

1. **Auth do canal**: conexão WSS nuvem falha com token errado (4001); passa com token correto. Token **nunca** aparece em logs (verificar `caplog`).

2. **Outbox transacional**: tick recebido → `outbox` tem 1 row `sent_ms=0`; após `_flush_outbox` sucesso → `sent_ms>0`; após ACK nuvem → `ack_ms>0`. Tudo na mesma transação do `insert_ticks`.

3. **Agregação de candles 1m**: 60 ticks no mesmo minuto → 1 candle no `bridge.db` + outbox `kind='candle'`; minuto vira → novo candle.

4. **Reconexão com backoff**: derrubar WS Deriv → `_connect_deriv` retry 1s,2s,4s... (mock `asyncio.sleep`); estado do outbox preservado; ao reconectar, flush pendentes.

5. **Relay de ordens**: nuvem envia `{"type":"order",...}` → bridge chama `DerivClient.call({"buy":...})` → `order_ack` no outbox → ACK para nuvem. Falha no buy → log error + `order_ack` com erro.

6. **Reconciliação portfolio**: `orders_local` tem contract_id 123 aberto; portfolio Deriv não tem → log `recovery_mismatch` + status `error` local; portfolio tem contract_id 456 não no local → insert local + `order_ack` pendente.

7. **Tolerância nuvem (orchestrator)**: `relay_handler.is_connected() == False` + `mode=AUTONOMOUS_DEMO` → `run_cycle` loga `cycle_skipped bridge_offline` e **retorna antes de executar ordem**; candles ainda são lidos do Turso (teste com candles no banco).

8. **Candles sob consulta**: `GET /relay/candles?symbol=R_100&count=5` retorna 5 candles do banco (sem ponte).

9. **Health correlacionado**: bridge reporta `last_tick_ms` recente; nuvem `/health` mostra `relay_connected=true`, `relay_last_seen_ms` ≈ agora, `relay_outbox_lag_ms` pequeno. Bridge cai → nuvem `/health` mostra `relay_connected=false`, `relay_last_seen_ms` parado.

10. **Recursos PC (teste de fumaça)**: `Bridge.run_forever` roda 10s com mocks → `memory_mb < 300`, `cpu_pct < 5` (apenas assert que não explode; valores reais validadas no PC do dono).

**Restrições dos testes**:
- Não alterar `models.py`, `schema.sql` (exceto adições da task), `db.py` (exceto helpers), `config.py` (exceto campos novos), `conftest.py`.
- Sem rede real, sem IA, relógio falso (`time.time` mockado), WS falsos.

## Critérios de aceite

1. `.venv/bin/pytest tests/test_40_relay_pc_nuvem.py -q` passa.
2. `.venv/bin/pytest -q` roda sem erros de coleta.
3. **Bridge (PC)**: conecta Deriv + nuvem, autentica por token (sem segredos no log), outbox transacional funciona, reconexão backoff funciona, candles 1m agregados localmente, ordens relayadas e reconciliadas contra portfolio.
4. **Motor (nuvem)**: `/relay` WSS aceita conexão autenticada; `run_cycle` pausa ordens (não falha) quando ponte offline; `/relay/candles` serve candles do Turso sem ponte; `/health` mostra estado correlacionado.
5. **Recursos PC**: ponte roda em ≤ 300MB RAM, <5% CPU médio (validado no PC do dono; teste de fumaça no CI apenas não explode).
6. **Regra da empresa**: código do bridge **não** abre pastas fora do projeto, **não** varre rede, **não** acessa arquivos/dispositivos da empresa.
7. Não foram alterados `models.py`, `schema.sql` (além das novas tabelas), `db.py` (além dos helpers), `config.py` (além dos campos), `conftest.py`, e nenhuma dependência foi adicionada.
8. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a próxima sessão.

---

**Notas de design (justificativa das escolhas mais simples e seguras):**

- **Por que outbox transacional no SQLite local (PC) e não só memória?**
  Porque o PC pode cair (queda de energia, reinício forçado da TI). O outbox em disco garante **exatamente-uma-vez** para ticks/candles/acks: na reconexão, reenvia o que tem `sent_ms>0 && ack_ms==0`. Memória perderia tudo.

- **Por que candles 1m agregados no PC e não ticks brutos no banco da nuvem?**
  Volume: 3 símbolos × ~30 ticks/min = 130k ticks/dia ≈ 10MB/dia bruto. Enviar ticks por WSS é leve; persistir no Turso custa linhas/escrita. Candles 1m (3 × 1440 = 4320/dia) são **ordens de magnitude menores** e suficientes para indicadores/orquestrador. O motor já lê candles do Turso.

- **Por que reconciliação contra `portfolio` e não só `proposal_open_contract`?**
  `portfolio` mostra **todos** contratos da conta (abertos + recém-fechados). `proposal_open_contract` exige `contract_id` conhecido. Na reconexão, o bridge pode não saber IDs que a Deriv aceitou enquanto estava offline. `portfolio` resolve isso de forma simples e completa.

- **Por que token opaco (bearer) e não mTLS?**
  Simplicidade: WSS já é TLS; token no header `Authorization: Bearer <token>` valida identidade do relay. mTLS exige gerenciar certs, renovação, store no PC da empresa — complexidade desproporcional para um único relay confiável. Token é rotacionável via `.env`.

- **Por que `engine_state.relay_connected` e não só variável em memória?**
  Persistência: se o container da nuvem reinicia (deploy, crash), o estado "ponte offline" sobrevive. O health check externo (Render, UptimeRobot) lê `/health` e vê `relay_connected=false` → alerta.

- **Por que não parar o `TickRecorder` na nuvem quando o relay está ativo?**
  O `TickRecorder` é o caminho **standalone** (motor roda tudo na nuvem, se a Deriv liberar IP de datacenter no futuro). O relay é **caminho híbrido**. Ambos podem coexistir; o `TickRecorder` fica ocioso (não conecta) se `RELAY_WSS_URL` configurado — decisão de implementação simples no `_serve()`.

- **Por que health HTTP no PC (porta 8765) e não só logs?**
  Permite monitoramento local (o dono abre `http://127.0.0.1:8765/health` no navegador do PC) e futuro watchdog externo. Leve (aiohttp), só JSON, sem UI.

SPEC40 OK
Resumo: spec completa para relay PC↔nuvem com bridge local (.exe manual), outbox transacional SQLite, auth por token, backoff reconexão, candles 1m agregados no PC, relay de ordens com reconciliação portfolio, motor na nuvem tolera ponte offline, health correlacionado, limites ≤300MB RAM/<5% CPU, Regra da empresa respeitada.
