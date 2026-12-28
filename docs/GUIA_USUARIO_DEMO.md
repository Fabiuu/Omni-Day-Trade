# Guia do usuario — Omni Day Trade (DEMO)

## Instalacao

1. Baixe o instalador e confira o hash publicado.
2. Execute, escolha a pasta e conclua.
3. Abra o painel: ele nasce em DEMO.

## Primeira abertura (setup inicial)

O app nasce em DEMO e abre a Configuracao Inicial. Etapas
obrigatorias: token Deriv DEMO, chave de IA, senha de backup com
teste de recuperacao e aceite dos termos. O botao Finalizar so
libera com as obrigatorias provadas; Google/Drive e relay sao
opcionais.

Token Deriv DEMO:

1. Crie a conta na Deriv e abra a conta **DEMO em USD** (uma so
   conta demo USD ativa: mais de uma, ou demo em outra moeda, e
   recusada pelo setup).
2. Na Deriv, gere um token de API do tipo **PAT** (formato
   `pat_` seguido de 64 caracteres hexadecimais). Token antigo de
   outro formato e recusado.
3. Cole o token no card **Deriv** da Configuracao Inicial. O app
   valida na API que a conta e DEMO/USD/ativa antes de gravar, e o
   token vai so para o cofre do Windows. Nunca coloque token em
   arquivo de configuracao em claro.

Chave de IA: gere a sua chave gratuita no provedor (NVIDIA, Groq,
Gemini ou OpenRouter) e cole no card correspondente. O setup
valida a chave no provedor antes de gravar: chave recusada nao
grava nem marca a etapa.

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
