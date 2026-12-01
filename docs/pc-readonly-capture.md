# Coletor Público Somente-Leitura da Deriv (T67)

> **STATUS:** Implementação completa, testes offline passando. **NÃO HÁ BACKEND PRONTO PARA PRODUÇÃO.**  
> **NÃO INSTALAR NO PC AINDA.** Medição Windows real pendente.  
> Coleta **SOMENTE** se o usuário lançar manualmente no futuro.  
> Sem ordem/upload automático. Sem auto-start, sem server, sem network scan, sem LLM/model/download dep.

---

## Visão Geral

Módulo `engine.relay.public_capture` + script `scripts/capture_deriv_public.py` para baixar candles públicos da Deriv via WebSocket (`ticks_history`), **sem token, sem authorize, sem portfolio, sem buy**.

- **Protocolo:** apenas `ping` + `ticks_history` (ticks opcional, fora de escopo)
- **Defaults:** `R_100`, 60s, 1000 candles, máx 5000/símbolo/exec
- **Timeout global:** ≤ 60s, uma conexão, **sem retry**
- **Guarda de recursos (GuardedRunner):** 500MiB RAM / 50% CPU total sustentada 10s (poll 1s), callback latch síncrono, invalida saída final se trip, fecha client `await finally` / cancel
- **Validação estrita:** finitos/sem NaN, OHLC, epoch UTC ≥ 0 múltiplo de 60, únicos ordenados, mesmo símbolo/granularidade, count ≤ solicitado — **sem round/repair**
- **Persistência atômica:** SQLite (transação + batch insert) **após validação total** — não salva dados parciais/inválidos
- **Proveniência:** JSON sidecar seguro (sem segredos): endpoint oficial, range pedido/recebido, UTC coleta, status guarda, `read_only=true`
- **Caminho:** restrito a `data/readonly_deriv/` — rejeita traversal/symlink
- **Args CLI:** português simples, overhead pequeno, sem duplicação de arquivo output

---

## Arquivos

| Arquivo | Papel |
|---------|-------|
| `engine/relay/public_capture.py` | Núcleo: `run_public_capture()`, validações, coleta, guarda, persistência, proveniência |
| `scripts/capture_deriv_public.py` | CLI manual (duplo-clique ou terminal) |
| `tests/test_67_public_capture.py` | Testes offline (fake backend/client) |
| `docs/pc-readonly-capture.md` | Esta documentação |

---

## Uso (Manual, Futuro)

```bash
# Básico (defaults: R_100, 60s, 1000 candles)
python scripts/capture_deriv_public.py

# Personalizado
python scripts/capture_deriv_public.py \
  --symbol R_75 \
  --granularity 300 \
  --count 2000 \
  --data-root data/readonly_deriv \
  --timeout 60
```

**Argumentos:**
- `--symbol`: `R_100`, `R_75`, `R_50` (padrão: `R_100`)
- `--granularity`: múltiplo de 60 (padrão: 60)
- `--count`: 1 a 5000 (padrão: 1000)
- `--data-root`: pasta de dados (padrão: `data/readonly_deriv`, restrito a subpasta)
- `--timeout`: segundos, > 0 e ≤ 60 (padrão: 60)

**Saída esperada:**
```
Iniciando captura pública: symbol=R_100 granularity=60s count=1000
Data root: data/readonly_deriv
Timeout: 60s
Aviso: medição Windows real pendente. Use por conta e risco.
OK: 1000 candles salvos.
Range: epoch 1760000000 a 1760000540
Proveniência: 1760000000000 UTC, guard_status=ok
```

**Arquivos gerados em `data/readonly_deriv/`:**
- `candles_R_100_60s.db` — SQLite com tabela `candles`
- `candles_R_100_60s.provenance.json` — metadados de proveniência

---

## API Python

```python
from engine.relay.public_capture import run_public_capture, PublicCaptureError

try:
    candles, provenance = run_public_capture(
        symbol="R_100",
        granularity_s=60,
        count=1000,
        data_root="data/readonly_deriv",
        timeout_s=60.0,
    )
    print(f"Coletados {len(candles)} candles")
except PublicCaptureError as e:
    print(f"Falha: {e}")
```

**Parâmetros injetáveis para testes (fake backend/client):**
- `backend` — `ResourceGuard` backend (padrão: `WindowsBackend` real, só funciona no Windows)
- `clock` — callable `() -> float` (padrão: `time.monotonic`)
- `sleep` — async callable `(float) -> None` (padrão: `asyncio.sleep`)

---

## Validações Estritas (Sem Round/Repair)

| Check | Falha se |
|-------|----------|
| Finitos/NaN | Qualquer `open/high/low/close` não finito ou NaN |
| OHLC | `high < max(open,close)` ou `low > min(open,close)` |
| Epoch UTC | `< 0` ou não múltiplo de 60 |
| Ordenação | Não estritamente crescente por epoch |
| Símbolo | Diverge do solicitado |
| Granularidade | Diverge da solicitada |
| Count | Recebidos > solicitados |

---

## Guarda de Recursos (GuardedRunner)

- **Poll:** 1s (mínimo)
- **Memória:** 500 MiB (Working Set)
- **CPU:** 50% total (em 4 cores = 12.5%/core) sustentada por 10s
- **Latch:** callback `on_block` **síncrono** — invalida saída final **antes** de qualquer `await`
- **Cleanup:** `await client.close()` em `finally` + cancelamento de tasks
- **Timeout shutdown:** 5s — falha explícita se coroutine não cooperar
- **Windows real:** `WindowsBackend` usa `GetProcessMemoryInfo` + `SetPriorityClass(0x00004000)` (idle)
- **Linux/CI:** usa `FakeBackend` nos testes (medíção Windows **não funciona** no Linux)

---

## Proveniência (JSON Sidecar)

```json
{
  "source": "wss://ws.derivws.com/websockets/v3",
  "method": "ticks_history",
  "style": "candles",
  "adjust_start_time": 1,
  "requested_symbol": "R_100",
  "requested_granularity_s": 60,
  "requested_count": 1000,
  "requested_end": "latest",
  "received_count": 950,
  "received_first_epoch": 1760000000,
  "received_last_epoch": 1760000540,
  "collection_utc_ms": 1760000000000,
  "guard_status": "ok",
  "read_only": true,
  "guard_trip_reason": null
}
```

**Sem segredos:** sem token, password, secret, authorization.

---

## Segurança

- **Nenhuma variável de ambiente lida** (não lê `DERIV_API_TOKEN`)
- **Nenhum authorize** — conexão pública direta
- **Nenhum buy/portfolio** — apenas `ping` + `ticks_history`
- **Caminho restrito:** `data/readonly_deriv/` — `Path.resolve().relative_to(allowed_root)` + checagem de symlinks
- **Uma tentativa de rede:** sem retry, falha rápido

---

## Testes (Offline, Fake Backend/Client)

```bash
# Teste específico T67
.venv/bin/pytest tests/test_67_public_capture.py -q

# Suíte completa (timeout 90s)
.venv/bin/pytest -q --timeout=90
```

**Cenários cobertos:**
- ✅ Sucesso completo (fake WS + fake GuardedRunner)
- ✅ Dados inválidos (NaN, OHLC, epoch, ordenação, símbolo, granularidade, count)
- ✅ Falha de recurso **antes** de rede (prioridade, amostragem)
- ✅ CPU trip / cancelamento cooperativo
- ✅ Timeout global fecha conexão
- ✅ Erro de rede **uma tentativa**, sem authorize/buy
- ✅ Secrets env **não lidos**
- ✅ Count/symbol reject
- ✅ Path escape / symlink reject
- ✅ Provenância JSON sem segredos
- ✅ Adaptador legado `get_candles_legacy_adapter` (injeta `DerivClient` fake)

---

## Limitações Conhecidas / Pendências

| Item | Status |
|------|--------|
| Backend Windows real (medição) | **PENDENTE** — não testado no PC alvo |
| Build .exe (PyInstaller) | **NÃO INICIADO** — aguarda decisão do dono |
| Teste de integração real (Deriv WS) | **PENDENTE** — requer IP residencial (HTTP 520 em datacenter) |
| Auto-start / service | **NÃO** — manual apenas |
| Upload / ordem automática | **NÃO** — read-only |

---

## Referências

- `AGENTS.md` — regras duras (sem dinheiro real, sem segredos, sem martingale, licenças)
- `docs/operacao-local.md` — estado operacional do host, escopo mínimo
- `references/deriv-api.md` — protocolo `ticks_history`
- `engine/relay/guarded_runner.py` — `GuardedRunner`, `GuardedRunnerConfig`
- `engine/relay/resource_guard.py` — `ResourceGuard`, `WindowsBackend`, `Sample`
- `engine/storage/db.py` — `connect()`, `insert_candles()`, schema `candles`
- `engine/models.py` — `Candle`

---

## Changelog T67

- **2026-11-06**: Implementação inicial completa (núcleo, CLI, testes, docs)
  - `engine/relay/public_capture.py`
  - `scripts/capture_deriv_public.py`
  - `tests/test_67_public_capture.py`
  - `docs/pc-readonly-capture.md`


## T95 - Candidato portátil 2026-11-07

Pacote curado em portable/build_windows.py: Python embutido oficial3.14.10 x64 + websockets17.4 puro, sem pip/motor/modelos/servidor/conta. Arquivos selecionados do coletor e esquema SQLite mínimo apenas candles; launcher Iniciar.bat manual com escolha de ativo e confirmação SIM antes de conectar. Diagnostico_Offline.bat usa três candles sintéticos temporários sem abrir rede. Ambas janelas ficam abertas para ler resultado. Extração/imports/SQLite/CSV e diagnóstico foram exercitados em pasta com espaços no Linux, não por duplo-clique real Windows.

O launcher de fonte agora funciona sem PYTHONPATH; antes o comando documentado falhava importando engine. O caminho de rede não trunca epoch, não converte bool em preço, não ordena/deduplica nem aceita números não finitos. Uma requisição ticks_history limitada a5000, sem loop de paginação. Granularidades restritas aos valores suportados usuais. Timeout validado antes da guarda. CSV da captura atual e JSON usam temporário+rename; SQLite mantém histórico. Não há transação única entre banco/CSV/JSON: se uma etapa falhar, as anteriores podem existir; não considerar arquivos antigos como nova captura.

Saída: candles_ATIVO_60s.db, .csv e .provenance.json em data/readonly_deriv. O último candle pode estar aberto. Não é estratégia nem aprovação de trade. Guarda continua500MiB/50%CPU sustentada10s por polling1s. Não é hardcap Windows nem medição no PC alvo. O pacote não altera startup, registro ou Python instalado e não exige administrador. Se antivírus/política corporativa bloquear, parar, nunca desativar proteção.

Build reproduzível (arquivos oficiais obtidos e hashes conferidos antes):
python portable/build_windows.py --python-zip python-3.14.10-embed-amd64.zip --wheel websockets-17.4-py3-none-any.whl --out Omni-Coletor-Deriv-Windows64-candidato.zip

Fontes dos binários/hashes: https://www.python.org/downloads/release/python-31410/ e https://pypi.org/pypi/websockets/17.4/json . Licenças incluídas no ZIP. Nenhum segredo/arquivo de configuração/ambiente do projeto é empacotado. Ainda NÃO houve execução Windows, conexão real Deriv, instalação ou entrega no PC. Não chamar .exe próprio pronto: é Python.exe oficial dentro do ZIP, não build PyInstaller. ZIP só vai ao usuário após revisão/aviso do responsável pela entrega.

## Evidencia real07/11,15:48-15:52 e rota oficial alternativa

PC: diagnostico unico ws.derivws.com app_id1089 => HTTP520/InvalidStatus,
proxy_configuredfalse, connectedfalse, sem dados. O dono autorizou UMcomparativo
Codespace para endpoint publico documentado novo, semapp_id/payload/token/retry.
ws.binaryws.com/websockets/v3 => HTTP520em5.399s,07/11 18:48:25.529583UTC,
semproxy, semconexao estabelecida, sem dado gravado. Nao repetir PC/nuvem em loop.
520 e inconclusivo: nao comprovaIP/regiao/app_id ou culpa exclusiva do programa.
https://developers.deriv.com/docs/workflows
https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-5xx-errors/error-520/
Status publico mostrava manutencao cTrader/TradingView, nao incidenteAPIOptions
identificado. Nao atribuir esses520aessa manutencao sem confirmacao.
https://status.deriv.systems/

Autorizado login/uso demo somente-leitura. Browser oficial ja tinha sessao do
proprietario; nao precisou senha nova. Demo10.000USD, sem nenhuma ordem. Grafico
realR_100foi selecionado no menu Volatility100Index,1m,Candle; candles/preco
pintaram na tela, comprovando visualizacao oficial, nao conectorWS proprio.
https://dtrader.deriv.com/?chart_type=candle&interval=1m&symbol=R_100&trade_type=rise_fall

Menu Download oferece PNGouCSVexplicitamente como historico de dados. CSVclicado
uma vez mas bytes/arquivo nao ficaram acessiveis nessa sessao. Export ainda NAO
validado: falta obter arquivo, conferir cabecalho, UTC, OHLC, identidade R_100,
granularidade60, ordenacao, gaps e excluir ultimo candle em formacao. Nao gerar
adaptador com schema inventado. Seobtido, fonte e exportsiteoficial, nao captura
API direta nem prova collectorPC. Nao instala OCR/appextra noPChost.
