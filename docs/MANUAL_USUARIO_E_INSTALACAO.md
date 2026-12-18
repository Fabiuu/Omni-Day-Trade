# Omni Day Trade — manual de usuário e instalação

> Docs de usuário/instalação da versão final, pelas decisões
> registradas do dono. Sem segredo e sem dado pessoal.

## O que é

Bot pessoal de opções binárias com vários agentes votando
CALL / PUT / ESPERAR. Uso pessoal, não é produto à venda.
O desenvolvimento e os testes rodam em conta DEMO.

## Instalação (versão final)

A instalação final é **limpa**: nada é exportado nem importado de uma
instalação anterior, e exportar/importar configuração não faz parte do
caminho de instalação. Tokens e logins são configurados na hora, na
tela de primeira abertura, e ficam editáveis depois na engrenagem. A
funcionalidade de exportar/importar configuração continua existindo
como opção do usuário, fora do caminho crítico.

1. Baixe o instalador final da pasta do Drive indicada pelo dono.
   O instalador não vai no repositório público.
2. Rode o instalador no PC de operação. A instalação é feita pelo
   dono, manualmente — nenhum agente instala por ele.
3. Na primeira abertura, configure tokens e logins do zero. Atualizar
   por cima de uma instalação anterior preserva a configuração salva
   (modo, stake, limites e toggles), mas isso é atualização, não o
   caminho da instalação final limpa.
4. Ao abrir, o app volta no último modo usado (DEMO ou REAL).
   Se o modo salvo estiver ausente ou corrompido, abre em DEMO.
5. Depois de um reinício (crash, HALT ou reboot), o motor volta no
   último modo e o painel/log mostram o alerta de reinício.
   O app nunca troca de modo sozinho.

## O painel

- Tela principal no formato de referência; extras ficam atrás da
  engrenagem.
- O rodapé mostra a versão real do build e o modo atual, de uma
  única fonte.
- Com o forex fechado (fim de semana), o painel mostra
  "mercado fechado (fim de semana)" em vez de erro de feed.
- Em REAL, um banner persistente "REAL ATIVO" fica visível.

## DEMO e REAL: um clique

- O botão DEMO | REAL troca de modo com **um clique**, sem
  confirmação e sem etapas.
- Clicar em DEMO volta do mesmo jeito, também com um clique.
- Só o dono clica para entrar em REAL. Nenhum agente, script ou
  reinício faz essa troca.

## Engrenagem: stake e limites

- **Stake (Forex):** valor manual, inteiro e positivo, padrão
  US$ 1, sem teto fixo. Fica congelada durante a sessão.
- **Limite de perda da sessão:** manual e opcional. Sem valor,
  não há limite e o painel/log mostram "DESLIGADO".
- **Limite de perda diário:** idem, manual e opcional.
- Limite menor que a stake não impede a sessão: ela roda e o
  painel avisa "limite de perda menor que 1 entrada".
- As proteções de REAL valem também com stake/limites manuais.

## O que vem ligado de fábrica

Na versão final, tudo vem **ligado de fábrica**: memória,
aprendizado, pesos dos agentes e todas as melhorias.
Nenhum agente perde voz por taxa de acerto (peso mínimo 0,90).

Só duas coisas vêm **desligadas**, com toggle na engrenagem:

1. **Remover entradas forçadas** — desligado, o Omni entra
   US$ 1 a cada 15 min mesmo sem quorum, marcando `quorum=não`.
   Ligado, essas entradas forçadas somem.
2. **Trava de volatilidade extrema** — desligada de fábrica;
   ligue se quiser bloquear entradas em volatilidade extrema.

Sinal abaixo de 55% de confiança que passa nos demais critérios
entra com stake de US$ 1 e a confiança registrada na operação.

## Regras que não mudam

- Sem martingale.
- Payout em convenção total (ex.: 1,95; breakeven ≈ 51,3%),
  piso de fallback 1,75.
- Segredos (tokens/chaves) nunca vão para chat, commit ou log.
- Dinheiro REAL só pelo clique do dono no botão.
