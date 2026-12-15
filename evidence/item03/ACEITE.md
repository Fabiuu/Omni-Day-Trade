# Item 3: aprendizado em sombra por par e hora

Modo: DEMO simulado, sem conta real, rede externa ou uso do PC de operação. Código verificado no checkout limpo `7dd7c983a3c6d267533ab7a1fc286e0046a65cad`. Implementação [#203](https://github.com/Fabiuu/Omni-Day-Trade/pull/203), fiação do ciclo [#218](https://github.com/Fabiuu/Omni-Day-Trade/pull/218).

No recorte, a sombra ligada marca e registra pares e horas sem reordenar, retirar ou vetar candidatos. Desligada, não lê o journal nem grava estado. Com dados insuficientes ou não verificáveis, não propõe bloqueio. A regra pura avalia o segmento com pelo menos 30 resultados liquidados e a margem mínima de 2 pontos percentuais abaixo do break-even; não confundir esse resultado da avaliação com veto no runner. O teste de fiação verifica a conexão do runner e a chave da marca no log.

A [prova compartilhada dos itens 3 e 10](../item10/ACEITE.md#prova-offline-compartilhada) teve 36 casos únicos, `EXIT=0`, 0 falhas, 0 erros e 0 skips. Não contar a mesma execução duas vezes. A prova é offline e não demonstra marcação, frequência ou efeito de pesos em sessão integrada no PC.
