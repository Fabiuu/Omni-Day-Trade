# Spec — lock de pausa do orquestrador (parada segura)

Ordem na fila: depois de rate_limited e do #439. Spec aprovada.
Não toca nos arquivos do rate_limited nem do #439.

## Problema provado

Com `PAUSA_NORMAL` segurada, o filho bloqueia compras, mas o pai
(orquestrador) abre novos sub-episódios. Contraprova offline
2026-12-12: 2 contratos pendentes liquidaram e o pai abriu 3
sub-episódios novos. Pausa no filho não é parada segura.

## Regra

O pai consulta `PAUSA_NORMAL` antes de abrir qualquer sub-episódio
A/B. Pausa ativa = nenhum sub-episódio novo. O consumidor de
liquidação continua vivo até pendentes = 0 na mesma sessão.
Só então STOP.

## Estados

- `rodando`: pai pode abrir sub-episódio; filho compra normal.
- `pausando`: pausa adquirida; pai não abre sub-episódio novo;
  filho não envia ordem nova; liquidação segue consumindo.
- `drenado`: pendentes = 0 na mesma sessão; pronto pra STOP.
- `parado`: STOP emitido após drenado; nada reabre sozinho.

Transições só nessa ordem. `pausando -> rodando` só por liberação
explícita de quem pausou, nunca por timeout.

## Quem adquire e solta

- Adquire: operador/supervisor que pede a parada (mesmo ator que
  hoje segura `PAUSA_NORMAL`), uma vez, idempotente: adquirir de
  novo em `pausando` é no-op registrado.
- Solta: só o mesmo ator, explicitamente, ou o STOP final após
  `drenado`. Nenhum filho solta a pausa do pai.
- O pai nunca adquire nem solta por conta própria.

## Timeout

- Sem timeout que libere a pausa nem que force STOP com pendente.
- Timeout só de observação: se `pausando` passar do limite
  configurado com pendentes > 0, alerta no painel/log com
  pendentes e tempo, e continua drenando. Nunca mata o consumidor
  de liquidação nem abre sub-episódio pra "destravar".

## Crash / restart

- Pausa é estado persistido, não só memória: restart em
  `pausando` volta em `pausando`, sem abrir sub-episódio, e
  retoma a drenagem dos pendentes da mesma sessão lógica.
- Estado ausente/corrompido = fail-safe: trata como `pausando`
  (não abre sub-episódio, não compra) até leitura válida ou
  liberação explícita. Nunca volta comprando por dúvida.
- Restart não conta como drenagem: recuperação na próxima
  inicialização não substitui pendentes = 0 na mesma sessão
  para o aceite da longa.
- Modo DEMO/REAL não muda por causa da pausa nem do restart.

## Testes de aceitação

1. Pausa ligada com pendentes: 0 sub-episódios novos abertos.
2. Consumidor de liquidação vivo durante toda a drenagem;
   pendentes chegam a 0 na mesma sessão.
3. Log de execução: 0 ordens enviadas após o timestamp da pausa.
4. Só depois de drenado o STOP sai; STOP antes de drenar falha.
5. Adquirir duas vezes: segundo acquire é no-op, estado igual.
6. Filho tentando soltar: recusado, pausa segue ativa.
7. Timeout de observação estourado com pendente: alerta sai,
   pausa segue, nenhum sub-episódio abre, nada é morto.
8. Crash simulado em `pausando` + restart: volta `pausando`,
   0 sub-episódios novos, drenagem retoma.
9. Estado corrompido/ausente: fail-safe pausado, 0 compras.
10. Controle: sem pausa, sub-episódios abrem normal (captura
    funciona) e o ciclo de 15 min segue igual.

Aceite da longa DEMO só com 1–4 provados no pacote corrigido
e remarcação do dono. Só DEMO, free tier, sem cortar teste.

## Ajustes aprovados (Quest, 2026-12-13)

1. **Atomicidade check-then-act:** checar `PAUSA_NORMAL` e abrir o
   sub-episódio é uma operação atômica — mesmo lock, ou
   compare-and-set com versão/epoch da pausa. Teste de aceitação
   novo: pausa adquirida entre o check e a abertura resulta em
   0 sub-episódios novos.
2. **Persistência com sessão:** a pausa persiste com id da sessão
   lógica + ator + timestamp. No restart, só retoma a drenagem dos
   pendentes dessa sessão. Teste novo: pendente de sessão antiga
   não é reaberto nem drenado como se fosse da sessão atual.
