# Myfxbook Community Outlook: limites do adaptador offline

## Uso e termos

O uso deste adaptador foi solicitado para avaliação pessoal/demo em 7 de novembro de 2026. Essa decisão não concede licença do fornecedor nem elimina obrigações dos termos. Os termos gerais deixam risco de reprodução/redistribuição; não há licença aberta presumida. Qualquer coleta real exige nova revisão de condições e autorização aplicáveis.

Referências: https://www.myfxbook.com/terms e https://www.myfxbook.com/api

## Implementação T87

- Sem rede, login, credenciais, scraping ou ordens. Nenhum dado real foi coletado por este módulo.
- XML injetado de até 1 MB, UTF-8; DTD e entidades rejeitados.
- Apenas símbolo, proporções long/short, horário local de coleta e avisos de qualidade são retornados e armazenados. XML bruto, contas, volumes e preços médios não são armazenados nem redistribuídos.
- Proporções são posicionamento de uma amostra de varejo, não probabilidade de acerto nem fluxo institucional representativo.
- Horário de coleta fornecido pelo chamador não equivale a publicação do fornecedor. Rejeita futuro e idade superior ao TTL, cujo teto local é 1 hora. Cache e leitura SQLite usam a idade da coleta e o relógio atual.
- Desligado não cria tabela, não grava e não devolve cache/dados do banco.
- Não há ligação ao score, aos agentes de decisão ou ao executor de ordens.

## Limites para eventual coleta

O contador local tem teto de 100 tentativas em janela de pelo menos 24 horas. É estado em memória de um único processo: reinícios, concorrência e outros clientes não são cobertos. Não é um orçamento global do fornecedor. Antes de qualquer coletor real são necessários orçamento persistente compartilhado, autenticação por fluxo seguro, validação das condições atuais e parada em throttling/bloqueio. Não há coletor real nesta entrega.

Não treinar modelos com estes dados, não redistribuir payload bruto e não tentar contornar limites com contas ou chaves extras. Avaliação offline e testes sintéticos não comprovam acesso real, qualidade preditiva ou autorização do fornecedor.
