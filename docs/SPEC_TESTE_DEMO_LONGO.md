# Spec — teste DEMO longo 

Pré-condições: parada segura provada (lock de pausa no pai),
pacote corrigido, dono remarca a janela. Sem isso, não roda.
Só DEMO, free tier, sem REAL em nenhuma etapa.

## Duração e janela

- 2 partes de 210 min (420 min no total), toda a janela dentro
  do forex aberto; sem sintético pra adiantar relógio.
- Cada parte: 4 sub-episódios de 52 min, saída graciosa com
  liquidação antes do fim; nenhum sub-episódio abre com
  contrato pendente.
- Não inicia após o limite de início da janela remarcada;
  pacote, condições do PC e prova DEMO confirmados antes.

## Prova DEMO (antes e a cada reconexão)

- Tipo de conta virtual pela API + autenticação na rota
  WebSocket DEMO. Nunca prefixo de loginid; loginid não vai
  pra log nem artefato, nem mascarado.
- Token do cofre do PC, lido de forma opaca; pacote sem
  credencial. Sem prova DEMO, não compra.

## Métricas de aceite

- Exit 0, partes A e B concluídas, encerramento ok, checkpoints
  A/B válidos, nenhum filho/escritor ativo ao fim.
- Cadência: entrada a cada 15 min mesmo sem quorum
  (`quorum=não`, votos registrados), máx. 1 ordem por janela,
  teto/exposição/ocupação respeitados, dispatch só E+0..E+5s.
- Resumo único por parte: operações, acertos, pico RAM/CPU,
  reconexões, delta por parte sem dupla contagem.
- Item 2: mínimo 30 operações DEMO únicas da própria longa,
  abertas e liquidadas dentro da janela; menos que isso ou
  origem/janela não reconciliada = pendente, nunca zero.
- Parada: pausa drena pendentes a 0 na mesma sessão, 0 ordens
  após o timestamp da pausa, STOP só depois de drenar.
- Instalado 1.0.0 pausado só na janela e reaberto conferido
  ativo ao fim, mesma versão/hash de antes da pausa.

## Critérios de abortar

- RAM física ≥ 95%, ou 2 min contínuos sem restabelecer o
  WebSocket DEMO autenticado.
- Da primeira queda: nenhuma ordem nova sem reconfirmar DEMO.
- Qualquer sinal de conta não-virtual: aborta antes de ordem.
- Ao abortar, preservar hora, fase, motivo, última autenticação
  confirmada, métricas, pendentes e checkpoints com hash.
- Aborto não vira aceite parcial: item 2 fica pendente se o
  critério de 30 não fechar na janela.

## Evidência

- Sanitizada: agregados e extratos, sem journal bruto, sem
  loginid/contract id, sem segredo. Hash do pacote e do
  journal fechado registrados; cópia só de journal fechado,
  sem sidecars, validada na cópia.
