++ # Runbook — Deploy e Operação na Nuvem Grátis (Render + Turso + Painel)
++
++ ## Visão geral
++ - **Nuvem grátis:** Render (750h/mês, 512MB RAM, disco efêmero) + Turso (5GB SQLite).
++ - **Local (PC empresa):** ponte Deriv (.exe manual, sem auto-start), reconexão automática com backoff.
++ - **Painel:** Next.js PWA hospedado no Render (mesmo serviço ou separado).
++ - **Regra de ouro:** **NUNCA** commitar segredos. Tokens/keys **apenas** em variáveis de ambiente do provedor (Render Secrets, Turso auth token).
++
++ ---
++
++ ## 1) Deploy passo a passo
++
++ ### 1.1 Preparar banco no Turso (antes do deploy do motor)
++ 1. Criar conta em https://turso.tech (sem cartão).
++ 2. `turso db create omnidayt` → anote **database URL** (ex: `libsql://omnidayt-xyz.turso.io`).
++ 3. `turso db tokens create omnidayt` → anote **auth token** (começa com `eyJ...`).
++ 4. Guardar os dois valores — vão para **Render Environment Variables** como segredos.
++
++ ### 1.2 Preparar repositório (GitHub)
++ 1. Push do código para repo privado no GitHub.
++ 2. **Não** commitar `.env`, `.env.local`, `*.db`, `*.db-*`, `secrets.*`, `*.key`.
++ 3. Verificar se `requirements.txt` e `requirements-cloud.txt` estão no root.
++
++ ### 1.3 Criar serviço no Render (Web Service)
++ 1. New → Web Service → conectar repo GitHub.
++ 2. Configuração:
++    - **Name:** `omnidayt-engine`
++    - **Region:** Oregon (US West) ou Frankfurt (EU) — mais perto da Deriv.
++    - **Runtime:** Python 3.12
++    - **Build Command:** `pip install -r requirements-cloud.txt`
++    - **Start Command:** `gunicorn -k uvicorn.workers.UvicornWorker -w 2 -b 0.0.0.0:$PORT engine.api.main:app`
++    - **Plan:** Free (512MB RAM, 750h/mês).
++ 3. **Environment Variables** (Settings → Environment → Add):
++    | Key | Value | Secret? |
++    |-----|-------|---------|
++    | `TURSO_DATABASE_URL` | `libsql://omnidayt-xyz.turso.io` | **Sim** |
++    | `TURSO_AUTH_TOKEN` | `eyJ...` | **Sim** |
++    | `DERIV_APP_ID` | (seu app_id Deriv) | **Sim** |
++    | `DERIV_API_TOKEN` | (token demo Deriv) | **Sim** |
++    | `NIM_API_KEY` | (chave NVIDIA NIM) | **Sim** |
++    | `NIM_API_URL` | `https://integrate.api.nvidia.com/v1` | Não |
++    | `ENVIRONMENT` | `production` | Não |
++    | `LOG_LEVEL` | `INFO` | Não |
++    | `BRIDGE_RECONNECT_MAX_SECONDS` | `300` | Não |
++    | `HEALTH_CHECK_INTERVAL_SECONDS` | `30` | Não |
++ 4. **Save & Deploy**. Aguardar build + saúde.
++
++ ### 1.4 Configurar pinger (evitar sleep do Render Free)
++ - Render Free dorme após 15 min sem tráfego HTTP.
++ - Criar job em **cron-job.org** (grátis, sem cartão):
++    - URL: `https://seu-app.onrender.com/health`
++    - Schedule: a cada 10 minutos (`*/10 * * * *`)
++    - Timeout: 30s
++ - Alternativa: GitHub Actions cron (`.github/workflows/ping.yml`) chamando `/health`.
++
++ ### 1.5 Deploy do Painel (PWA Next.js)
++ Opção A — mesmo serviço Render (monorepo):
++ 1. `output: 'standalone'` em `next.config.js`.
++ 2. Build command estendido: `cd panel && npm ci && npm run build && cd .. && pip install -r requirements-cloud.txt`
++ 3. Start command: script que roda `gunicorn` + `node panel/standalone/server.js` (via `honcho` ou `supervisord`).
++
++ Opção B — serviço separado (recomendado para isolar RAM):
++ 1. New → Static Site → conectar repo.
++ 2. Build: `cd panel && npm ci && npm run build`
++ 3. Publish: `panel/out` (se `output: 'export'`) ou `panel/.next/standalone` + custom server.
++ 4. Env vars: `NEXT_PUBLIC_API_URL=https://seu-app.onrender.com`
++
++ ---
++
++ ## 2) Variáveis e segredos — onde cada um vive
++
++ | Variável | Onde | Obrigatória | Notas |
++ |----------|------|-------------|-------|
++ | `TURSO_DATABASE_URL` | Render Secret | Sim | `libsql://...` |
++ | `TURSO_AUTH_TOKEN` | Render Secret | Sim | Token JWT do Turso |
++ | `DERIV_APP_ID` | Render Secret | Sim | App ID da Deriv (demo) |
++ | `DERIV_API_TOKEN` | Render Secret | Sim | Token demo (is_virtual=1) |
++ | `NIM_API_KEY` | Render Secret | Sim | Chave NVIDIA NIM |
++ | `NIM_API_URL` | Render Env | Não | Default NIM |
++ | `ENVIRONMENT` | Render Env | Não | `production` |
++ | `LOG_LEVEL` | Render Env | Não | `INFO` ou `DEBUG` |
++ | `BRIDGE_RECONNECT_MAX_SECONDS` | Render Env | Não | Backoff máx da ponte |
++ | `HEALTH_CHECK_INTERVAL_SECONDS` | Render Env | Não | Intervalo /health |
++ | `NEXT_PUBLIC_API_URL` | Render Env (painel) | Sim | URL do motor |
++
++ **NUNCA** colocar no repo: `.env`, `.env.*`, `*.db`, tokens, chaves.
++
++ ---
++
++ ## 3) Verificação pós-deploy
++
++ ### 3.1 Health check básico
++ ```bash
++ curl -s https://seu-app.onrender.com/health | jq .
++ # Esperado: {"status":"ok","version":"...","db":"connected","bridge":"connected|disconnected","ts":"..."}
++ ```
++
++ ### 3.2 Status detalhado
++ ```bash
++ curl -s https://seu-app.onrender.com/status | jq .
++ # Esperado: JSON com motor, risco, ponte, banco, uptime, RAM, últimos sinais
++ ```
++
++ ### 3.3 Checklist de validação
++ - [ ] `/health` retorna `200` e `status: "ok"`.
++ - [ ] `/status` mostra `db: "connected"` (Turso).
++ - [ ] `/status` mostra `bridge: "connected"` (se ponte local aberta) ou `disconnected` (esperado se .exe fechado).
++ - [ ] Logs do Render mostram `INFO  Starting engine...` sem erros de import.
++ - [ ] Painel carrega e mostra status "Conectado" ao motor.
++ - [ ] Pinger (cron-job.org) registra sucesso nos últimos 10 min.
++
++ ---
++
++ ## 4) Rotinas operacionais
++
++ ### 4.1 Retenção de dados (Tarefa 39)
++ - **Onde:** job agendado no motor (APScheduler) ou GitHub Actions cron.
++ - **Quando:** diário às 03:00 UTC (baixo tráfego).
++ - **O que faz:**
++    - `ticks`: apagar > 14 dias (config `TICKS_RETENTION_DAYS=14`).
++    - `candles_1m`: manter para sempre (compactar em parquet mensal opcional).
++    - `journal`: manter para sempre (auditoria).
++    - `outbox_local` (ponte): limpar > 7 dias processados.
++ - **Como rodar manual:**
++    ```bash
++    curl -X POST https://seu-app.onrender.com/admin/retention/run \
++      -H "Authorization: Bearer $ADMIN_TOKEN"
++    ```
++ - **Verificação:** logs mostram `Deleted N ticks, M outbox rows`.
++
++ ### 4.2 Backup do banco (Tarefa 44)
++ - **Onde:** Turso tem replicação nativa; backup adicional via script.
++ - **Quando:** diário às 04:00 UTC (após retenção).
++ - **Como (script `scripts/backup_turso.sh`):**
++    ```bash
++    #!/bin/bash
++    set -euo pipefail
++    DATE=$(date +%F)
++    turso db shell omnidayt ".backup /tmp/omnidayt-$DATE.db"
++    gzip /tmp/omnidayt-$DATE.db
++    # Upload para R2/S3/GCS (configure bucket + credenciais)
++    # rclone copy /tmp/omnidayt-$DATE.db.gz remote:omnidayt-backups/
++    ```
++ - **Retenção de backups:** 30 dias (config `BACKUP_RETENTION_DAYS=30`).
++ - **Teste de restore:** mensal — rodar `turso db shell omnidayt ".restore /path/to/backup.db"` em DB de teste.
++
++ ---
++
++ ## 5) Quando a ponte do PC cair (tolerância — Tarefas 40/41)
++
++ ### 5.1 Comportamento esperado
++ - Motor na nuvem **não falha**; entra em modo **coleta pausada**.
++ - `/health` retorna `bridge: "disconnected"` mas `status: "ok"`.
++ - Votos dos agentes continuam (baseados em candles/indicadores já no banco).
++ - **Ordens NÃO são enviadas** — executor aguarda ponte voltar (outbox transacional).
++ - Reconexão automática: backoff exponencial (1s, 2s, 4s, 8s... máx `BRIDGE_RECONNECT_MAX_SECONDS=300`).
++
++ ### 5.2 Checklist de diagnóstico (ponte offline > 5 min)
++ 1. Verificar no Render logs: `WARN  Bridge disconnected, retrying in Xs`.
++ 2. No PC da empresa: janela do .exe aberta? Processo `omnidayt-bridge.exe` rodando?
++ 3. `netstat -an | findstr :8765` (porta WebSocket local) — porta aberta?
++ 4. Firewall/antivírus bloqueou? (regra de saída TCP 443 + WS local).
++ 5. Internet do escritório caiu? Testar `ping 8.8.8.8`.
++
++ ### 5.3 Ações de recuperação
++ - **Ponte fechada acidentalmente:** reabrir .exe (duplo clique). Reconexão automática em ≤ 300s.
++ - **Ponte travada:** fechar janela (X) → aguardar 5s → reabrir .exe.
++ - **PC reiniciou / energia:** dono deve reabrir .exe manualmente (SEM auto-start).
++ - **Rede empresa bloqueou WS:** levar para TI liberar `wss://*.derivws.com` + porta local 8765.
++ - **Se ponte não volta em 1h:** alerta no painel + log `ERROR  Bridge offline > 1h` — investigar.
++
++ ---
++
++ ## 6) Limites e sinais de alerta
++
++ ### 6.1 Limites do plano grátis (Render Free)
++ | Recurso | Limite | Ação ao atingir 80% |
++ |---------|--------|---------------------|
++ | Horas/mês | 750h (≈ 24/7 sem folga) | Desligar painel separado; consolidar em 1 serviço |
++ | RAM | 512MB | Otimizar: `gunicorn -w 1`, desativar debug, compactar logs |
++ | CPU | Compartilhado | Reduzir frequência de ticks (ex: 5s em vez de 2s) |
++ | Banda | 100GB/mês | Monitorar; painel PWA em cache (service worker) |
++ | Disco | Efêmero (zera no deploy) | **Nunca** gravar estado em disco local — só Turso |
++
++ ### 6.2 Limites do Turso Free
++ | Recurso | Limite | Alerta |
++ |---------|--------|--------|
++ | Storage | 5GB | > 4GB (80%) → rodar retenção/limpeza |
++ | Leituras/mês | ~1 bi | Quase impossível estourar |
++ | Escritas/mês | ~1 bi | Idem |
++
++ ### 6.3 Sinais de alerta (monitorar no painel / logs)
++ - 🔴 **CRÍTICO:** `/health` falha (5xx, timeout, `status != "ok"`).
++ - 🔴 **CRÍTICO:** `bridge: "disconnected"` > 1 hora.
++ - 🟡 **ATENÇÃO:** RAM > 400MB (80% de 512MB) por > 10 min.
++ - 🟡 **ATENÇÃO:** CPU média > 70% por > 15 min.
++ - 🟡 **ATENÇÃO:** Turso storage > 4GB.
++ - 🟡 **ATENÇÃO:** Horas Render > 600h/mês (80%).
++ - 🟢 **INFO:** Deploy realizado, retenção rodou, backup OK.
++
++ ### 6.4 Como escalar (se precisar sair do free)
++ 1. Render: plano **Starter** ($7/mês) — 512MB sem sleep, 0h limit, disco persistente.
++ 2. Turso: plano **Scaler** ($29/mês) — 100GB, sem limites de leitura/escrita.
++ 3. Neon Free (Postgres) como alternativa se outgrow Turso.
++
++ ---
++
++ ## 7) Referências rápidas
++
++ - Arquitetura: `docs/arquitetura-nuvem-local.md`
++ - Operação local: `docs/operacao-local.md`
++ - Tarefa 39 (retenção): `tasks/task_39_retention.md`
++ - Tarefa 40/41 (ponte/tolerância): `tasks/task_40_bridge.md`, `tasks/task_41_tolerance.md`
++ - Tarefa 44 (backup): `tasks/task_44_backup.md`
++ - AGENTS.md (regras duras): raiz do repo
++
++ ---
++
++ *Documento vivo — atualizar a cada mudança de arquitetura, provedor ou regra de operação.*
