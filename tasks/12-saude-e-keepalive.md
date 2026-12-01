# Tarefa 12 — Saúde do motor (/health) e keep-alive no Render

## Objetivo

Manter o motor acordado 24h no plano Free do Render, sem ninguém precisar lembrar de nada: um endpoint `GET /health` no próprio processo do motor e dois pingers externos gratuitos configurados uma única vez pelo dono.

## Contexto verificado (fontes oficiais, 2026-11-05)

- O Render derruba um web service Free após **15 min sem tráfego de entrada** (requests HTTP e mensagens WebSocket de conexões **iniciadas por clientes** contam; o WebSocket que o motor abre para a Deriv é tráfego de saída e **não** segura o serviço). Ao receber tráfego, ele liga de novo em ~1 minuto. Fonte: https://render.com/docs/free
- **750 horas grátis por mês por workspace.** Um serviço acordado 24/7 consome 720-744 h/mês: cabe **exatamente um** serviço Free. Um segundo serviço Free no mesmo workspace estoura o limite e o Render suspende **todos** até o dia 1º. O Render avisa por e-mail ao se aproximar do limite.
- Requests para `/robots.txt` **não** acordam o serviço — nunca apontar monitor para esse caminho.
- O filesystem é efêmero: spin-down ou redeploy **apaga o SQLite local**. O keep-alive 24/7 também protege o histórico de ticks até haver backup fora do Render.
- A documentação do Render **não proíbe nem endossa** pings de keep-alive. O caminho suportado para nunca dormir é plano pago; no Free, monitor de uptime é a prática padrão e aceita.
- Pingers: UptimeRobot Free = 50 monitores, intervalo de 5 min, sem cartão (https://uptimerobot.com/pricing/). cron-job.org = grátis, até 1 execução/minuto (https://cron-job.org/en/faq/). GitHub Actions **rejeitado** como pinger: cron mínimo de 5 min com atrasos e desistências em horário de pico, e workflows agendados são desativados após 60 dias sem atividade em repos públicos (https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows).

## Arquivos que você pode criar/alterar

- `engine/health.py` (criar)
- `engine/orchestrator.py` (alterar: subir o servidor de saúde junto do laço principal)
- `render.yaml` (criar, blueprint do Render)
- `references/hospedagem.md` (criar, guia de deploy + pingers para o dono)
- `tests/test_12_health.py` (criar, com `fastapi.testclient`)

Não toque em mais nada.

## Implementação exata

### `engine/health.py`

```python
class HealthReporter:
    def __init__(self, stale_after_s: float = 120.0) -> None: ...
    started_at: float          # time.time() no __init__
    last_activity_at: float    # atualizado por touch()
    ws_connected: bool         # atualizado pelo motor
    mode: str                  # "OBSERVE" | "SUGGEST" | "AUTONOMOUS_DEMO"
    def touch(self) -> None: ...                 # chamar a cada tick/ciclo
    def set_ws(self, connected: bool) -> None: ...
    def is_stale(self) -> bool: ...              # (time.time() - last_activity_at) > stale_after_s

def build_app(reporter: HealthReporter) -> FastAPI: ...
```

Endpoints (sem autenticação, sem lógica pesada, sem ler o banco):

- `GET /health`:
  - saudável: HTTP 200 `{"status": "ok", "uptime_s": int, "ws_connected": bool, "mode": str, "last_activity_age_s": float}`
  - `reporter.is_stale()` ou `ws_connected is False`: HTTP 503 `{"status": "stale", ...mesmos campos...}`
- `GET /`: HTTP 200 texto puro `OmniDayT ok` (alvo simples para monitor e teste manual no navegador).

### Integração no `engine/orchestrator.py`

- No arranque do motor, crie um `HealthReporter`, suba uvicorn **na mesma event loop** como task asyncio:
  `config = uvicorn.Config(build_app(reporter), host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), log_level="warning")` e `asyncio.create_task(uvicorn.Server(config).serve())`.
- Chame `reporter.touch()` a cada tick recebido e `reporter.set_ws(...)` nos eventos de conexão/queda do `DerivClient`.
- Porta: o Render injeta `PORT`; local cai no 8000. Nada de porta fixa.

### `render.yaml` (raiz)

```yaml
services:
  - type: web
    name: omnidayt-engine
    runtime: python
    plan: free
    buildCommand: pip install -r requirements.txt
    startCommand: python -m engine.orchestrator
    healthCheckPath: /health
    autoDeploy: true
```

### `references/hospedagem.md`

Guia em PT-BR para o dono, uma única vez, sem nada para lembrar depois:

1. Criar o web service no Render a partir deste repo (o blueprint acima preenche tudo; plano Free, sem cartão).
2. Anotar a URL pública `https://seu-app.onrender.com`.
3. Pinger principal — UptimeRobot (grátis, sem cartão): monitor tipo HTTP(s), URL `.../health`, intervalo 5 min, alerta por e-mail do dono.
4. Pinger reserva — cron-job.org (grátis): job a cada 10 min na mesma URL `.../health`.
5. Avisos obrigatórios no guia: nunca apontar monitor para `/robots.txt`; o serviço consome 720-744 das 750 h grátis (não criar segundo serviço Free no workspace); spin-down/redeploy apaga o SQLite local; se os dois pingers falharem, o motor dorme após 15 min e acorda sozinho no próximo ping (perda: ~1 min de ticks + ticks do período dormido).

## Não faça

- Não faça o motor se auto-pingar: tráfego de saída não conta para o Render e pode enquadrar no limite de "tráfego iniciado pelo serviço".
- Não use GitHub Actions como pinger (instável em horário cheio; desativa após 60 dias sem atividade).
- Não exponha token, dados de conta ou o banco no `/health`.
- Não adicione dependências: FastAPI e uvicorn já estão na stack.

## Critério de pronto

1. `.venv/bin/pytest tests/test_12_health.py -q` passa: (a) 200 com payload completo quando `touch()` recente e `ws_connected=True`; (b) 503 quando parado > `stale_after_s`; (c) 503 quando `ws_connected=False`; (d) `GET /` devolve 200.
2. `.venv/bin/pytest -q` sem erros de coleta.
3. `render.yaml` válido na raiz e `references/hospedagem.md` com os 5 passos.
4. `PROGRESS.md` atualizado: tarefa 12 `concluída` + nota de 2 linhas; pendência do dono: executar os passos 1-4 de `references/hospedagem.md`.
