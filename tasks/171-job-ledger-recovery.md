# T171: recuperação explícita de job de modelo interrompido

`ModelJobLedger.reconcile_interrupted` permite fechar reserva ativa após restart/overrun sem editar SQLite manualmente. Requer parada/revogação/quota verificadas externamente (True exato), relógio/counters reais inteiros conhecidos e reason code fixo. Contagem desconhecida continua bloqueada. Não faz rede/parada nem concede permissão.

Fecha apenas como failed, sem output_digest. Contadores reservados nunca diminuem; se o gasto real excede a reserva, eleva os contadores cobrados ao máximo. Tetos diários continuam bloqueando próximo job; input digest dedup preservado. Não produz snapshot, ordem, peso ou calibração.

23 testes novos +5ledger anteriores=28focados;1862globais,2avisos antigos,40,51s. Simulação somente offline com banco/fakes. Nenhum serviço/modelo executado.
