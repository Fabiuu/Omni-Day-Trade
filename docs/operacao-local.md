# Operação local / híbrida — Omni Day Trade

**Por que existe este documento:** a Deriv (via Cloudflare) recusa conexões
de IPs de datacenter (HTTP 520 observado no Cloud Shell e no Codespace,
06/11/2026). O PC residencial do dono é o caminho validável para a conexão
Deriv. decisão registrada: rodar o máximo em nuvem e só o que não
funciona em nuvem (a conexão Deriv) local.

Revisado pelo Codex (sessão de consulta 06/11) — correções incorporadas.

## O que já funciona sem mudança nenhuma

O motor inteiro é agnóstico de máquina: todo endpoint é configurável por
`.env` (`engine/config.py`). Não há nada preso ao Cloud Shell/Codespace.
**O modo local já existe** — é o mesmo repo, rodado no PC.

## Fase 0 — empacotamento Windows sem WSL (PLANO — aguardando decisão do dono)

decisão registrada: NADA de instalar Ubuntu/WSL2 agora. Ele quer
um **executável (.exe) para baixar e abrir**, com tudo dentro (motor +
painel), sem instalar nada à mão. O PC disponível é o da EMPRESA (empresa),
Windows, que **não fica ligado 24/7**. Prioridade dele: terminar o projeto
na nuvem primeiro e testar no PC depois. Abaixo, só estudo/plano.

### Caminho recomendado: PyInstaller onefile

- `pyinstaller --onefile` gera um único .exe com CPython embutido +
  dependências. O motor abriria um atalho: sobe o orchestrator OBSERVE +
  FastAPI servindo o **painel PWA como arquivos estáticos** (build do
  Next.js exportado dentro do pacote), tudo em 127.0.0.1:<porta>.
- **numba/pandas-ta:** numba 0.61.x TEM wheel win_amd64 para Python 3.12 —
  instala e empacota SEM compilador. O custo é tamanho (llvmlite/numpy/
  pandas: pacote final estimado em 300–600 MB) e ajustes de hidden imports.
  pandas-ta é puro Python.
- **Limitações conhecidas:** SmartScreen/antivírus costumam bloquear ou
  alertar .exe não assinado (em PC de empresa, a TI pode bloquear de vez —
  ver "Ponto de atenção" nos docs de operação); primeira execução mais lenta
  (descompacta em %TEMP%); atualização = baixar novo .exe.
- **Alternativas avaliadas e descartadas:** Docker Desktop (exige backend
  WSL2/Hyper-V — fora do requisito "sem WSL"); pacote Python embeddable +
  .bat (mesma ideia do PyInstaller, menos polido); Inno Setup instalando
  Python (vira "instalador", contra o pedido de "só abrir").
- **Token:** o .exe leria o `.env` ao lado dele (token demo digitado pelo
  dono na hora) — nada de segredo embutido no binário.
- **Implementação (quando ele decidir):** tarefa nova: spec + build no
  Codespace (PyInstaller cross-build NÃO funciona Linux→Windows; precisa
  GitHub Actions Windows runner gratuito no repo privado ou do próprio PC)
  + testes de fumaça do .exe + export estático do painel.

## Fase 1 — rodar o motor no PC, caminho manual (SUSPENSO por ora — pedido 12:40)

**Use WSL2 (Ubuntu). NÃO use Windows nativo** (Git Bash/PowerShell): o
`numba` (dependência do `pandas-ta`) costuma exigir compilação no Windows
nativo; no WSL2 instala limpo via wheel manylinux.

### Lista de instalação no PC (Windows 11), na ordem

```powershell
# 1. PowerShell como Administrador:
wsl --install -d Ubuntu
# Reiniciar o Windows quando pedido.
```

```bash
# 2. No terminal Ubuntu (WSL2):
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3.12 python3.12-venv python3.12-dev git curl

# 3. Clonar e preparar:
git clone https://github.com/Fabiuu/Omni-Day-Trade && cd OmniDayT
bash scripts/setup.sh

# 4. Testar o IP ANTES de tudo (sem token, sem ordem):
.venv/bin/python scripts/test_deriv_connection.py
# Esperado: "RESULTADO: conexão com a Deriv FUNCIONA a partir deste IP."
# Se 520/403/Cloudflare: aquele IP também é recusado - avisar o assistente.

# 5. Preencher o .env (TODAS estas variáveis):
#    DERIV_API_TOKEN = token da CONTA DEMO (escopos Read+Trade)
#    AI_PROVIDER / AI_API_KEY / AI_MODEL_CHEAP / AI_MODEL_STRONG
#    (sem elas o motor loga erro de IA mesmo em modo OBSERVE)

# 6. Suite completa (fora de sandbox, sem os 5 erros de bind):
.venv/bin/pytest -q

# 7. Motor em modo OBSERVE:
.venv/bin/python -m engine.orchestrator
```

### IA do motor no PC (duas opções)

- **Opção A (recomendada, mantém Nemotron + fallback):** rodar o proxy fcc
  no WSL2 — `curl -LsSf https://astral.sh/uv/install.sh | sh`, depois
  `uv tool install` do free-claude-code (pin d35a0a4) e `fcc-server` em
  background com o `~/.fcc/.env` (mesmas chaves; cópia está no Drive privado
  do dono, pasta OmniDayT-reconfig). No `.env` do motor:
  `AI_PROVIDER=openai`,
  `AI_API_BASE_URL=http://127.0.0.1:8082/v1/chat/completions`,
  `AI_API_KEY=<token local do fcc>`,
  `AI_MODEL_CHEAP=nvidia_nim/nemotron-3-ultra`,
  `AI_MODEL_STRONG=nvidia_nim/nemotron-3-ultra`.
- **Opção B (mais simples, sem Nemotron):** provedor direto, ex.:
  `AI_PROVIDER=groq`, `AI_API_KEY=...`, modelos llama. Menos uma peça móvel,
  mas perde o Nemotron e o fallback encadeado do fcc.

O que continua em nuvem nesta fase: desenvolvimento (Codespace + Codex) e
todo o trabalho do assistente.

## Fase 2 — híbrido de verdade (SÓ se o PC não puder ficar ligado)

Desenho mínimo proposto (NÃO implementado — exige mudança de arquitetura e
decisão do dono): conector Deriv local (um processo no PC roda o
`DerivClient` e retransmite ticks/candles via canal wss autenticado) e o
resto do motor na nuvem.

Armadilhas reais mapeadas pelo Codex no código atual:

1. **Estado dividido:** hoje o SQLite é a fonte única da verdade; no
   híbrido vira dois bancos (PC + nuvem) ou um remoto — redesign de
   `storage/db.py`.
2. **Execução não-idempotente via rede:** o `Executor` assume latência
   local; via relay, `proposal`/`buy` precisam de outbox transacional/saga
   e reconciliação distribuída com `portfolio`.
3. **Candles:** o orquestrador lê 200 candles do SQLite local a cada ciclo;
   no híbrido o relay teria de mandar candles agregados ou servir consultas
   (latência × símbolos × ciclo).
4. **Auth do canal:** hoje não existe nenhuma autenticação no caminho
   DerivCliente↔motor; o canal PC↔nuvem precisaria de token/mTLS.
5. Health e journal teriam de correlacionar eventos dos dois lados.

**Recomendação (Codex e assistente concordam):** se o PC puder ficar ligado,
NÃO fazer relay — rodar o motor inteiro no PC (Fase 1). O relay só vale se
o PC dormir/desligar, e aí é projeto novo (spec + testes), não adaptação.

## Regra dura no PC da empresa (pedido do dono, 06/11)

CORREÇÃO (06/11 12:54): o programa local **NÃO inicia junto com o PC** -
é um **.exe manual** aberto com duplo clique pelo dono. Sem auto-start.
Enquanto aberto: reconexão automática com backoff. O motor na nuvem deve
tolerar a ponte offline sem falhar.

Em qualquer execução no PC da empresa: fazer SOMENTE o necessário para o
Omni Day Trade. Proibido vasculhar a empresa ou a rede interna (há servidores
internos): não abrir pastas fora do projeto, não varrer rede, arquivos de
outras pessoas ou outros dispositivos.

## Regras que valem nos dois modos

- Sempre conta demo (`is_virtual == 1` obrigatório após `authorize`).
- Token nunca em repo/chat/log: `.env` local (git-ignored) ou o dono digita
  no próprio PC. Cópia de recuperação das chaves: Drive privado do dono
  (pasta OmniDayT-reconfig, acesso só dele).
