#!/usr/bin/env bash
# =============================================================================
# bootstrap-codex.sh - Reinstala o ambiente Codex do Omni Day Trade em um comando.
#
# O que instala (tudo gratuito, tudo com pins fixos para reprodutibilidade):
#   1. Codex CLI (npm)               -> codex no PATH
#   2. 9 skills trader-* (MIT)       -> ~/.codex/skills/
#   3. Proxy fcc (free-claude-code)  -> fcc-server / fcc-codex em ~/.local/bin
#   4. Skills de engenharia (6 fontes) -> ~/.codex/skills/ + graphify CLI
#   5. venv Python 3.12              -> .venv/ no repo (deps + pytest)
#
# SEGREDOS: nunca neste repo. O script le secrets injetados pelo Codespaces
# (variaveis FCC_*) e grava em ~/.fcc/.env (chmod 600). Ao final, lista apenas
# os NOMES das chaves que faltam - nunca valores.
#
# Uso:  bash ops/bootstrap-codex.sh [caminho-do-repo] [--keys-file ARQUIVO]
#
#   --keys-file: arquivo local de chaves (ex.: baixado do Drive privado).
#     Aceita linhas NOME=valor, tanto FCC_X=... (mesmo nome do secret)
#     quanto X=... (nome final do ~/.fcc/.env). Nunca impresso no log.
#     Sugestao: criptografe com 'gpg -c arquivo' e descriptografe antes:
#       gpg -d omnidayt-fcc-keys.env.gpg > /tmp/.k && bash ops/bootstrap-codex.sh --keys-file /tmp/.k; rm /tmp/.k
#
#   LOGIN DO CODEX (opcional): o arquivo omnidayt-codex-login.tar.gz no Drive
#     privado (pasta OmniDayT-reconfig) restaura a sessao ChatGPT do Codex:
#       mkdir -p ~/.codex && tar -xzf omnidayt-codex-login.tar.gz -C ~/.codex
#     O token pode expirar/rotacionar; se o codex reclamar de autenticacao,
#     rode 'codex login --device-auth' e aprove no navegador (etapa manual).
#     NUNCA commitar esse arquivo nem gerar link de compartilhamento.
# =============================================================================
set -euo pipefail

# ---- pins (atualizar aqui quando subir versao de proposito) -----------------
CODEX_CLI_VERSION="0.167.0"
DTS_REPO="https://github.com/jakeschincariol/day-trader-skill"
DTS_COMMIT="3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd"
FCC_REPO="https://github.com/Alishahryar1/free-claude-code"
FCC_COMMIT="d35a0a429ecdc909039f67ffd9c49a6e559a73c6"
UV_INSTALLER="https://astral.sh/uv/install.sh"
ADDY_REPO="https://github.com/addyosmani/agent-skills"
ADDY_COMMIT="301b02b12bff98e4688e6984af6556802322bbde"
KARPATHY_REPO="https://github.com/multica-ai/andrej-karpathy-skills"
KARPATHY_COMMIT="2c606141936f1eeef17fa3043a72095b4765b9c2"
SP_REPO="https://github.com/obra/superpowers"
SP_COMMIT="22f0b463e7a5e579904dd6211a520321035526f7"
POCOCK_REPO="https://github.com/mattpocock/skills"
POCOCK_COMMIT="4ae2317ddb22b046e26455e4f9c9b3aaaf62212d"
CAVEMAN_REPO="https://github.com/JuliusBrussee/caveman"
CAVEMAN_COMMIT="4bf8898b31c93326a5e5d90999241a1c15b52ed2"
GRAPHIFY_VERSION="0.9.103"
FCC_HOST="127.0.0.1"
FCC_PORT="8082"
# Cadeia de reserva do Codex: NVIDIA sempre por ultimo (guardrails do dono).
MODEL_FALLBACKS="groq/qwen/qwen3.8-27b,open_router/free,nvidia_nim/nemotron-3-ultra"

REPO_DIR="."
KEYS_FILE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --keys-file) KEYS_FILE="${2:?--keys-file precisa de um caminho}"; shift 2;;
    --keys-file=*) KEYS_FILE="${1#*=}"; shift;;
    *) REPO_DIR="$1"; shift;;
  esac
done
if [ -n "$KEYS_FILE" ] && [ ! -r "$KEYS_FILE" ]; then
  echo "ERRO: --keys-file '$KEYS_FILE' nao existe ou nao e legivel."; exit 1
fi
TOOLS_DIR="$HOME/omnidayt-tools"
export PATH="$HOME/.local/bin:$PATH"

# Skills instaladas (9 de 11). Excluidas de proposito: trader-analyst
# (balancos SEC de empresas dos EUA) e trader-pelosi (operacoes de politicos),
# que nao servem para opcoes binarias.
SKILLS=(trader-alerts trader-broker trader-budget trader-entry trader-exit \
        trader-news trader-risk trader-scanner trader-timemachine)

# Skills de engenharia (escolhas do dono em 06/11/2026, a partir da analise
# dos 11 videos). Addy Osmani SEM test-driven-development (colide com a do
# superpowers, que fica). Caveman: SOMENTE a skill principal, sem hooks.
ADDY_SKILLS=(spec-driven-development planning-and-task-breakdown \
  incremental-implementation debugging-and-error-recovery \
  code-review-and-quality security-and-hardening code-simplification)
SP_SKILLS=(using-superpowers brainstorming writing-plans executing-plans \
  test-driven-development systematic-debugging verification-before-completion)

# Mapa: secret do Codespaces (FCC_*) -> variavel que o fcc espera no ~/.fcc/.env
SECRET_MAP=(
  "FCC_GEMINI_API_KEY:GEMINI_API_KEY"
  "FCC_GROQ_API_KEY:GROQ_API_KEY"
  "FCC_OPENROUTER_API_KEY:OPENROUTER_API_KEY"
  "FCC_NVIDIA_NIM_API_KEY:NVIDIA_NIM_API_KEY"
  "FCC_KILO_API_KEY:KILO_API_KEY"
  "FCC_AI_GATEWAY_API_KEY:AI_GATEWAY_API_KEY"
  "FCC_COHERE_API_KEY:COHERE_API_KEY"
  "FCC_HUGGINGFACE_API_KEY:HUGGINGFACE_API_KEY"
  "FCC_DEEPINFRA_API_KEY:DEEPINFRA_API_KEY"
  "FCC_WANDB_API_KEY:WANDB_API_KEY"
  "FCC_ZAI_API_KEY:ZAI_API_KEY"
  "FCC_OLLAMA_API_KEY:OLLAMA_API_KEY"
  "FCC_CHUTES_API_KEY:CHUTES_API_KEY"
  "FCC_NOVITA_API_KEY:NOVITA_API_KEY"
  "FCC_CLOUDFLARE_API_TOKEN:CLOUDFLARE_API_TOKEN"
  "FCC_CLOUDFLARE_ACCOUNT_ID:CLOUDFLARE_ACCOUNT_ID"
  "FCC_LLM7_API_KEY:LLM7_API_KEY"
  "FCC_NARAROUTE_API_KEY:NARAROUTE_API_KEY"
  "FCC_MINIMAX_API_KEY:MINIMAX_API_KEY"
)

step() { printf '\n== %s ==\n' "$*"; }

clone_pinned() { # $1 repo  $2 commit  $3 destino
  if [ ! -d "$3/.git" ]; then git clone -q "$1" "$3"; fi
  git -C "$3" fetch -q origin "$2" 2>/dev/null || true
  git -C "$3" checkout -q "$2"
}

# ---- 1. Codex CLI -----------------------------------------------------------
step "Codex CLI"
if [ "$(codex --version 2>/dev/null | awk '{print $NF}')" = "$CODEX_CLI_VERSION" ]; then
  echo "codex-cli $CODEX_CLI_VERSION ja instalado."
else
  npm install -g "@openai/codex@$CODEX_CLI_VERSION" >/dev/null
  echo "codex-cli $(codex --version | awk '{print $NF}') instalado."
fi
if [ ! -f "$HOME/.codex/auth.json" ]; then
  echo "ATENCAO: Codex sem login. Rode 'codex login --device-auth' e aprove no ChatGPT (etapa manual)."
fi

# ---- 2. Skills trader-* -----------------------------------------------------
step "Skills trader-* (9, MIT - Jake Schincariol)"
mkdir -p "$HOME/.codex/skills"
clone_pinned "$DTS_REPO" "$DTS_COMMIT" "$TOOLS_DIR/day-trader-skill"
for s in "${SKILLS[@]}"; do
  rm -rf "$HOME/.codex/skills/$s"
  cp -r "$TOOLS_DIR/day-trader-skill/$s" "$HOME/.codex/skills/"
done
cp "$TOOLS_DIR/day-trader-skill/LICENSE" "$HOME/.codex/skills/trader-LICENSE.txt"
echo "Instaladas: ${SKILLS[*]}"

# ---- 2b. Skills de engenharia (6 fontes) --------------------------------------
step "Skills de engenharia (Addy Osmani, Superpowers, Pocock, Karpathy, Caveman)"
clone_pinned "$ADDY_REPO" "$ADDY_COMMIT" "$TOOLS_DIR/agent-skills"
clone_pinned "$SP_REPO" "$SP_COMMIT" "$TOOLS_DIR/superpowers"
clone_pinned "$POCOCK_REPO" "$POCOCK_COMMIT" "$TOOLS_DIR/mattpocock-skills"
clone_pinned "$KARPATHY_REPO" "$KARPATHY_COMMIT" "$TOOLS_DIR/karpathy-skills"
clone_pinned "$CAVEMAN_REPO" "$CAVEMAN_COMMIT" "$TOOLS_DIR/caveman"
for s in "${ADDY_SKILLS[@]}"; do
  rm -rf "$HOME/.codex/skills/$s"
  cp -r "$TOOLS_DIR/agent-skills/skills/$s" "$HOME/.codex/skills/"
done
for s in "${SP_SKILLS[@]}"; do
  rm -rf "$HOME/.codex/skills/$s"
  cp -r "$TOOLS_DIR/superpowers/skills/$s" "$HOME/.codex/skills/"
done
# grill-me/handoff: copiar SO o SKILL.md (sem o subdir agents/, que esconde a
# skill do Codex) e remover a flag Claude-specific disable-model-invocation,
# que tambem a esconde da lista de skills disponiveis.
for s in grill-me handoff; do
  rm -rf "$HOME/.codex/skills/$s"
  mkdir -p "$HOME/.codex/skills/$s"
  sed '/^disable-model-invocation: true/d' \
    "$TOOLS_DIR/mattpocock-skills/skills/productivity/$s/SKILL.md" \
    > "$HOME/.codex/skills/$s/SKILL.md"
done
rm -rf "$HOME/.codex/skills/karpathy-guidelines" "$HOME/.codex/skills/caveman"
cp -r "$TOOLS_DIR/karpathy-skills/skills/karpathy-guidelines" "$HOME/.codex/skills/"
cp -r "$TOOLS_DIR/caveman/skills/caveman" "$HOME/.codex/skills/"
# Licencas e avisos junto das skills (MIT: Addy/Superpowers/Pocock; Apache-2.0:
# Caveman; Karpathy: repositorio SEM licenca detectada, uso aceito pelo dono).
cp "$TOOLS_DIR/agent-skills/LICENSE" "$HOME/.codex/skills/addyosmani-agent-skills-LICENSE.txt"
cp "$TOOLS_DIR/superpowers/LICENSE" "$HOME/.codex/skills/superpowers-LICENSE.txt"
cp "$TOOLS_DIR/mattpocock-skills/LICENSE" "$HOME/.codex/skills/mattpocock-skills-LICENSE.txt"
cp "$TOOLS_DIR/caveman/LICENSE" "$HOME/.codex/skills/caveman-LICENSE.txt"
printf 'Fonte: %s (commit %s)\nSem arquivo LICENSE no repositorio; uso aceito pelo dono do projeto em 06/11/2026.\n' \
  "$KARPATHY_REPO" "${KARPATHY_COMMIT:0:7}" > "$HOME/.codex/skills/karpathy-FONTE-SEM-LICENCA.txt"
printf 'REGRA DO PROJETO: caveman so em tarefas MECANICAS; NUNCA em logica de\ntrading, gestao de risco ou decisao financeira.\n' \
  > "$HOME/.codex/skills/caveman-REGRA-OMNIDAYT.txt"
echo "Skills de engenharia: ${#ADDY_SKILLS[@]} addy + ${#SP_SKILLS[@]} superpowers + grill-me/handoff + karpathy-guidelines + caveman"

# ---- 2c. Graphify (grafo de conhecimento do repo, suporte oficial a Codex) ---
step "Graphify $GRAPHIFY_VERSION (Apache-2.0)"
if [ "$(graphify --version 2>/dev/null | awk '{print $NF}')" != "$GRAPHIFY_VERSION" ]; then
  uv tool install "graphifyy==$GRAPHIFY_VERSION" >/dev/null
fi
graphify codex install >/dev/null
grep -q "multi_agent" "$HOME/.codex/config.toml" 2>/dev/null || \
  printf '\n[features]\nmulti_agent = true\n' >> "$HOME/.codex/config.toml"
echo "graphify $(graphify --version | awk '{print $NF}') instalado (skill via ~/AGENTS.md + hook no-op)"

# ---- 3. uv + proxy fcc -------------------------------------------------------
step "Proxy fcc (free-claude-code)"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf "$UV_INSTALLER" | sh >/dev/null 2>&1
  export PATH="$HOME/.local/bin:$PATH"
fi
clone_pinned "$FCC_REPO" "$FCC_COMMIT" "$TOOLS_DIR/fcc"
if [ ! -x "$HOME/.local/bin/fcc-server" ] || [ "${FORCE_FCC:-0}" = "1" ]; then
  (cd "$TOOLS_DIR/fcc" && uv tool install --force . >/dev/null)
fi
echo "fcc-server / fcc-codex prontos em ~/.local/bin"

# ---- 4. ~/.fcc/.env a partir dos secrets (sem imprimir valores) -------------
step "Config ~/.fcc/.env"
mkdir -p "$HOME/.fcc"
touch "$HOME/.fcc/.env" && chmod 600 "$HOME/.fcc/.env"
# Token do proxy: preserva o existente; gera um novo se nao houver.
# O alias que o fcc le e ANTHROPIC_AUTH_TOKEN (nao PROXY_AUTH_TOKEN).
if ! grep -q '^ANTHROPIC_AUTH_TOKEN=' "$HOME/.fcc/.env"; then
  printf 'ANTHROPIC_AUTH_TOKEN=%s\n' "$(openssl rand -hex 24)" >> "$HOME/.fcc/.env"
fi
# Remove alias errado de versoes antigas do script, se houver.
sed -i '/^PROXY_AUTH_TOKEN=/d' "$HOME/.fcc/.env"
for kv in "HOST=$FCC_HOST" "PORT=$FCC_PORT" "PROXY_AUTH_ENABLED=true" \
          "MODEL_FALLBACKS=$MODEL_FALLBACKS"; do
  k="${kv%%=*}"
  grep -q "^$k=" "$HOME/.fcc/.env" || printf '%s\n' "$kv" >> "$HOME/.fcc/.env"
done
MISSING=()
for pair in "${SECRET_MAP[@]}"; do
  src="${pair%%:*}"; dst="${pair##*:}"
  val="${!src:-}"
  if [ -n "$KEYS_FILE" ]; then
    fv="$(sed -n "s/^${src}=//p" "$KEYS_FILE" | tail -1)"
    [ -z "$fv" ] && fv="$(sed -n "s/^${dst}=//p" "$KEYS_FILE" | tail -1)"
    [ -n "$fv" ] && val="$fv"
  fi
  if [ -n "$val" ]; then
    sed -i "/^$dst=/d" "$HOME/.fcc/.env"
    printf '%s=%s\n' "$dst" "$val" >> "$HOME/.fcc/.env"
  else
    grep -q "^$dst=" "$HOME/.fcc/.env" || MISSING+=("$src")
  fi
done
chmod 600 "$HOME/.fcc/.env"
if [ "${#MISSING[@]}" -gt 0 ]; then
  echo "Chaves FALTANDO (defina como secrets do Codespace e rode de novo):"
  printf '  - %s\n' "${MISSING[@]}"
  echo "Como definir: gh secret set NOME --app codespaces --user --repo Fabiuu/Omni-Day-Trade"
  echo "Ou: bash ops/bootstrap-codex.sh --keys-file ARQUIVO (arquivo de chaves do Drive)"
else
  echo "Todas as chaves do mapa presentes."
fi

# ---- 5. venv Python 3.12 -----------------------------------------------------
step "venv Python 3.12"
PY312="$(command -v python3.12 || true)"
if [ -z "$PY312" ] && command -v sudo >/dev/null 2>&1; then
  sudo apt-get update -qq && sudo apt-get install -y -q python3.12 python3.12-venv >/dev/null
  PY312="$(command -v python3.12 || true)"
fi
[ -n "$PY312" ] || { echo "ERRO: python3.12 nao encontrado (numba/pandas-ta nao tem wheel p/ 3.14)."; exit 1; }
if [ ! -x "$REPO_DIR/.venv/bin/python" ]; then
  "$PY312" -m venv "$REPO_DIR/.venv"
fi
"$REPO_DIR/.venv/bin/pip" install -q -r "$REPO_DIR/requirements.txt"
[ -f "$REPO_DIR/requirements-dev.txt" ] && \
  "$REPO_DIR/.venv/bin/pip" install -q -r "$REPO_DIR/requirements-dev.txt"
echo "venv ok: $("$REPO_DIR/.venv/bin/python" --version)"

# ---- Resumo ------------------------------------------------------------------
step "Resumo"
echo "Codex:   $(codex --version)"
echo "Skills:  ${#SKILLS[@]} em ~/.codex/skills"
echo "fcc:     $(command -v fcc-server >/dev/null && echo ok) (iniciar: fcc-server &)"
echo "venv:    $REPO_DIR/.venv"
echo "Manual:  codex login --device-auth (se sem login) | fcc-server para subir o proxy"
echo "Leia:    docs/operacao-local.md (estado operacional)"
echo "Regra:   no PC da empresa (empresa), SOMENTE o Omni Day Trade - proibido vasculhar rede/arquivos/dispositivos"
