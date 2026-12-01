# Caminho operacional Forex DEMO: contrato de wiring, etapa 1

Status: desenho para revisão, nenhuma compra habilitada. Base 5debc70cbd1aff93767aae9143312031ab331a01. Não altera host de observação, Executor existente ou processos do host. Não é aceite Windows nem uma das cinco provas operacionais.

## Escopo e decisão de composição

Criar uma composição nova, separada do `run_forex_demo` e da página somente leitura. A flag de execução terá default OFF. Ligar uma flag não prova sessão, fontes atuais ou autorização. Nenhum caminho REAL, serviço automático, credencial ou novo processo neste corte.

Reusar `Executor`, `RiskManager.reserve_forex_intent`, `forex_control`, `forex_streak`, `forex_settlement`, intent schema e persistência existentes, sem duplicar suas tabelas ou afrouxar testes. Manter `BuyPort` e `DemoExecutionHarness` como protótipos offline, nunca convertê-los em transporte real por metadata. A seleção `Selection` continua com `execution_allowed=False`; não modificar esse valor. Um futuro adaptador deve validar evidência original e construir uma `Decision` persistida separada, sem tratar o retorno de seleção como autorização.

## Limites a preservar

Somente DEMO, USD 1 por contrato, Rise/Fall, duração 900 segundos. Pares frxEURUSD, frxGBPUSD, frxUSDJPY. Sem martingale. Uma intenção/contrato ativo por par, os três pares podem coexistir. Controles compartilhados da sessão: pausa 60 minutos após cinco perdas consecutivas na ordem de settlement, ganho zera contador; latch de perda líquida diária USD 10 virtual até virada UTC; kill persistente lido na mesma transação da reserva. Erro, sessão inválida ou desconexão bloqueiam novas entradas. Contrato já comprado continua sob reconciliação read-only, nunca uma segunda compra para recuperar resposta perdida.

Esses limites vêm dos originais de 18/11: 11:56 sessão Forex paralela; 16:18 sobreposição por par; 19:31 regras de streak/kill/latch. Instrução posterior de construir o app não revoga esses controles. Não impor regra antiga de uma única posição global nem remover a proteção de USD 10 por inferência.

## Sequência proposta e quem detém cada fronteira

1. OFF: retornar estado desabilitado sem criar DB, ler segredo, construir cliente, tocar rede ou avaliar callbacks. Testes com bombas em todas essas fronteiras.
2. Preparação manual separada: raiz nova e DB/lock isolados, identidade de processo e sessão, schema existente validado. Não abrir DB ou lock do host. Defaults de logger para destino explícito fora do checkout.
3. Autenticação: adapter próprio verifica a conta DEMO/USD ativa a partir da conexão e fonte de conta efetivas; a mesma instância detém proposta, despacho e reconciliação. Fábrica não disponível neste corte. Conta/ref do chamador não é prova. Invalidar geração em reconnect, troca de conta, STOP ou falha; nenhum buy enquanto a geração não estiver verificada de novo.
4. Dados e decisão: feed Forex atual, calendário FF válido e não stale, mercado aberto por fonte verificada, Tokei antes de IA; nove votos e duas leituras, Atlas altera confiança após direção. Respeitar fase final 15+15 e atualizar fonte após resultado anterior. Não converter cache antigo, fixture, winner diagnóstico, voto ausente ou histórico restaurado em sinal executável.
5. Ponte para persistência: validar direção CALL/PUT, símbolo/duração/stake, fontes, prazo e IDs originais; guardar signal/decision/votos e versões. Escolher o ID persistido exato, não depender de correspondência ambígua por símbolo/epoch. Não introduzir teste que reescreve um artefato anterior para torná-lo elegível.
6. Proposta: conta, moeda, geração, lado, valor total e validade conferidos na resposta real. Ask USD 1 e payout mínimo configurável existente. Sem transação SQLite atravessando rede.
7. Reserva: reusar reserva atômica e seus checks de sessão/risco/kill/posição. Erro antes de envio deixa estado sem buy; erro após possível envio deixa intenção ativa/unknown. Nunca retry automático de buy.
8. Último despacho: STOP e geração precisam ser checados na fronteira de escrita efetiva, depois de qualquer await/fila. Wrapper antes de `Executor.execute` não basta. Um callback que apenas enfileira envio não prova exclusão STOP. Não manter lock de DB durante rede. Necessária solução explícita para transporte async antes de habilitar.
9. Resultado: uma assinatura do próprio contract ID, identidade da conta e geração preservadas; terminal sem profit confirmado é indisponível, não profit zero. Reusar commit atômico de ordem/intent/resultado/risco; só settlement confirmado alimenta memória verificada. JSON hipotético continua separado e não pode virar resultado da corretora.
10. Parada e restart: STOP durável impede novas reservas, erro não se rearma sozinho. Reabrir consulta pendências e reconcilia contratos próprios antes de admitir outra compra. Falha ambígua não é prova de ausência no portfolio.

## Lacunas concretas antes da etapa de ligar

- `engine/data/forex_proposal_transport.py` é read-only e exige o endpoint novo DEMO e evidência REST/OTP de conta DOT. Não possui buy. `engine/ops/demo_guard.py`/Executor usam loginid VRTC e proveniência antiga. Não fazer cast DOT para VRTC, não inventar loginid, não reaproveitar uma declaração estática de sessão como verificação atual.
- `Executor.execute` consulta proposta, reserva, depois faz await de buy. Kill na reserva é testado, mas a composição operacional precisa uma barreira STOP/geração no despacho real, inclusive chegada de STOP depois da reserva.
- Runner Forex atual termina em HOLD e host usa OBSERVE/DisabledOrders. É uma fronteira intencional, não bug a remover por flag. A composição operacional nova precisa receber decisão e evidência tipadas sem mexer nessa promessa.
- A interface v7 atual é somente leitura. O botão REAL não tem handler. Um futuro botão PARAR usa endpoint específico de stop durável, nunca o endpoint legado start/stop sem autenticação do painel.

## Testes por corte, sem compras reais

A. Arquitetura e OFF: default OFF, True não habilita enquanto adapter final não existir, zero I/O/callbacks, host antigo e painel continuam sem ordens, imports auditados e testes anteriores intactos.
B. Sessão: REAL, USD divergente, conta errada, geração alterada após await, reconexão não autenticada e evidência do caller recusadas antes de transporte. Apenas fakes neste corte.
C. Decisão: final vencido, símbolo/duração/stake errados, fonte velha, FF stale, Tokei bloqueado e decisão duplicada recusados. Simular perda não aumenta stake.
D. Corrida STOP: STOP antes da proposta, durante await, entre reserva e despacho e no restart. Até o limite de despacho comprovado, nenhum buy; depois de possível despacho, unknown/sem retry. Evidência não deve prometer cancelar compra já enviada.
E. Persistência: perdas nos três pares/ganho/latchUTC/restart, ID de contrato e settlement replay, gravação falha após buy, histórico e memória por conta, sem duplicação de JSON.
F. Só após A-E e adapter real verificado: preparação para as cinco provas DEMO oficiais e Windows nativo. A existência de testes ou desta nota não concede autorização operacional.

Próxima entrega proposta: contrato mínimo do adapter de sessão/despacho e um teste OFF com transportes-bomba. Não ligar o novo caminho enquanto as duas lacunas de autenticação e STOP no despacho permanecerem abertas.
