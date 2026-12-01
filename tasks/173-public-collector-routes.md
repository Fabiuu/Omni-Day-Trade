# T173: fontes públicas verificadas e falha fechada real

## Execução dev real 07/11 21:42 BRT

Primeira sessão limitada parou na primeira rodada:10registros aceitos,CMC1chamada/1crédito confirmado, CoinMetrics403 e VIXredirect negado. Processo encerrou e cópia temporária da chave removida. Não ficou coletor ativo nessa tentativa. /v1/key/info consultado antes:15.000créditos/mês,usados1,restantes14.999,reset01/dez00:00UTC,50req/min; consulta credit_count0. Não confundir orçamento local com quota atual do fornecedor.


CBOE retornou307 com destino oficial `https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv`. Destino aberto e CSV verificado; URL fixa atualizada, redirects seguem negados. Mesmo com fetch funcionando, data da sexta às00UTC já expirou sob TTLmacro48h no domingoUTC. VIX fica indisponível/expirado, sem ampliar TTL para aparentar frescor.

Corrigido bug do coletor que só marcava fonte toda expirada quando o contador GLOBAL accepted era0. Agora contagem/expiração é por fonte; sucesso de outra fonte não esconde VIX expirado.


Fontes atuais:
- https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv

DadosCMC/CBOE crus não enviados ao repositório. Os resultados desta tarefa são estado/métricas de execução, não previsão de mercado nem prova de consumo pelo motor. Sessão limitada seguinte tem seu próprio status externo, não inferir ativa por este documento.
