# Migração do ambiente para Oracle Cloud Always Free (plano, 06/11)

Contexto: o dono prevê estourar as ~60h grátis mensais do Codespaces (2 vCPU)
antes do projeto ficar pronto e vai criar ELE MESMO uma conta Oracle Cloud
Always Free (4 OCPU ARM Ampere / 24GB RAM). **Nunca** pedir dados de cartão
ou segredos no chat: o dono cria a conta e entrega apenas acesso SSH (chave
pública dele) quando estiver pronto. Até lá, dev segue no Codespace no máximo.

## O que migra (na ordem)

1. **Repo OmniDayT**: `git clone` do GitHub privado (deploy key ou PAT do
   dono via secret - nunca no chat).
2. **Python + deps**: `scripts/setup.sh` / `ops/bootstrap-codex.sh`
   (Ubuntu ARM tem apt normal; python3.11 via apt ou deadsnakes).
3. **fcc-server**: `uv tool install free-claude-code` + `~/.fcc/.env`
   (chaves estão no Drive privado do dono, pasta OmniDayT-reconfig -
   baixar somente para dentro da VM, nunca expor). Subir `~/start-fcc.sh`.
4. **Codex CLI**: login via tarball `omnidayt-codex-login.tar.gz` do Drive
   (restaurar `~/.codex`); modelo via fcc (Nemotron) como no Codespace.
5. **Orquestrador de sessões**: `/workspaces/orq.sh` + `/workspaces/fila/`
   + `/workspaces/logs/` (copiar ajustando paths para `~/omni/`).
6. **docs de operação**: atualizar com o novo host ao migrar.

## Compatibilidade ARM64 (aarch64) - verificada nas versões pinadas

- numpy 2.3.x / pandas 2.3.x: wheels aarch64 oficiais - OK.
- numba 0.61.2 (+llvmlite): wheels aarch64 oficiais - OK.
- pandas-ta 0.4.71b0: puro Python - OK.
- fastapi/uvicorn/pydantic v2/httpx/websockets/ccxt/pytest: wheels aarch64 - OK.
- codex CLI: binário linux-arm64 oficial - OK.
- fcc (uv tool, Python): OK.

## Passos quando dono entregar o SSH

1. Testar acesso + `uname -m` (esperado aarch64) + 24GB RAM.
2. Rodar `ops/bootstrap-codex.sh` adaptado (git, uv, venv, pip install -r).
3. Rodar suíte completa `.venv/bin/pytest -q` - portão: 100% verde na ARM
   antes de mover o dev.
4. Restaurar fcc + codex login (do Drive), validar `fcc-codex exec "OK"`.
5. Mover orquestrador/fila/logs; atualizar os docs de operação e o pacote
   do Drive com o novo host.
6. Apontar wake/supervisão para a VM Oracle; manter Codespace como reserva
   enquanto houver horas.

## Vantagem: 4 OCPU + 24GB RAM elimina a pressão que derruba o Codespace
(2 vCPU/8GB) - dá para rodar 10+ sessões Codex com folga.
