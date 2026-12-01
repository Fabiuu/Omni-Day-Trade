# Contexto forex offline: FXNewsBias e CFTC COT

## Entrega T84

Parsers e construtores de contexto sem rede, credenciais ou ordens. Os construtores retornam `None` por padrão (`enabled=False`). Não há integração ao score, decisões ou executor. Forex não foi habilitado na lista de ativos do motor. Não houve coleta real nem teste de benefício preditivo.

## FXNewsBias

O parser usa o contrato `fxnb.sentiment.v1`: oito moedas na ordem USD, EUR, GBP, JPY, AUD, CAD, CHF, NZD; score inteiro não booleano entre 0 e 100; bias Bullish/Bearish/Neutral; datas com timezone. Preserva a atribuição recebida, exige texto e URL e não exporta scores numéricos no contexto. O contexto mostra só bias de cada moeda e aviso de atraso. Não interpreta bias como taxa de acerto ou gatilho de curtíssimo prazo.

Cada horário `updated_at` deve ser anterior ou igual a `generated_at`; o construtor exige que geração e todas as moedas tenham até 8 horas frente ao relógio de avaliação. Esse TTL é uma escolha local, não SLA do fornecedor. Pares precisam ter duas moedas distintas conhecidas e whitelist explícita. FXNewsBias não gera contexto de índices neste módulo.

Referências: https://fxnewsbias.com/developers e https://fxnewsbias.com/terms

A API gratuita tem atraso e limite publicado de 25 consultas/dia. O contador local é opcional, em memória e limitado a 25 por dia UTC; não representa orçamento global persistente. Não existe cliente de rede nesta entrega. Não redistribuir feeds brutos nem treinar clone dos scores; preservar atribuição e revisar termos antes de coleta real.

## CFTC COT

O CSV aceito é um contrato NORMALIZADO INTERNO, não o CSV oficial direto. Exige `published_at`, `as_of_date`, `market_code`, `market_name`, `noncomm_long`, `noncomm_short`, `publication_source_url`. Publicação deve vir de evidência externa explícita, nunca ser deduzida de uma sexta-feira ou confundida com a data das posições.

Campos opcionais `noncomm_spread`, `comm_long`, `comm_short`, `total_long`, `total_short` ficam `None` quando ausentes. Ausência não vira zero nem posição flat. Campos presentes precisam ser inteiros não negativos. Proveniência da publicação não pode ser vazia.

O chamador fornece mapeamento exato símbolo para código CFTC. Não há escolha da primeira linha. Seleciona a publicação elegível mais recente do código correto, sem futuro e até 14 dias; a data das posições deve anteceder a publicação. TTL é regra local. Direção noncommercial/commercial é resumo de posicionamento em futuros, não prova de direção do par spot nem probabilidade de acerto. O atraso informado é calculado entre as datas fornecidas, não fixado em 72 horas.


Referências: https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm e https://www.cftc.gov/WebPolicy/index.htm

## Pendências para coleta real

São necessários transformação fiel do formato oficial, origem verificável da publicação, validação dos mapeamentos de instrumentos, orçamento persistente de API e revisão dos termos atuais. Testes são offline com dados sintéticos. Nenhum desses testes autoriza conta real ou comprova rentabilidade.
