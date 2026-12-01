# Tarefa 04 — Filtros, portões e calendário econômico

## Objetivo

Os portões de "não operar": payout mínimo, janela de notícia forte, mercado lateral. E a fonte de calendário/notícias funcionando.

## Arquivos que você pode criar/alterar

- `engine/signals/filters.py` (implementar)
- `engine/data/news.py` (implementar)
- `tests/test_04_filtros.py` (criar)

## Implementação exata

Fontes e formatos em `references/noticias-e-calendario.md` e `references/deriv-api.md` (chamada `economic_calendar`).

- `min_acceptable_payout(margin=0.02, max_win_rate=0.60)`: o payout mínimo é o que torna o empate atingível: resolva `break_even_win_rate(p) + margin <= max_win_rate`, ou seja `p >= 1/(max_win_rate - margin) - 1`. Devolva esse valor.
- `passes_gates(signal, payout, in_news_blackout)`: reprova (com motivo em português na lista) se: `in_news_blackout`; `signal.regime == Regime.SIDEWAYS`; `payout < min_acceptable_payout()`; algum indicador NaN. Aprovou → `(True, ["ok"])`.
- `EconomicCalendar.refresh(days_ahead=2)`: `await self.client.call({"economic_calendar": 1})` (sem auth; filtro por moeda opcional), converta para `EconEvent` (ver envelope em references), grave com `db.insert_econ_events`, devolva a lista. (O cliente precisa de um `db_path`: passe no `__init__` — ajuste a assinatura do construtor para `__init__(self, client, db_path)`.)
- `EconomicCalendar.is_blackout(epoch_now, events)`: `True` se existe evento com `impact >= HIGH_IMPACT` e `|release_date - epoch_now| <= BLACKOUT_WINDOW_MIN * 60`.
- `NewsFeed.fetch(url)`: GET com `httpx.AsyncClient` (timeout 15s, header User-Agent), parse do RSS com `xml.etree.ElementTree`, devolva `[{"title", "link", "published"}]` dos itens.
- Testes: evento de impacto 5 a 10 minutos no futuro → blackout; impacto 2 → sem blackout; payout 0.80 passa e payout 0.50 falha; `min_acceptable_payout()` coerente com `break_even_win_rate`.

## Critério de pronto

1. `.venv/bin/pytest tests/test_04_filtros.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta. 3. `PROGRESS.md` atualizado.
