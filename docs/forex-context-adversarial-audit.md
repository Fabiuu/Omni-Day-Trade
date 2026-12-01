# Auditoria offline forex T93


Corrigido na revisão: construção direta de ForexSentimentContext aceitava atribuição vazia e URL inválida. Os builders já preenchiam esses campos, mas o objeto agora também exige texto não vazio e HTTP(S). Testes que congelavam o defeito como comportamento esperado foram substituídos por rejeição obrigatória.

Três falhas iniciais eram fixtures inválidas: número CSV entre aspas ainda é inteiro válido; regex excessivamente específica para símbolo de comprimento inválido; milhares com vírgula sem aspas quebravam colunas. Corrigidas sem alterar o parser.

Limites: os testes não atestam licença nem disponibilidade das fontes. O objeto de contexto aceita extra arbitrário de código interno; somente builders autorizados devem alimentar o motor. Não é um sandbox contra código Python hostil. O campo delayed e delay_hours é preservado como recebido e deve ser interpretado com timestamps. COT delay_hours inteiro trunca frações, não é relógio de publicação preciso. Tudo continua default off/context-only.
