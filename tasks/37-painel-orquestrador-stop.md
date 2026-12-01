# Tarefa 37 — Integração painel ↔ orquestrador: flag de parada/retomada persistida

## Objetivo

Fazer o botão "Parar tudo" do painel PWA realmente pausar o motor: o orquestrador deve
checar uma **flag persistida no SQLite** a cada ciclo de decisão e, quando desligado,
**não criar novos sinais, votos, decisões ou ordens**, mas **continuar coletando ticks**
(para não perder histórico). Analistas em *shadow mode* devem **continuar registrando
votos** mesmo com o motor parado (o Scoreboard não perde dados de evidência).

## Escopo

### O que entra
- Nova tabela `engine_state` no SQLite com coluna `running` (boolean) — **única fonte
  de verdade** do estado ligado/desligado.
- Endpoint `/stop` (já existe) e novo `/start` gravam nessa tabela (além do `runtime`
  em memória para resposta imediata).
- `Orchestrator.run_cycle()` lê a flag no **início** do ciclo; se `running == 0`:
  - **Pula** geração de sinais, votos de agentes ativos, decisões, execução de ordens.
  - **Mantém** a coleta de ticks (o `TickRecorder` roda em task separada, não muda).
  - **Mantém** a execução dos analistas *shadow* (votos registrados no journal/votes
    para acumular evidência no Scoreboard).
- Endpoint `/status` expõe `running` vindo da tabela (não do `runtime` em memória).
- Teste de integração: painel → `/stop` → orquestrador para decisões → `/start` → retoma.

### O que NÃO entra
- Mudança no coletor de ticks (`TickRecorder` continua igual, roda em task à parte).
- Mudança no health check `/health` (continua reportando WS/uptime).
- Persistência do `mode` (observe/suggest/autonomous_demo) — só o `running`.
- Interface visual além do botão que já existe (já chama `/stop`; vai chamar `/start`).
- Novas dependências.

## Mudanças por módulo

### 1. `engine/storage/schema.sql`
Adicionar **ao final** (nova tabela, não altera existentes):
```sql
CREATE TABLE IF NOT EXISTS engine_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Seed inicial: running = 1 (ligado)
INSERT OR IGNORE INTO engine_state (key, value) VALUES ('running', '1');
```

### 2. `engine/storage/db.py`
Adicionar helpers (não alterar assinaturas existentes):
```python
def get_engine_state(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM engine_state WHERE key=?", (key,)).fetchone()
    return row[0] if row else None

def set_engine_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES (?, ?)",
                 (key, value))
    conn.commit()
```

### 3. `engine/orchestrator.py`
- Em `Orchestrator.__init__`: receber `conn` (já recebe) — **não adicionar parâmetros**.
- No **início** de `run_cycle()`, antes de qualquer lógica:
  ```python
  if self.conn is not None:
      running = self.conn.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()
      if running is not None and running[0] == '0':
          self._log("cycle_skipped", {"reason": "engine_stopped"})
          return  # sai do ciclo: sem sinais, sem votos ativos, sem decisões, sem ordens
  ```
- **Manter** a iteração dos analistas *shadow* (o loop `for agent in self.agents:` já
  roda para todos; o filtro `active_agents` depois separa ativos de sombra). Como o
  `return` acima sai **antes** do loop de agentes, **mover** a execução dos analistas
  shadow para **antes** do early-return, ou criar um bloco separado que roda mesmo
  com `running == 0`.

  **Decisão de design (mais simples e segura):** separar em duas fases dentro de
  `run_cycle()`:
  1. **Fase shadow** (sempre roda): executa apenas analistas com `shadow == True`,
     registra votos no journal/votes. Não gera decisão.
  2. **Fase ativa** (só se `running == 1`): executa analistas ativos, filtros,
     decisão, execução.

  Implementação prática: no loop `for agent in self.agents:`, checar `agent.shadow`.
  Se shadow → processa sempre. Se não shadow → só processa se `running == 1`.
  O `running` é lido **uma vez** no topo do ciclo.

### 4. `engine/api/main.py`
- `/stop`: além de `runtime["running"] = False`, gravar no SQLite:
  ```python
  with _db() as db:
      set_engine_state(db, "running", "0")
      db.execute("INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
                 (time.time_ns()//1_000_000,"stop",json.dumps({"source":"dashboard"})))
  ```
- Novo endpoint `/start` (POST):
  ```python
  @app.post("/start")
  def start() -> dict:
      runtime["running"] = True
      with _db() as db:
          set_engine_state(db, "running", "1")
          db.execute("INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
                     (time.time_ns()//1_000_000,"start",json.dumps({"source":"dashboard"})))
      return {"started": True, "message": "Motor retomado."}
  ```
- `/status`: ler `running` do SQLite (fallback para `runtime["running"]` se tabela vazia):
  ```python
  with _db() as db:
      row = db.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()
      running = bool(int(row[0])) if row else runtime["running"]
  return {"running": running, ...}
  ```
- Importar `set_engine_state` de `engine.storage.db`.

### 5. `web/app/page.tsx` (painel)
- No tab "Limites e disciplina" (tab === 4): mostrar botão **iniciar** quando
  `data['Hoje']?.running === false` (hoje mostra "Parada de emergência ativa").
- O botão "Parar tudo" já existe e chama `/stop`. Adicionar botão "Retomar" que
  chama `POST /start` e depois `refresh()`.
- Texto do status: "Motor parado" vs "Motor rodando" (já tem `connected` para WS).

## Plano de testes (pytest, sem novas dependências)

### Arquivo: `tests/test_37_painel_orquestrador_stop.py`

**Fixtures**: SQLite temporário (`tmp_path`), `Orchestrator` com `FakeAgent` (shadow
e não-shadow), `TickRecorder` mockado se necessário.

**Casos de teste**:

1. **Persistência da flag**: `/stop` grava `running=0` no SQLite; `/start` grava
   `running=1`. Leitura direta no banco confirma.

2. **Orquestrador respeita flag desligado (fase ativa)**:
   - Setup: `engine_state.running = 0`.
   - Rodar `orchestrator.run_cycle()`.
   - Verificar: **zero** novos registros em `signals`, `votes` (agentes não-shadow),
     `decisions`, `orders`.
   - Journal deve conter `cycle_skipped` com `reason="engine_stopped"`.

3. **Orquestrador continua registrando votos shadow com motor parado**:
   - Setup: `engine_state.running = 0`, agent com `shadow=True`.
   - Rodar `run_cycle()`.
   - Verificar: `votes` tem 1 registro do agente shadow; `signals`/`decisions` vazios.

4. **Orquestrador retoma normal com flag ligado**:
   - Setup: `engine_state.running = 1`.
   - Rodar `run_cycle()`.
   - Verificar: sinal, votos (shadow + ativos), decisão criados normalmente.

5. **Ciclo completo stop → start via API**:
   - Inserir candles + stats no banco de teste.
   - `POST /stop` → `GET /status` retorna `running=false`.
   - `POST /start` → `GET /status` retorna `running=true`.
   - Orquestrador volta a gerar decisões após `/start`.

6. **Coleta de ticks não afetada** (teste de fumaça):
   - `TickRecorder` roda em task separada; não há assert direto, mas garantir que
   - nenhum teste quebre o recorder (já coberto por `test_01_coletor.py`).

**Restrições dos testes**:
- Não alterar `models.py`, `schema.sql` (exceto adição da tabela na task),
  `db.py` (exceto helpers), `conftest.py`.
- Sem rede, sem IA, relógio falso se necessário, HTTP/dados falsos.

## Critérios de aceite

1. `.venv/bin/pytest tests/test_37_painel_orquestrador_stop.py -q` passa.
2. `.venv/bin/pytest -q` roda sem erros de coleta.
3. Botão "Parar tudo" no painel → motor para decisões (sem novos sinais/votos
   ativos/decisões/ordens) mas ticks continuam sendo coletados.
4. Botão "Retomar" no painel → motor volta a operar normalmente.
5. Analistas shadow registram votos mesmo com motor parado (Scoreboard acumula
   evidência).
6. Flag persiste no SQLite: reiniciar o processo mantém o estado (ligado/desligado).
7. Não foram alterados `models.py`, `schema.sql` (além da nova tabela), `db.py`
   (além dos helpers), `conftest.py`, e nenhuma dependência foi adicionada.
8. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.

---

**Nota de design (justificativa da opção mais simples e segura):**

- **Por que separar fase shadow/ativa no mesmo `run_cycle` em vez de pular tudo?**
  Porque o requisito diz "agentes em shadow mode devem continuar registrando votos
  mesmo com o motor parado". Se der `return` no topo, **nada** roda. A solução mais
  simples é ler `running` uma vez, e no loop de agentes: `if agent.shadow or running:`
  processa; `else: continue`. Isso mantém o ciclo único, evita duplicar código, e
  garante que shadow sempre vota.

- **Por que tabela `engine_state` e não usar `runtime` em memória?**
  Persistência sobrevive a reinício do container/processo. O painel e o orquestrador
  podem estar em processos separados (hoje estão no mesmo, mas a arquitetura prevê
  separação). SQLite é a fonte de verdade compartilhada.

- **Por que não parar o coletor de ticks?**
  Ticks são dados brutos de mercado; perder histórico prejudica backtest, indicadores
  e análises futuras. O coletor é leve e roda em task à parte — não há motivo para
  pará-lo. A regra dura "simplicidade" diz: não adicionar lógica extra no collector.

