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

- Token Deriv invalido: confira se o token e da conta DEMO e se
  nao expirou; gere um novo no site da corretora e cole na
  configuracao. Nunca compartilhe o token.
- Sem conexao: confira internet e o indicador de feed no painel;
  o motor nao entra sem feed confirmado.
- PARAR TUDO nao respondeu: aguarde as abertas liquidarem; se o
  painel nao atualizar, feche e reabra o painel, sem matar o motor.
