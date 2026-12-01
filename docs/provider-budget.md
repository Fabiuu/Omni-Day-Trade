# Myfxbook: orçamento persistente offline T91

ProviderBudget usa arquivo SQLite compartilhado pelos chamadores desta aplicação. Limite máximo100 tentativas em24h corridas; reserva transacional BEGIN IMMEDIATE antes da tentativa, sem reembolso. Não é orçamento global da conta: clientes externos e outro arquivo SQLite não são conhecidos. Usar um arquivo durável único para todos os processos da aplicação; apagar/substituir banco perde histórico. O banco não guarda XML, senha, conta nem API key.

IDs repetidos retornam denied/duplicate, nunca licença para refazer chamada. Histórico não é podado e não há reset/refund/prune no runtime. Configuração é persistida por provider e divergências bloqueiam. Relógio regressivo é bloqueado inclusive após reinício; relógio é dependência confiável, não timestamp escolhido em cada chamada. Saltos para frente do relógio real continuam um risco operacional: não há fonte de tempo remota verificada. Erro/lock/corrupção de SQLite bloqueia a reserva. BEGIN IMMEDIATE serializa processos, não depende só do lock Python.

O adaptador opcional aceita persistent_budget, permanece desligado por padrão e só processa XML injetado offline. Sem esse objeto explícito, o limitador legado ainda é só em memória. Parsing inválido consome a reserva. O parâmetro não liga rede nem forex automaticamente. Para coleta futura, reservar ANTES da chamada HTTP, inclusive tentativas que falham, e não duplicar a reserva na etapa de parsing. Não há coletor HTTP nesta tarefa. Os testes de processos foram feitos no Linux do Codespace, não no Windows do PC.

Termos de referência: https://www.myfxbook.com/api e https://www.myfxbook.com/terms . Aceitação pessoal não é licença do fornecedor. Sem ordens, dinheiro, login ou redistribuição de dados brutos.
