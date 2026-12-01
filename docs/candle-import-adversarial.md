# Auditoria de importação de candles T98

Cobertura independente proposta pelo Nemotron3Ultra, revisada e corrigida antes de integrar. Só fixtures sintéticas e arquivos temporários. Não faz rede/coleta nem prova execução Windows, autenticidade da origem ou resultado de contrato demo.

A primeira rodada foi interrompida sem arquivos úteis depois de leituras fora do foco. A segunda entregou testes, mas o primeiro pytest nem coletou: a tabela parametrizada misturava tuplas de2 e3 elementos. A revisão corrigiu o gerador e os demais erros de fixture antes de usar o resultado:

- Aspas literais no símbolo não são a mesma coisa que um campo CSV entre aspas. O caso válido agora testa o CSV corretamente.
- Offset exige timezone(timedelta(...)), não timedelta como tzinfo.
- O caso WAL agora abre WAL de verdade e mantém a conexão aberta durante a leitura. O teste anterior não ativava WAL.
- Granularidades maiores agora são escritas no CSV e têm um as_of que permite fechamento. Não mudamos a regra de produção para salvar fixtures ruins.
- Casos de candle aberto usam epoch igual a as_of, sem confundir com epoch futuro/desalinhado.
- SQLite perde o tipo bool original: False vira inteiro0, que é epoch válido. Não alegamos que o importador consegue recuperar/rejeitar esse tipo original.
- Arquivo acima do limite é criado de forma esparsa para testar o limite de tamanho sem um laço de milhões de escritas.

São109 casos após a revisão. Cobrem tipos/preços/epochs, cabeçalhos, duplicatas, desordem, símbolos/granularidades, horários/limites de fechamento, lacunas, sidecar, snapshot/hash, fonte preservada, WAL, schema/view e limites. Os testes anteriores T96 cobrem também inteiro de5000 dígitos, symlink de diretório e limite reduzido de busca SQLite. Não foram encontrados novos defeitos de implementação nesta rodada depois das correções T96; falhas de fixture não são bugs do produto.

Uma aprovação dos testes próprios do modelo não basta. Os testes foram executados novamente pelo revisor, e a suíte global é conferida antes da integração.
