# Aceite 1: 11 papéis, sinal até resultado DEMO

Roteiro preparatório de 20/11/2026. Não iniciar na host por este documento. Smoke de autorização/saldo/uma proposta SEM compra é outro teste e não aprova esta cadeia. Aguardar orientação do responsável via Driver e manter coletor/executor existente intacto. Nada de REAL.

## Atualização de prontidão 20/11/2026 02:08

O texto histórico abaixo permanece como registro da preparação inicial. O transporte DOT/API nova já teve smoke read-only separado na host às01:22, usando contaDEMO/USD/active+pin, OTP/WSDEMO, saldo e uma propostaUSD1/900s, zero compras. O módulo VRTC antigo continua isolado e NÃO deve ser usado como fallback ou converter IDs DOT em VRTC.

Agora há binding tipado preparatório, reserva local opt-in, contexto de risco persistente, fronteira experimental STOP/write em transporte fake, parser de recibo/settlement e ledger unknown/bought_unrecorded. Nenhum desses blocos está ligado a compra operacional. Captura observada NO_BUY opt-in no bootstrap materializa IDs locais antes da coleta, guarda recibos retornados e mantém approved0/fonteTTL e conta não verificadas. Não reclassificar as provas de fixture como operação broker ou usar horários da IA como frescor da fonte.

Próximos bloqueios reais: proveniência/TTL nos provedores, preparo15min verificável, sessão executora dedicada, provisionamento de DB separado de leitura estrita no restart, STOP da UI no mesmo lock da escrita e aplicação idempotente da reconciliação/memória/JSON inclusive TIE. Unknown sem CID continua revisão manual. A fonte de despacho recebida usa janela pós-boundary60s; isso não altera a janela pré-entrada dos coletores. Não comprar antecipado. REAL continua sem caminho.

A cadeia ponta a ponta e os aceites1/5 ainda NÃO foram exercitados. Não executar o roteiro na host sem orientação explícita via Driver, nem alterar os processos existentes.

## Estado de prontidão

BLOQUEADO para operação ponta a ponta nesta versão. O host Forex atual mantém OBSERVE/DisabledOrders. O adapter `engine/ops/verified_demo_readonly.py` autentica VRTC DEMO e só lê saldo/proposta, sem buy e sem integração ao executor. A fronteira `engine/application/forex_execution_boundary.py` recusa até enabled=True. Não remover essas proteções para fazer uma demonstração passar.

Lacunas que precisam de corte e testes próprios antes da execução:

- Vincular fontes atuais, nove votos, duas leituras, sinal e decisão persistida exata a um intent elegível. A seleção congelada não concede execução. Não transportar fixture/shadow como se fosse operação broker.
- Resolver transporte e identidade: VRTC legado não é DOT/new API; nenhuma conversão de loginid ou metadado declarado pelo caller. Smoke incompatível deve abortar sem fallback silencioso.
- Implementar prova de STOP/geração no ponto efetivo de despacho, inclusive STOP após reserva e antes de await buy. Apenas kill na transação de reserva ou wrapper externo não fecha essa janela.
- Settlement do mesmo contrato/conta, reconciliação sem retry de compra, resultado confirmado alimentando memória e JSON. O runner shadow e o executor fake são provas separadas, não uma ponte já existente.

## Os 11 papéis a rastrear

| Papel interno | Nome no painel | Evidência exigida |
| --- | --- | --- |
| favor | Hikari | Voto direcional final, fonte e rationale |
| contra | Yami | Voto direcional final, fonte e rationale |
| analyst_technical | Kairo | Voto técnico e contexto atual |
| analyst_volatility | Raiden | Voto de volatilidade e contexto atual |
| analyst_news | Fumi | Voto de notícia com fonte atual |
| entry_timer | Tokei | Gate antes da IA, calendário/mercado, sem CALL/PUT |
| timemachine | Azathoth | Voto histórico com memória de escopo correto |
| analyst_context_score | Atlas | Leitura de contexto e ajuste limitado de confiança, sem voto CALL/PUT |
| synthesis | Fogueira | Síntese dos especialistas |
| multiround_debate | Hibana | Voto de debate, fonte rastreada |
| risk_debate | Mamoru | Voto de risco, fonte rastreada |

São nove direcionais + Tokei/Atlas, não onze votos. Ausência de uma fonte/papel precisa aparecer como indisponível, nunca substituída por texto/cache/direção inventada para preencher o painel. As artes de Hibana/Mamoru continuam placeholders até aprovação própria.

## Ensaio automatizado disponível agora, sem rede externa

Na raiz do checkout, com ambiente de desenvolvimento instalado e `ODT_HOME` temporário isolado:

```
python -m pytest -q tests/test_forex_context_role_runner.py tests/test_forex_numeric_collection.py tests/test_forex_synthesis_packet.py tests/test_forex_15plus15_acceptance.py tests/test_forex_role_pipeline.py tests/test_forex_run_cycle_gate.py tests/test_forex_executor_scope.py tests/test_forex_settlement.py tests/test_forex_shadow_json_export.py tests/test_verified_demo_readonly.py tests/test_verified_demo_reconnect.py
```

Interpretar o resultado por fronteira: coleta/contexto/seleção sem ordens; executor/settlement em cliente fake; memória/JSON de fixture ou hypothetical. Mesmo que todos passem, a cadeia operacional entre esses blocos continua não demonstrada. Não somar número de testes a execuções reais nem rotular esse comando como aceite 1 aprovado. Não usar o smoke para reaproveitar uma proposta antiga no ensaio futuro.

## Preflight futuro, antes de habilitar uma única entrada

1. Driver confirma PC, branch/hash, processo/raiz dedicados e janela autorizada. Registrar estado dos processos existentes antes e depois sem os parar. Nenhuma alteração em main ou ativação automática no restart.
2. Confirmar DEMO/USD/active+pin pela API nova e OTP/WS exato DEMO no transporte efetivo. DOT não é VRTC. PAT só no provedor privado, sem exportar token, URL OTP, IDs completos ou payload de autenticação.
3. Confirmar stake USD1, Rise/Fall 900s, par explicitamente selecionado entre os três permitidos. Uma posição por par, limite combinado USD10 virtual/diaUTC, cinco perdas consecutivas combinadas pausam60min, STOP durável, sem martingale. Não reduzir proteções para obter um sinal.
4. Conferir FF com frescor/mercado aberto, contexto e candle atual do mesmo par, estágio final15+15 e gate de risco. Se notícias/mercado/fontes/cota/identidade estiverem desconhecidos, o resultado correto é HOLD e teste não exercitado, não falha a contornar.
5. Demonstrar STOP bloqueando entrada no próprio build em cenário controlado antes da compra do ensaio. Se não houver barreira de despacho comprovada, NO-GO. Plano de encerrar deve continuar reconciliação read-only de contrato eventualmente já comprado, não apagá-lo do histórico.

## Execução futura controlada

| Etapa | Evidência a capturar | Critério |
| --- | --- | --- |
| Sinal | Par, timestampUTC, candle/origem/frescor e ID original | Fonte atual, sem símbolo sintético |
| Tokei | Decisão de gate e motivo/janela FF | Liberação atual explícita antes da IA |
| Coleta | Nove votos e duas leituras, IDs/versões/fonte | Papéis corretos, nenhum placeholder de dado |
| Síntese/final | Debate/síntese/Hikari/Yami e tempos15+15 | Ordem de estágios e fontes rastreáveis |
| Atlas | Contexto e ajuste de confiança até limite configurado | Não decide direção |
| Persistência | signal/decision exatos, intent e versão | Sem procurar por símbolo/epoch ambíguo |
| Proposta | Mesmo par/lado, USD1/900s, validade | Resposta atual da própria sessão |
| Reserva e despacho | Limites/STOP/gen válidos na reserva e escrita | Uma compra, nenhum retry automático |
| Contrato | ID retornado pela corretora e vínculo da ordem | Mesmo contrato/conta DEMO |
| Resultado | Terminal e profit confirmado da corretora | Não inferir lucro por candle nem ausência |
| Memória/JSON | Mesmo contrato/decisão, final único, partição DEMO | Replay não duplica; não reclassifica shadow |

Se não houver sinal elegível dentro da janela, registrar “não exercitado: sem sinal elegível” e parar. Não forçar CALL/PUT, baixar quórum, fabricar notícia ou disparar manualmente uma compra para preencher o roteiro. Se o broker recusar, registrar código sanitizado e parar no erro. Se houver timeout depois de possível buy, preservar unknown e reconciliar, nunca reexecutar compra.

## Fechamento e reporte

Confirmar situação final de cada contrato e pendência, saldo virtual comparável, limites/STOP persistidos, histórico/memória da conta correta e processos legados intactos. Voltar a compras OFF pelo caminho suportado, sem desligar reconciliação necessária de contrato aberto.

Reportar: hash e horário real, ambiente DEMO, etapas efetivamente exercitadas, IDs de rastreio não secretos, número de propostas/compras/resultados, saldo virtual inicial/final, duração e qualquer erro. Incluir somente prova relevante, sem arquivo privado, token, payload auth ou identificador completo da conta. Distinguir “roteiro pronto”, “mocks verdes”, “smoke read-only”, “cadeia operacional exercitada” e “aceite 1 aprovado”. Somente a última expressão exige toda a cadeia acima confirmada no PC do host.
