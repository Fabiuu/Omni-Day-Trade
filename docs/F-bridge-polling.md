# Ponte PC-nuvem: transporte de polling iniciado pelo PC (frente F, v1)

Status: contrato + cliente offline testados com relay simulado em memória.
NÃO testado em Windows, Codespace nem rede real. Nenhum relay, deploy ou conta
externa existe ainda. Fase 1: só leitura e PARAR TUDO.

## Regras
- O PC só abre conexão de saída. Nenhuma porta de entrada, nenhum túnel.
- Relay e resposta são dados não confiáveis. Todo comando é verificado pelo
  `CommandGate` (HMAC, dono, dispositivo, validade <= 300 s, nonce/id, journal).
- A prova de relay vivo é a batida assinada (`make_beat`): seq crescente,
  horário a no máximo 60 s, dispositivo igual. Resposta vazia sem batida
  válida não conta como vivo.
- Sem batida válida por 120 s: link OFFLINE com idade, novas entradas bloqueadas
  (`GuardedExecutor`). Contratos abertos não são cancelados.
- PARAR TUDO: roda primeiro no ciclo, aciona o latch antes do ACK. Só
  `rearm_local(True)` (botão local) rearma. Reconexão e repetição não rearmam.
- "executed" só com ACK local verdadeiro. Sem ACK ou erro: "uncertain", sem
  retry automático. Tela deve mostrar enviado, recebido, executado, rejeitado
  ou incerto, nunca sucesso falso.

## Ciclo (PollClient.poll_once)
1. `transport.fetch()` -> `{"beat": ..., "commands": [...]}` (máx. 20 comandos).
2. Valida batida; falha ou exceção: backoff 5, 10, 20 ... teto 300 s.
3. Comandos: STOP_ALL primeiro, depois a ordem original, cada um em `gate.handle`.
4. `transport.post_acks(resultados)`. Se falhar, o relay reenvia e o gate devolve
   o resultado anterior (replay), sem executar de novo.
5. Sucesso: próximo poll em 5 s (o chamador faz o sleep).

## Contrato do transporte (a implementar fora desta frente)
- `fetch()` e `post_acks(list)` por HTTPS de saída, TLS, timeout curto, corpo
  limitado, sem token em URL, sem log de corpo. Credencial de dispositivo
  fica local. Passkey/WebAuthn do celular fica no relay.
- O relay deve guardar comandos duráveis, reentregar até haver ACK e emitir a
  batida assinada com `server_seq` monotônico.

## Pendências (fora do escopo)
Transporte real e relay; pareamento presencial; rotação de chave; ligação no
orquestrador (`GuardedExecutor` no lugar do `Executor`, `client.link` como
`link_provider`); medição de CPU/RAM no PC.
