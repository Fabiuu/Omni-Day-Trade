# Notícias e calendário econômico — fontes verificadas

**Verificado em 2026-11-05** com chamadas reais (curl) a cada fonte. Status pode mudar; revalidar se uma fonte falhar.

## Decisão

- **Calendário (bloqueio de notícia forte): PRIMÁRIO = `economic_calendar` da própria API da Deriv.** Sem chave, sem conta extra, mesma conexão do motor, formato conhecido. Fallback = XML semanal do espelho ForexFactory.
- **Notícias (contexto para os agentes de IA): RSS do Investing.com (primário) e MarketWatch (secundário).** Só contexto; nunca para timing nem para o bloqueio.

## 1. PRIMÁRIO — Calendário econômico da Deriv (oficial)

- Chamada `economic_calendar` na mesma conexão WebSocket do motor. **Sem autenticação.** Campos e exemplo completos em `references/deriv-api.md` (seção 4).
- Eventos: `release_date` (epoch UTC), `currency`, `event_name`, `impact` (1–5), `forecast`/`previous`/`actual`.
- Uso no projeto: poll a cada 15–30 min; gravar em `econ_events`; bloquear entradas 15 min antes e depois de eventos com `impact >= 4`.
- Por que é o primário: zero contas novas, zero parsing frágil, mesma fonte de tempo do mercado que operamos.

## 2. FALLBACK — Espelho do calendário ForexFactory (faireconomy)

- URL: `https://nfs.faireconomy.media/ff_calendar_thisweek.xml` (também existe `ff_calendar_nextweek.xml`).
- Verificação 2026-11-05: **HTTP 200**, XML válido.
- Formato: `<weeklyevents><event><title>, <country>, <date>MM-DD-YYYY</date>, <time>ex.: 8:30am</time>, <impact>Low|Medium|High|Holiday</impact>, <forecast>, <previous>, <url>`. Encoding declarado: `windows-1252`.
- **Atenção ao fuso:** os horários seguem o fuso configurado no Forex Factory (por padrão Nova York/ET). Antes de usar para bloqueio, confirmar o fuso comparando um evento conhecido com o calendário da Deriv; converter para UTC.
- Poll: no máximo 1×/hora (arquivo semanal; cachear em disco).
- Aviso: é um espelho não oficial dos dados do Forex Factory. Uso pessoal e interno; se sair do ar ou mudar, cair para o primário (Deriv). Não redistribuir.

## 3. Notícias por RSS (contexto dos agentes de IA)

| Fonte | URL | Verificação 2026-11-05 | Uso |
| --- | --- | --- | --- |
| Investing.com | `https://www.investing.com/rss/news.rss` | **200**, RSS 2.0 válido | Primário de notícias |
| MarketWatch | `https://feeds.content.dowjones.io/public/rss/mw_topstories` | **200**, RSS válido | Secundário |
| FXStreet | `https://www.fxstreet.com/rss/news` | Bloqueado por Cloudflare | Não usar |
| DailyFX | `https://www.dailyfx.com/feeds/market-news` | 403 | Não usar |
| Forexlive | `https://www.forexlive.com/feed/` | 403 | Não usar |
| Trading Economics API | `https://api.tradingeconomics.com/` | Conta guest **descontinuada** | Só com plano pago — fora do projeto (grátis) |

- Parse: RSS 2.0 padrão (`<item><title>, <link>, <pubDate>`), `xml.etree.ElementTree`, resposta grande → limitar aos 20 itens mais recentes.
- Poll: no máximo 1× a cada 5 min por feed; cachear; a IA só lê os itens filtrados (nunca o feed inteiro).
- Termos: RSS públicos para uso pessoal; o motor lê e resume para uso interno, sem republicar conteúdo.

## 4. Opção futura com chave gratuita (não verificada)

- **Finnhub** (`https://finnhub.io`): tem endpoint de calendário econômico no plano gratuito, mas exige cadastro para gerar a chave. Sem chave não dá para verificar; fica como opção se o primário da Deriv faltar.

## Regras do projeto

1. Calendário: Deriv primeiro; faireconomy só se a Deriv falhar.
2. Notícia nunca decide timing nem bloqueio — só o calendário bloqueia.
3. Polls espaçados (15–30 min calendário; 5 min RSS) com cache; nada de martelar fonte alheia.
4. Todo parse é tolerante: campo faltando vira vazio, nunca quebra o ciclo.
