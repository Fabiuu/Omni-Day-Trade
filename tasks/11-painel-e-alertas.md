# Tarefa 11 — Painel PWA e alertas

## Objetivo

O painel minimalista mobile-first e os alertas. Princípios visuais na documentação aprovada (uma decisão por tela, verde para saúde, vermelho só para risco/erro, alvos de toque grandes, rótulos em português claro).

## Arquivos que você pode criar/alterar

- `engine/api/main.py` (implementar endpoints)
- `web/` (criar o PWA em Next.js/TypeScript)
- `tests/test_11_api.py` (criar, com `fastapi.testclient`)

## Implementação exata

- Endpoints (lendo o SQLite, sem lógica pesada):
  - `GET /status`: motor ligado?, modo, operações e resultado do dia, limites restantes.
  - `GET /live`: operação ao vivo com justificativas a favor e contra.
  - `GET /scoreboard`: peso de cada agente e acerto por cenário.
  - `GET /curve?symbol=&hour=`: pontos da curva de resultado.
  - `POST /stop`: para o motor na hora (grava flag que o orquestrador respeita) — uma etapa só.
  - `POST /mode` e `POST /limits`: trocam modo/limites; mudança de limite devolve o `discipline_reminder` quando couber.
- Telas (uma decisão por tela): Hoje, Operação ao vivo, Placar dos agentes, Curva de resultado, Limites e disciplina (com o botão "parar tudo").
- Estados: motor parado, sem conexão (reconexão automática), parada de emergência, selo de "modo só numérico".
- Alertas WhatsApp: o motor expõe `engine/alerts.py` com `send_alert(text)` assíncrono; o envio real é feito fora do repositório (integração do dono) — implemente a fila e o formato das mensagens (limite batido, conexão caída, resumo do dia, relatório semanal), com teste da fila.

## Critério de pronto

1. `.venv/bin/pytest tests/test_11_api.py -q` passa. 2. `.venv/bin/pytest -q` limpo. 3. Painel renderiza as 5 telas com dados do banco de teste. 4. `PROGRESS.md` atualizado.
