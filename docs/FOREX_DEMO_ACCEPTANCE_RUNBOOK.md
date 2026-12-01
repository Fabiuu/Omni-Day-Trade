# Preparação dos cinco aceites DEMO

Escopo atual: roteiro e automação mock dos casos 2, 3 e 4. Não é aprovação de corretora, Windows ou host. Nenhum segredo ou token deve aparecer nos relatórios. Execução completa 1 e ensaio ~2h 5 somente no PC do host, após orientação explícita do responsável via Driver. Não tocar no executor/coletor que já roda. REAL não faz parte dos comandos.

## Rodar os mocks

Na raiz do checkout com Python 3.12 e dependências de desenvolvimento já instaladas:

```
python scripts/forex_acceptance_mock.py --case all
python scripts/forex_acceptance_mock.py --case 2
python scripts/forex_acceptance_mock.py --case 3
python scripts/forex_acceptance_mock.py --case 4
```

O script cria uma pasta temporária exclusiva, com `report.json`, um log e JUnit por caso. `ODT_HOME` próprio por caso. Timeout 180s por processo pytest, nenhum comando para iniciar app/corretora. Retorno zero exige testes não vazios, sem falhas, erros ou skips. Status sempre `mock_passed` ou `mock_failed`, nunca aceite real. Não aceita casos 1/5 nem modo de operação. Não alterar testes anteriores para obter verde.

## 2. Tokei bloqueia entrada por notícia

Fixture HTTP FF High USD no instante da decisão, provider FF real e host de observação reais; relógio fixo. Os três pares USD devem gerar `high_impact_news`, HOLD `tokei_blocked`, zero chamadas IA e nenhuma passagem pelo executor desabilitado. Repetir queda de feed com cache frio e cache quente: `calendar_unknown`, log sem detalhe privado e sem ordens. Esse mock não prova horário real de notícia ou mercado real.

Prova futura na host: fonte e timestamp correntes, notícia High do par com janela -15/+30 minutos, leitura Tokei visível, log e saldo/ordens sem entrada nova. Não forçar operação para demonstrar bloqueio. Registrar versão, par, instante UTC/BRT e IDs de log sem conta/token bruto.

## 3. Queda de internet e reconexão automática

Composição de teste: `DerivClient` com socket totalmente fake + política `run_with_reconnect` existente + estado SQLite temporário. Primeira geração sofre desconexão simulada, política espera backoff fake e chama ciclo outra vez, nova geração não herda auth antiga e só ganha estado de auth após resposta fake nova. Socket antigo encerra; nada envia buy. Recusa fatal e STOP não retentam; falha persistente esgota budget. Reconectar é read-only/preparatório, não permissão para retentar compra ambígua.

A composição ocorre somente no teste, não conecta esse supervisor ao host operacional nem demonstra nova API DOT. Nenhum fluxo authorize real neste corte. Prova futura na host: interromper rede somente do candidato isolado, demonstrar bloqueio imediato, reconectar sem retry de buy, geração nova e fonte atual, reconciliar contrato eventualmente em aberto sem duplicar. Não derrubar rede global do host ou o processo existente. Sem controle isolado seguro, não executar esse experimento.

## 4. Fechar/reabrir com memória salva

Reusar prova de memória em dois interpretadores independentes: primeiro grava e fecha; segundo abre SQLite, obtém pacote/context_hash idênticos e integrity ok. Outra conta/escopo não recebe memória. Complementar com dois reopens do host e JSON exportado idempotente. Fixtures de decisões e resultados hipotéticos permanecem rotuladas, nunca saldo ou settlement de broker.

Prova futura na host: registrar ID/contagem/hash antes de fechar pelo próprio app, confirmar fim de seus processos, reabrir versão idêntica e raiz isolada, validar histórico/memória/pendências sem duplicação e sem iniciar entrada automaticamente. Não abrir nem modificar DB do executor existente.

## 1 e 5. Ainda não executar aqui

1: provar cadeia dos 11 papéis até contrato DEMO e settlement confirmado, com IDs rastreáveis e limites USD 1/900s/uma posição por par/streak/latch/STOP. Testes unitários, shadow e painel read-only não substituem isso.

5: ~2h contínuas somente no PC indicado. Antes, definir baseline/amostragem de RAM/CPU e contagem de chamadas/mensagens Deriv (nunca segredo do token). Registrar duração real, pico e evolução, desconexões/erros/ordens e verificação final. Não simular duas horas acelerando relógio e não declarar desempenho pelo mock.

Wiring operacional permanece OFF por padrão e True recusado até resolver identidade de sessão no mesmo transporte e STOP na fronteira real de despacho. Roteiro não autoriza ligar conta, gastar, REAL ou iniciar ensaio na host.
