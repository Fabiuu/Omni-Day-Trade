# ROTEIRO ACEITE 1 — host (DEMO, US$1, ciclo único)

Versão 4 (20/11/2026). Substitui o roteiro anterior.

**Limites invioláveis:** somente conta DEMO (DOT/PAT via API nova accounts→OTP→WS);
stake fixo US$1; no máximo 1 ordem; REAL nunca; sem custo.

**O que mudou nesta versão:**
1. Fluxo NOVO Deriv accounts→OTP→WS com conta DOT/PAT (não é o authorize/VRTC antigo).
2. Pacote fechado: inclui `vendor_proof/` (websockets 17.4) versionado no repo +
   `wheels/` com todos os wheels Windows py3.13 + `requirements-aceite1.txt`.
3. Comandos exatos por fase, incluindo o runner live e o STOP testado.
4. STOP DESTE CORTE (decisão do dono, 20/11): primário = arquivo-sentinela
   STOP; reserva = taskkill. O STOP pelo painel via VPN NÃO faz parte do
   aceite 1: vem num corte separado logo depois (bind só no IP VPN
   192.0.2.1, token de dono no cofre, firewall só para o iPhone
   192.0.2.1).
5. Correções da revisão do Driver: `win_env_check.py` real no pacote; feed do
   runner roteado por símbolo com diagnóstico de morte do pump; STOP fail-closed
   (exit 5 se a gravação do kill falhar); `orders_sent` fiel ao frame escrito;
   log do ciclo com sinal, votos dos 11, leituras Tokei/Atlas e confidence real.

## Conteúdo do pacote

- `repo/` — repositório OmniDayT no commit do pacote (inclui `vendor_proof/` e
  `scripts/`).
- `wheels/` — 44 wheels Windows (cp313) com pin exato, incluindo
  `websockets-17.4-py3-none-any.whl` reconstruído do vendor_proof.
- `requirements-aceite1.txt` — pins exatos das dependências.
- `ROTEIRO_ACEITE1_host.md` — este arquivo.

## Pré-requisitos no PC do host

- Windows com Python 3.13 instalado (py launcher). Sem git (não é necessário).
- Credencial do PAT já existente no Gerenciador de Credenciais do Windows
  (label de serviço + label de usuário; o PAT nunca é digitado no terminal).
- Conta DEMO Deriv (ID DOT...) pareada.

## Fase 0 — Preparação offline (sem internet)

```powershell
cd C:\pacote-aceite1
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --no-index --find-links wheels -r requirements-aceite1.txt
python repo\scripts\win_env_check.py C:\omnidayt\aceite1
```

O `win_env_check.py` checa Python >= 3.11, plataforma Windows, arquivos do repo,
imports (websockets/httpx/keyring) e a pasta de trabalho gravável. Deve imprimir
linhas `OK` e `resultado: ambiente pronto para o aceite 1 DEMO` (exit 0).
Qualquer `FALHA` (exit 1): pare e reporte (não improvise).

## Fase 1 — Smoke read-only da API nova (sem ordem)

```powershell
python repo\scripts\deriv_new_demo_readonly_smoke.py
```

O script pergunta: label de serviço do Credential Manager, label de usuário e o
ID da conta DEMO (DOT...). Nunca digite o PAT. Resultado esperado: JSON com
`"verified": true`, `"balance"`, `"can_buy": false`. Qualquer outro resultado:
pare e reporte.

## Fase 2 — Runner live do aceite 1 (DEMO, ciclo único, US$1)

```powershell
python repo\scripts\aceite_1_live_demo.py --aceite1-live-demo `
  --service <label-servico> --username <label-usuario> --pin <DOT...> `
  --llm-service <label-servico-llm> --llm-username <label-usuario-llm> `
  --db-path C:\omnidayt\aceite1.sqlite --work-root C:\omnidayt\aceite1 `
  --max-minutes 30 --code-hash <sha1-do-commit>
```

Comportamento: verifica conta DEMO/USD ativa, lê saldo, aguarda a próxima janela
de entrada (15 min), coleta votos dos 11 agentes, persiste a decisão aprovada,
faz a proposta (payout mínimo 1.75), reserva e dispara 1 ordem de US$1, grava o
receipt e a liquidação. Sem sinal em ~30 min: sai documentando recusas (exit 2).

Saídas: `cycle-log.jsonl`, `evidence\evidence-<id>.json` (receipt + profit_table,
conta=DEMO), `ops\` (JSON da operação) no work-root.

Códigos de saída: 0 = settled (ou flag ausente); 1 = llm/sessão/erro;
2 = config inválida ou sem sinal documentado; 3 = revisão manual
(ordem enviada, liquidação não confirmada); 4 = parado pelo dono;
5 = STOP pedido mas a gravação do kill falhou (revisão manual; nunca é
fingido como parado); 6 = pump do feed morreu (diagnóstico imediato, nunca
30 min de espera cega).

Leitura do relatório final: `orders_sent` conta só ordem comprovadamente
escrita (boundary retornou); `orders_unknown` = 1 significa compra tentada
com UNKNOWN persistido e bytes possivelmente no fio (ex.: drain falhou após
o envio) — nunca é alegação de "não comprou" e NUNCA autoriza retry.

O `cycle-log.jsonl` registra por ciclo: símbolo, direção, aprovação, motivo do
gate, sinal (id/epoch), votos dos 11 agentes (status/ação/confidence/motivo),
leituras Tokei/Atlas, margem, scores, quorum e a confidence consolidada (a mesma
gravada em `ops\`).

## Fase 3 — STOP (testado)

1. **Primário (sentinela):** criar o arquivo `C:\omnidayt\aceite1\STOP`:
   ```powershell
   New-Item C:\omnidayt\aceite1\STOP -ItemType File
   ```
   O runner detecta em até 1s, grava o kill persistido e para com segurança
   (exit 4). Se a gravação do kill falhar: exit 5 (revisão manual) — o runner
   nunca finge parada confirmada.
2. **Reserva:** `taskkill /PID <pid-do-python> /F`.
3. O STOP pelo painel no celular via VPN vem no corte separado aprovado
   pelo dono; este pacote não expõe nenhuma porta de rede.

## Diário e Quadro

Após a execução, registar no Diário e no Quadro: resultado do smoke, resultado
do ciclo (exit code, ordem, liquidação), e qualquer recusa documentada.
