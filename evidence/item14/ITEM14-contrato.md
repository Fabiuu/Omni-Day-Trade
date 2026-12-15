# Item 14 | Sombra antes de disputar perna ou vaga

## Contrato mínimo

O candidato válido com confiança efetiva em `[0,55; 0,65)`, regime `sideways` e não forçado recebe `mercado_lateral_sombra` antes da disputa do plano. A confiança efetiva é a saída já existente da calibração, inclusive o caminho de confiança bruta quando não há mapa. A sombra fica visível no registro, com stake zero, sem `proposal_id`, sem aplicar, sem consumir limite diário, perna ou vaga. Não mudar a classificação de outros tipos de sombra, o teto de três, a ordenação por confiança, o universo permitido, a regra de 1 entrada efetiva por par ou a proibição de perna repetida. Não mudar o calendário, Tokei, STOP, PAUSAR ou qualquer gate de execução.

Separar no limite de validação do seletor, para que dados inválidos ou fora do universo continuem passando pelo mesmo caminho de recusa. Compartilhar o predicado da regra com `stake_final`, sem duplicar o valor dos limiares. O seletor existente deve receber os candidatos que ainda disputam entrada, na mesma ordem anterior. O plano combina a sombra e as entradas para auditoria, preservando a ordenação original quando não há sombra do item 14. A cascata do limite continua sendo aplicada só a entrada executável.

Invariante de duplicata: no runner, a entrada vem de um conjunto de símbolos únicos; o plano também é chamado diretamente em testes. Não gerar dois registros de plano com o mesmo símbolo nem burlar a regra de uma entrada efetiva por par. A proposta de menor alcance é manter a semântica anterior para entradas duplicadas fora do contrato do runner até decidir o tratamento de auditoria de um mesmo símbolo ao mesmo tempo em sombra e em reserva. Não reutilizar esse caso fora do contrato como justificativa para ocupar perna/vaga de uma sombra lateral única.

## Aceite antes de publicar

- Os dois nodeids que dão B=2 no head `560b1cc0494227ae430da2783093dd4abaeb6495` passam com os mesmos asserts (perna repetida/teto de três). Verificar o caso inverso: dois sinais realmente elegíveis com a mesma perna ainda competem e quarto elegível continua recusado.
- Matriz sem disputa mantém 65/101 sombras no lateral (10 da regra 14), 55/101 no tendencial (0 da regra 14), 36/46 aplicações simuladas e tendencial idêntico ao controle sem regime. Calibração atravessa o mesmo limiar; falso bool, símbolos fora do universo e direções inválidas não criam sombra válida.
- Preservar ordem/limites do plano em casos sem a regra 14, limite diário em cascata, sombra registrada antes do aplicador, uma entrada efetiva por símbolo, sem débito de limite por sombra.
- Repetir 23 testes originais de regra/fiação e 24 de calendário/Tokei e composição, mais testes existentes de plano, seletor, reservas e dispatch sync/async. No recorte Tokei, não liberar bloqueio nem exigir nova janela por horário convencional de fim de sessão. PC/corretora fora; só transporte simulado.
- Parar com nodeids se B>0. Preservar testes existentes byte a byte. PR #328 é independente, sem esta alteração.
