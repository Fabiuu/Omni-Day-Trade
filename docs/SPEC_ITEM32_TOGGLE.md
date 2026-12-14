# Spec item 32 — toggle remover entradas forcadas

Estado atual (provado no codigo, nao reimplementar):

- O toggle ja existe no painel (secao Operacao da configuracao).
- Chave: `demo96_sem_entradas_forcadas`, default desligado (False).
- Escrita por POST /config/preferencias; a fonte da verdade e o
  arquivo de preferencias locais do motor, nao o navegador.
- O navegador guarda apenas um espelho local; sem servidor local,
  o painel avisa que a preferencia ficou so local.
- Leitura fail-closed: chave ausente ou valor nao-booleano = OFF.
- O runner le a preferencia a cada ciclo; a mudanca vale a partir
  da proxima borda, sem reiniciar e sem cancelar entrada aberta.

Contrato:

- Desligado: comportamento vigente, forcada sai marcada quorum=nao.
- Ligado: entradas forcadas nao sao enviadas; a decisao de nao
  enviar fica registrada como as demais decisoes.
- A spec nao cria chave nova nem muda regra do motor; ela fixa o
  contrato e o aceite do que ja esta ligado.

Aceite (dado/quando/entao):

- Dado toggle desligado, quando nao ha quorum, entao a forcada sai
  marcada quorum=nao como hoje.
- Dado toggle ligado, quando nao ha quorum, entao nenhuma forcada
  e enviada e a decisao fica registrada.
- Dado forcada aberta, quando o toggle muda, entao ela segue ate
  liquidar normalmente.
- Dado preferencia ausente ou invalida, quando o painel abre,
  entao o toggle aparece desligado, sem inventar estado.
- Dado sem servidor local, quando o toggle muda, entao o painel
  avisa que a preferencia ficou so local.
