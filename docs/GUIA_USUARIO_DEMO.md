# Guia do usuario — Omni Day Trade (DEMO)

## Instalacao

1. Baixe o instalador e confira o hash publicado.
2. Execute, escolha a pasta e conclua.
3. Abra o painel: ele nasce em DEMO.

## Tela de configuracao

Na engrenagem ficam stake, limites de perda da sessao e do dia,
pares e extras. Limite vazio significa desligado.

## Toggle remover entradas forcadas

Desligado por padrao: sem quorum, a entrada forcada sai marcada.
Ligado: nenhuma forcada e enviada. Mudar o toggle nunca cancela
uma entrada ja aberta, vale so para as proximas.

## PARAR TUDO

O botao de parada encerra as novas entradas e aguarda as abertas
liquidarem. Nada e cancelado a forca.

## Troubleshooting

- Token Deriv invalido. Sintoma: painel em DEMO sem operar e
  aviso de conta. Log esperado: categoria de autorizacao recusada,
  sem o token. Acao: confira se o token e da conta DEMO e se nao
  expirou; gere um novo e cole na configuracao.
- Sem conexao. Sintoma: indicador de feed parado. Log esperado:
  reconexao do feed. Acao: confira a internet; o motor nao entra
  sem feed confirmado.
- PARAR TUDO nao respondeu. Sintoma: botao sem efeito visivel.
  Log esperado: parada registrada com pendentes. Acao: aguarde as
  abertas liquidarem; feche e reabra o painel, sem matar o motor.
