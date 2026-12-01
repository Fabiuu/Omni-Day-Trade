# Bootstrap do ambiente Codex (Omni Day Trade)

Um comando reinstala tudo em um Codespace (ou Linux com sudo) novo:

```bash
bash ops/bootstrap-codex.sh
```

## O que o script instala

| Componente | Onde fica | Pin |
| --- | --- | --- |
| Codex CLI | `~/.npm-global` (PATH) | `0.167.0` |
| 9 skills `trader-*` (MIT, Jake Schincariol) | `~/.codex/skills/` | commit `3d0f4ef` |
| Proxy fcc (free-claude-code, AGPL) | `~/.local/bin/fcc-*` | commit `d35a0a4` |
| venv Python 3.12 + deps + pytest | `.venv/` no repo | requirements*.txt |

Skills excluidas de proposito (nao servem para opcoes binarias):
`trader-analyst` (balancos SEC de empresas dos EUA) e `trader-pelosi`
(operacoes de politicos).

## Segredos: nunca no repo

O proxy fcc le as chaves de `~/.fcc/.env`. O bootstrap monta esse arquivo a
partir de **secrets do Codespaces** com prefixo `FCC_` e lista no final quais
NOMES faltam (valores nunca sao impressos).

Para definir uma chave:

```bash
gh secret set FCC_GROQ_API_KEY --app codespaces --user --repo Fabiuu/Omni-Day-Trade
# cole o valor no prompt (ele nao aparece na tela)
```

Mapa de secrets aceitos (nome do secret -> variavel no `~/.fcc/.env`):

| Secret do Codespace | Variavel no fcc | Provider |
| --- | --- | --- |
| `FCC_GROQ_API_KEY` | `GROQ_API_KEY` | Groq (fallback 1) |
| `FCC_OPENROUTER_API_KEY` | `OPENROUTER_API_KEY` | OpenRouter (fallback 2) |
| `FCC_NVIDIA_NIM_API_KEY` | `NVIDIA_NIM_API_KEY` | NVIDIA NIM (ULTIMO fallback) |
| `FCC_GEMINI_API_KEY` | `GEMINI_API_KEY` | Google AI Studio |
| `FCC_KILO_API_KEY` | `KILO_API_KEY` | Kilo |
| `FCC_AI_GATEWAY_API_KEY` | `AI_GATEWAY_API_KEY` | Vercel AI Gateway |
| `FCC_COHERE_API_KEY` | `COHERE_API_KEY` | Cohere |
| `FCC_HUGGINGFACE_API_KEY` | `HUGGINGFACE_API_KEY` | Hugging Face |
| `FCC_DEEPINFRA_API_KEY` | `DEEPINFRA_API_KEY` | DeepInfra |
| `FCC_WANDB_API_KEY` | `WANDB_API_KEY` | W&B / CoreWeave |
| `FCC_ZAI_API_KEY` | `ZAI_API_KEY` | Z.ai |
| `FCC_OLLAMA_API_KEY` | `OLLAMA_API_KEY` | Ollama Cloud |
| `FCC_CHUTES_API_KEY` | `CHUTES_API_KEY` | Chutes |
| `FCC_NOVITA_API_KEY` | `NOVITA_API_KEY` | Novita |
| `FCC_CLOUDFLARE_API_TOKEN` + `FCC_CLOUDFLARE_ACCOUNT_ID` | `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` | Cloudflare Workers AI |
| `FCC_LLM7_API_KEY` | `LLM7_API_KEY` | LLM7.io |
| `FCC_NARAROUTE_API_KEY` | `NARAROUTE_API_KEY` | NaraRoute |
| `FCC_MINIMAX_API_KEY` | `MINIMAX_API_KEY` | MiniMax (desabilitado ate provar free tier) |

Regras dos providers: todos gratuitos, nenhum com cartao cadastrado.
NVIDIA NIM e sempre o ultimo fallback (guardrails do dono: so pesquisa/teste,
sem segredos nos prompts, uso nao comercial).

## Depois do bootstrap (etapas manuais)

1. Login do Codex: `codex login --device-auth` (aprovar no ChatGPT).
2. Subir o proxy: `fcc-server &` (fica em `http://127.0.0.1:8082`, admin em `/admin`).
3. Rodar o Codex pelo proxy quando os tokens nativos acabarem: `fcc-codex`.

O token do proxy e gerado automaticamente em `~/.fcc/.env`
(`ANTHROPIC_AUTH_TOKEN`, chmod 600) na primeira execucao e preservado depois.

## Notas

- Python: o sistema traz 3.14, mas `numba`/`pandas-ta` so tem wheel para <= 3.13;
  por isso o venv usa 3.12 (o `.devcontainer` ja inclui o feature python 3.12;
  fora dele o script instala `python3.12-venv` via apt).
- O `.devcontainer/devcontainer.json` roda o bootstrap sozinho no
  `postCreateCommand` de todo codespace novo.
- Para reinstalar so o fcc: `FORCE_FCC=1 bash ops/bootstrap-codex.sh`.
