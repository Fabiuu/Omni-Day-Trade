# Matriz integrada offline,07/11/2026

Resultado deste checkpoint:1350testesgeraisaprovados,2avisosantigos. Subconjunto
focado:483aprovados em20.60s no mainccb26c4, com JUnit por componente em log local.

| Componente | Fluxo esperado e verificacao | Resultado offline |
| --- | --- | --- |
| Candles/import | Identidade,OHLC,UTC,fechamento,duplicatas/gaps,sem reparo silencioso | testes96/98:131aprovados |
| Transporte | Escrita atomica,roundtrip,clockfuturo,TTL,symlinks,arquivoinvalido | testes74/85/94:104aprovados |
| RSS | Parser/cache/erro e isolamento do caminhoR_100 | teste26:4aprovados, semfeedrealconsultado |
| Forex/contexto | Parsers,pares reais,publicacao/COT e exclusao de sinteticos | testes84/87:113aprovados; modulo isolado,semativacao |
| Dominios/agentes | SemBinance/forex/macro/calendario nos agentes sinteticos; allowlists separadas | testes65/76/111:24aprovados |
| Orchestrator | Granularidade60,fechamento antesLIMIT e fronteira de minuto | testes107/109:6aprovados |
| Avaliacao/proxy | Captura→features→shadowconfidencesemcalibrarhistoricoOHLC | teste97:24aprovados |

Contagens reconciliadas com JUnit:131+27+50+104+4+113+24+6+24=483.

## Gates que continuam abertos

- CSV real do DTrader ainda nao recebido/validado; feedWS520nao resolvido.
- Ingestao ao vivo→doisprodutoresreais→agentes→paper avaliado continuamente
  ainda nao demonstrada. Falta medir latencia, quota, RAM/CPU e frescor em carga.
  anteriores, mas nao reexecutados aqui. Sucesso anterior nao prova servico24/7.
- Treino/validacao/teste devem usar mesmo produtoR_100Rise/Fall,proveniencia
  separada. Nao misturar calendariosforex/noticiascomo causa deR_100.
- Placar legado agente+regime ainda nao possui identidade completa de produto;
  precisa isolamento antes de influenciar pesos no novo foco.
- MapeamentoRise/FallvsCALL/PUT inconsistente na pagina oficial: bloquear caminho
  de ordem ate resolver. Nenhuma ordem real ouDEMO nesta bateria.
- Forex ao reabrir e trilha isolada, com horario/fonte/contrato validos e
  autorizacao/travas antes de qualquer operacao, nao ativacao automatica.

## Proxima prova integrada

Usar entrada fixture unica com clock congelado, dois snapshots do mesmoR_100,
mesmo corte fechado e prova de contexto identico entre agentes. Injetar falhas
individualmente: fonte atrasada,futuro,snapshotausente,erroprodutor,reinicio,
limite de quota e timeout. Exigir corte observavel e paper bloqueado, sem
substituir snapshot antigo como fresco. Depois repetir com dados reais somente
quando feed e proveniencia forem validados. Reportar capacidade e bloqueios,
nao status"pronto" pela simples soma de testesunitarios.
