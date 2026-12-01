# Plano de empacotamento .exe local (PC empresa) — Omni Day Trade

**Data:** 06/11/2026 | **Status:** plano (não implementado) | **Decisão do dono:** .exe manual, duplo clique, **SEM auto-start**.

---

## 1. Objetivo


---

## 2. Ferramenta: PyInstaller `--onefile`

| Item | Detalhe |
|------|---------|
| Comando base | `pyinstaller --onefile --name omni-bridge src/bridge/main.py` |
| Python alvo | 3.12 (mesmo da nuvem) |
| Build | **No Windows** (GitHub Actions `windows-latest` ou PC do dono). Cross-build Linux→Windows **não funciona** com PyInstaller. |
| RAM alvo | **≤ 150 MB** (processo único, prioridade BelowNormal). |
| CPU alvo | **< 2% média**; picos curtos só no handshake/reconexão. |
| Prioridade | `BelowNormal` (Windows) / `nice 10` (Linux) — não atrapalha planilhas/ERP. |
| Inicialização | **Manual** (duplo clique). Enquanto aberto: reconexão exponencial (1s, 2s, 4s, 8s, max 60s). |
| Descompactação | Primeira execução extrai em `%TEMP%/_MEIxxxx` (normal do onefile). |

---

## 3. O que ENTRA no .exe (ponte mínima)

| Componente | Arquivo(s) | Função |
|------------|------------|--------|
| Cliente Deriv WebSocket | `engine/data/deriv_client.py` (adaptado) | Conecta em `wss://ws.derivws.com/websockets/v3`, autentica com token demo, assina ticks de 3 símbolos, recebe `proposal`/`buy`/`sell`. |
| Relay bidirecional | `src/bridge/relay.py` | Recebe ticks → envia para nuvem (wss autenticado); recebe ordens da nuvem → encaminha à Deriv; ACK/NACK com idempotência. |
| Outbox SQLite local | `src/bridge/outbox.py` | Tabela `outbox(id, payload, created_at, sent_at, retries)` — grava ordem antes de enviar; reenvia pendentes na reconexão. |
| Reconexão com backoff | `src/bridge/reconnect.py` | Loop assíncrono: conecta → `authorize` → verifica `is_virtual == 1` → assina ticks → heartbeats; em falha, backoff + retry. |
| Health / logs rotativos | `src/bridge/health.py` | Log em `logs/bridge-YYYYMMDD.log` (rotação 7 dias, ≤ 100 MB total). Métricas: latência ws, ticks/s, fila outbox, última reconexão. |
| Configuração | `.env` **ao lado do .exe** (não embutido) | `DERIV_API_TOKEN`, `BRIDGE_CLOUD_WSS`, `BRIDGE_AUTH_TOKEN`, `LOG_LEVEL`. Token **nunca** dentro do binário. |
| Prioridade de processo | `src/bridge/priority.py` | `psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)` no Windows. |

**Dependências Python permitidas** (fixas em `requirements-bridge.txt`):
- `websockets>=12.0`
- `aiohttp>=3.9` (para health HTTP opcional)
- `python-dotenv>=1.0`
- `psutil>=5.9`
- `pydantic>=2.7`, `pydantic-settings>=2.3`

---

## 4. O que NÃO ENTRA (fica na nuvem)

| Componente | Motivo |
|------------|--------|
| Orquestrador / motor de decisão | CPU/RAM altos; roda 24/7 no Render (512 MB). |
| Painel PWA (Next.js) | Servido estaticamente pelo FastAPI na nuvem; celular só acessa HTTPS. |
| Agentes LLM (Nemotron, fallback) | Processamento na API externa (NVIDIA NIM via fcc). |
| SQLite de ticks/candles/journal | Banco único no Turso (nuvem); ponte só tem outbox minúsculo. |
| Coleta/agregação de candles | Feita no motor na nuvem a partir dos ticks que a ponte envia. |

---

## 5. Regra dura empresa (PC da empresa)

> **Em qualquer execução no PC da empresa: fazer SOMENTE o necessário para o Omni Day Trade. Proibido vasculhar a empresa ou a rede interna (há servidores internos): não abrir pastas fora do projeto, não varrer rede, arquivos de outras pessoas ou outros dispositivos.**

Aplicação prática no .exe:
- **Caminho de trabalho:** apenas a pasta onde o .exe está (ex.: `C:\Users\Dono\OmniBridge\`).
- **Arquivos criados:** `logs/`, `bridge.db` (outbox), `.env` (lido, não escrito).
- **Rede:** **apenas** `wss://ws.derivws.com` (Deriv) + `wss://<cloud-host>/bridge` (nuvem). **Nenhum** outro host, porta, broadcast, descoberta de rede, UPnP, mDNS, scanner de porta.
- **Processos:** não lista processos, não lê registro do Windows, não acessa WMI, não toca em `C:\Windows`, `Program Files`, pastas de outros usuários.
- **Telemetria:** zero. Logs só locais, não enviados a terceiros.

---

## 6. Assinatura / Antivírus (falso positivo)

| Risco | Mitigação |
|-------|-----------|
| SmartScreen "Windows protegeu seu PC" | **Assinar com certificado EV** (custo ~US$ 200–300/ano; DigiCert, Sectigo, GlobalSign). Sem EV, o .exe "desconhecido" sempre alerta. |
| AV corporativo bloqueia (empresa) | 1) Certificado EV + reputação; 2) Pedir à TI da empresa **allowlist por hash SHA-256** do .exe assinado; 3) Entregar ao dono o hash no `RELEASES.md` para conferir. |
| PyInstaller onefile = "empacotador suspeito" | Manter build **reprodutível** (GitHub Actions + `pyinstaller --onefile --clean --noconfirm`); publicar `dist/omni-bridge.exe` + `SHA256SUMS` no release privado. |
| Falso positivo heurístico (extrai em `%TEMP%`) | Inevitável no onefile. Alternativa futura: **PyInstaller `--onedir` + Inno Setup** (instalador assinado) — maior, mas evita extração temporária. Para agora: onefile + EV + hash. |

**Check de assinatura (dono roda no PowerShell):**
```powershell
Get-AuthenticodeSignature .\omni-bridge.exe | Select-Object Status, SignerCertificate, TimeStamperCertificate
# Status deve ser "Valid" e SignerCertificate = "Omni Day Trade"
```

---

## 7. Checklist de instalação manual (pelo dono)

> **Pré-requisitos:** Windows 10/11 64-bit, 4 GB RAM livres, 500 MB disco, internet.

| Passo | Ação | Verificação |
|-------|------|-------------|
| 1 | Baixar `omni-bridge.exe` + `SHA256SUMS` do release privado (GitHub Releases ou Drive do dono). | `Get-FileHash .\omni-bridge.exe -Algorithm SHA256` confere com o arquivo. |
| 2 | Criar pasta `C:\OmniBridge\` (ou onde quiser) e colocar o `.exe` lá. | Pasta só do dono, sem espaços no caminho. |
| 3 | Criar `.env` na **mesma pasta** (copiar de `.env.example.bridge`):<br>`DERIV_API_TOKEN=demo_xxxxx`<br>`BRIDGE_CLOUD_WSS=wss://seu-app.onrender.com/bridge`<br>`BRIDGE_AUTH_TOKEN=token_gerado_na_nuvem`<br>`LOG_LEVEL=INFO` | Token **demo** (`is_virtual==1`). Nuvem já deployada e rodando. |
| 4 | (Opcional) Pedir à TI da empresa allowlist do hash SHA-256 assinado. | Se TI bloquear, não roda — resolver antes. |
| 5 | Duplo clique no `omni-bridge.exe`. | Abre console; log mostra `INFO:bridge:connecting to wss://ws.derivws.com...` → `INFO:bridge:authorized (virtual=1)` → `INFO:bridge:subscribed ticks [R_10,R_25,R_50]`. |
| 6 | Verificar no painel na nuvem (PWA): status "Ponte: CONECTADA", ticks chegando. | Painel mostra latência < 500 ms, 0 ticks perdidos. |
| 7 | Para parar: `Ctrl+C` no console ou fechar a janela. | Outbox faz flush automático; reconexão para. |
| 8 | Atualização: baixar novo `.exe`, substituir, repetir passo 5. | Versão no log: `INFO:bridge:version=0.1.0`. |

---

## 8. Próximos passos (quando dono decidir implementar)

1. Criar `src/bridge/` com os 5 módulos da seção 3.
2. `requirements-bridge.txt` + `scripts/build_bridge_exe.ps1` (Windows) / `.github/workflows/build-bridge.yml` (GitHub Actions `windows-latest`).
3. Testar no PC do dono: conexão Deriv OK, relay nuvem OK, outbox persiste em crash/reabertura.
4. Comprar certificado EV → assinar no pipeline → publicar release com hash.
5. Documentar em `docs/operacao-local.md` (seção "Ponte .exe") .

---

## 9. Referências

- `docs/arquitetura-nuvem-local.md` — decisões de arquitetura, metas RAM/CPU, regra empresa.
- `docs/operacao-local.md` — Fase 0/1/2, regra "sem auto-start", token demo obrigatório.
- `AGENTS.md` — regras duras (sem dinheiro real, sem segredos, sem martingale, licenças, empresa).

---

**Fim do plano.** Implementação só com nova tarefa numerada.

DOC46 OK
Resumo:
- .exe onefile PyInstaller (~80-150 MB, ≤150 MB RAM, <2% CPU) roda só ponte Deriv + outbox SQLite.
- Regra empresa: pasta única, rede só Deriv+nuvem, zero vasculhamento.
- Assinatura EV + hash SHA-256 para evitar SmartScreen/AV corporativo.
- Instalação manual: baixar → pasta → .env ao lado → duplo clique → conferir no painel.
