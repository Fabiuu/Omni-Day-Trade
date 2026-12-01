# Telemetria PC->nuvem para o painel (frente F, v1)

Somente leitura, DEMO, lista branca. Validação em
`engine/bridge/telemetry.py::validate_snapshot` (retorna None se válido ou um
motivo curto sem eco do conteúdo). O snapshot vai em `contract.build_batch(
snapshot=...)`, que também rejeita chaves proibidas e `is_virtual != 1`.
Snapshot inteiro é rejeitado se qualquer campo violar a regra. Todos os campos
são opcionais; campo desconhecido rejeita.

| Campo | Regra |
|---|---|
| engine_state | RUNNING, STOPPED, STARTING ou UNKNOWN |
| mode | exatamente "DEMO" |
| stop_all_active | bool |
| uptime_s | inteiro >= 0 |
| last_activity_age_s | número finito >= 0 |
| services | ws_connected (bool); deriv_ticks, deriv_candles, rss_sentiment, economic_calendar, market_context (ok, stale, down, unknown) |
| pc | cpu_pct 0-100, ram_mb int, queue_pending int |
| usage | ai_calls_today, ai_calls_limit (int) |
| demo_entries | até 50: contract_id, symbol (<=16), direction CALL/PUT, stake, opened_at, status (open, won, lost, sold, unknown), profit opcional |
| news | até 20: source (<=40), title (<=140), published_at |
| errors | até 20: ts, code ([a-z0-9_] <=40), message (<=140) |

Texto livre: sem "://", sem sequência de 32+ caracteres de token e sem NUL.
Os nomes dos campos de services vêm dos dicts de engine/health.py e
collector_health.py (lidos em 08/11/2026). Não entram: tokens, chaves, loginid,
caminhos, URLs, raciocínio interno dos agentes, logs completos, arquivos.
A tela deve mostrar idade do snapshot e "indisponível" quando faltar campo,
nunca valor inventado.
