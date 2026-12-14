# Spec item 32 — toggle remover entradas forcadas

- Toggle no painel, desligado por padrao de fabrica.
- Ligado: entradas forcadas nao sao enviadas; decisao registrada.
- Desligado: comportamento atual, forcada marcada quorum=nao.
- So painel/configuracao; nenhuma regra do motor muda aqui.

## Contrato da flag

- Default: desligado, comportamento atual preservado.
- Estado persiste por conta DEMO, entre sessoes do painel.
- Mudanca no meio vale so para as proximas entradas; entrada
  forcada ja aberta nunca e cancelada pelo toggle.
- Implementacao no motor e da Instinct; aqui so o contrato.

## Aceite (dado/quando/entao)

- Dado toggle desligado, quando nao ha quorum, entao a forcada
  sai marcada quorum=nao como hoje.
- Dado toggle ligado, quando nao ha quorum, entao nenhuma forcada
  e enviada e a decisao fica registrada.
- Dado forcada aberta, quando o toggle muda, entao ela segue ate
  liquidar normalmente.
