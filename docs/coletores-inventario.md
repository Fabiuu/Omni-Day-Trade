# Inventário de Coletores - Omni Day Trade

Este documento lista todos os coletores identificados no repositório, seus arquivos de origem e o tipo de dados que coletam.

## Tabela de Coletores

| Coletor | Arquivo | O que Coleta |
|---------|---------|--------------|
| **COLETOR CONTÍNUO (PRINCIPAL)** | | |
| coletor.py | engine/coletor.py | Entrypoint principal do coletor contínuo (Deriv ticks públicos) |
| collector_work.py | engine/collector_work.py | Ponte stop(threading.Event) -> asyncio para o coletor contínuo |
| collector_health.py | engine/collector_health.py | Observação local de frescor dos registros persistidos pelos coletores |
| **COLETORES DE DADOS** | | |
| deriv_client.py | engine/data/deriv_client.py | Cliente assíncrono para o WebSocket da Deriv (ticks e candles) |
| forex_public_feed.py | engine/data/forex_public_feed.py | Pure bounded forex feed (candles públicos) |
| macro_collector.py | engine/data/macro_collector.py | Coletores macro read-only (BCB SGS, IBGE SIDRA, BLS v1) |
| rss_connector.py | engine/data/rss_connector.py | Generic RSS Engine (feeds públicos, sem API key) |
| news.py | engine/data/news.py | Calendário econômico e notícias RSS para contexto dos agentes |
| economic_calendar.py | engine/data/economic_calendar.py | Calendário econômico (via API) |
| forex_sentiment.py | engine/data/forex_sentiment.py | Sentimento do mercado forex |
| myfxbook_sentiment.py | engine/data/myfxbook_sentiment.py | Sentimento MyFXBook (se disponível) |
| gdelt_events.py | engine/data/gdelt_events.py | Eventos GDELT (global events database) |
| stooq_fng.py | engine/data/stooq_fng.py | Fear & Greed Index da Stooq |
| **COLETORES DE OPERAÇÃO** | | |
| coletor_fontes.py | engine/ops/coletor_fontes.py | Coletor agendado das fontes APROVADAS (offline/demo, fila local) |
| coleta_publica_deriv.py | engine/ops/coleta_publica_deriv.py | Coleta pública de dados Deriv |
| coleta_publica_escada.py | engine/ops/coleta_publica_escada.py | Coleta pública em escada (estratégia de polling) |
| coleta_universo.py | engine/ops/coleta_universo.py | Coleta do universo de pares forex |
| **COLETORES DE BACKTEST** | | |
| collector_sqlite_harness.py | engine/backtest/collector_sqlite_harness.py | Colete para backtest com SQLite |
| **COLETORES DE DEMO** | | |
| forex_demo_monitor_collectors.py | engine/application/forex_demo_monitor_collectors.py | Monitor de coletores para demo forex |

## Observações

1. **Coletor Principal**: O sistema tem um coletor contínuo principal que coleta ticks públicos da Deriv
2. **Coletores de Dados**: Vários coletores especializados em diferentes tipos de dados (macro, RSS, sentimento, etc.)
3. **Coletores de Operação**: Coletores para operações específicas e agendadas
4. **Coletores de Backtest**: Coletores específicos para ambiente de backtest
5. **Coletores de Demo**: Coletores específicos para ambiente de demonstração

## Próximos Passos

1. Criar schemas JSON versionados para cada coletor
2. Implementar teste de validação dos schemas
3. Documentar as versões dos schemas
