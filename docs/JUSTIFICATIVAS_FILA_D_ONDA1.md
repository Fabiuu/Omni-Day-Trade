# Fila D, onda 1: itens sem LLM que NAO foram ligados (justificativa por escrito)

Base: e2843b59 + branch pacote6-onda1-20261129. Leitura de codigo; PROVADO = grep/AST, HIPOTESE = marcada. Regra do dono: nenhum modulo ligado abre caminho de ordem REAL, tudo atras de flag ODT_* desligada por padrao.

## engine/jobs/backup.py (D, v4)
- PROVADO (docstring): gzip em TEXTO CLARO, "NAO e o backup criptografado do diario (engine/ops/backup.py)"; a retencao dele APAGA backups antigos.
- Consumidor atual: so engine/jobs/forex_demo_host.py (trilha LEGADO parada). O backup diario do runner e scripts/run_backup_daily.py + engine/ops/backup*.py (criptografado, com retencao propria).
- Decisao proposta: NAO ligar. Ligar um backup em texto claro com poda ao lado do criptografado seria regressao de seguranca e segunda fonte de apagamento. HIPOTESE: o que ele tem de util (manifesto estrito + verificacao integrity_check) ja esta em ops/backup_durable/backup_retention; comparar funcao por funcao antes de reclassificar C. Fica para a fase de migrar/apagar (pos soak A, com tag).

## engine/application/composer.py (D, MAPA)
- PROVADO: importa engine.execution.executor (esquema order_intents) e engine.ops.demo_guard. O guard REAL-off da onda 1 nao o inclui de proposito: o fecho de imports alcanca o executor.
- purchase_gate() devolve BLOQUEADO por padrao; liberar compra e fora do modulo.
- Decisao proposta: NAO ligar na onda 1. E preparatorio de partida/reconciliacao de ordens (onda 2, junto de order_reconcile, provado no Driver).

## engine/application/session_binding.py (D, MAPA)
- PROVADO: unico consumidor de producao e engine/execution/buy_port.py (caminho de compra). Valida consistencia de binding, autoridade "none".
- Decisao proposta: NAO ligar na onda 1: so faz sentido no caminho de compra/sessao, que e onda 2. HIPOTESE: um check informativo no startup DEMO seria possivel, mas exige o binding real do broker (dados de sessao), que so o Driver prova.

## engine/relay/browser_fallback_guard.py (D, MAPA)
- PROVADO (docstring): "fronteira offline para um browser embutido FUTURO; nao e driver de browser". Nao ha navegador embutido no runner.
- Decisao proposta: NAO ligar. Sem consumidor possivel hoje; fica como D (depende de decidir se havera browser embutido) ou C-candidato se o dono desistir da ideia.

## Proximo
Seletor sombra (ODT_SELETOR_SOMBRA) por ultimo, como decidido.
