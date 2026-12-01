# Pacote de dados e referências baixados — Omni Day Trade

**Baixado e verificado em 2026-11-05.** Objetivo: a IDE de IA nunca precisa buscar nada na internet; tudo que é pequeno e livre está aqui no repositório. O que é grande fica fora (Google Drive do dono + scripts que baixam de novo em segundos). Nada usa Supabase.

## O que está neste pacote (dentro do repo)

| Item | Onde | Tamanho | Fonte |
| --- | --- | --- | --- |
| Calendário econômico da semana (espelho ForexFactory) | `data/econ-calendar/ff_calendar_thisweek.xml` | 40 KB | nfs.faireconomy.media |
| Amostras RSS de notícias | `data/rss/*.xml` | 13 KB | Investing.com, MarketWatch |
| Código: TradingAgents (arquitetura de agentes) | `vendor/TradingAgents/` | 5,4 MB | github.com/TauricResearch/TradingAgents @ 9fa1196 (Apache-2.0) |
| Código: ai-hedge-fund (papéis de agentes) | `vendor/ai-hedge-fund/` | 1,9 MB | github.com/virattt/ai-hedge-fund @ e8655f1 (MIT) |
| Código: FinRL (RL para treino próprio) | `vendor/FinRL/` | 20 MB | github.com/AI4Finance-Foundation/FinRL @ 7e98df4 (MIT) |
| Código: FinGPT (modelos financeiros) | `vendor/FinGPT/` | 25 MB | github.com/AI4Finance-Foundation/FinGPT @ ac5c544 (MIT) |
| Model cards (documentação dos modelos) | `docs/model-cards/*.md` | 47 KB | Hugging Face (oficial) |

Total adicionado ao repo: ~64 MB. Licenças de cada item em `vendor/README.md`.

## O que ficou FORA do repo (grande demais) e onde está

| Item | Tamanho | Onde |
| --- | --- | --- |

Para baixar tudo de novo do PC: `python scripts/download_binance_klines.py` (já existente no kit). Os parquets prontos no Drive economizam esse passo: basta baixar da pasta e apontar a config.

## O que NÃO foi baixado, de propósito

- **Candles/ticks da Deriv:** a Deriv bloqueia datacenters (Cloudflare HTTP 520, confirmado de novo hoje). Rodar `scripts/download_deriv_candles.py` do PC do dono. O coletor da tarefa 01 grava o histórico próprio desde o dia 1.
- **Esquemas JSON da API da Deriv (deriv-com/deriv-api-docs):** o repositório não declara licença, então não copiamos o conteúdo. `scripts/fetch_deriv_schemas.sh` baixa na hora no PC (só `config/v3`, ~2 MB).
- **Freqtrade:** GPLv3 — proibido copiar código (regra do AGENTS.md). Só referência: https://github.com/freqtrade/freqtrade
- **`ff_calendar_nextweek.xml`:** retornou 404 hoje (só existe em certos dias da semana). O `thisweek` veio OK.

## Uso

- Banco de dados do motor: SQLite local na pasta do programa (Windows), conforme decidido. Supabase só se um dia for realmente necessário.
- Os CSVs de `data/samples/` servem para desenvolver indicadores e as estatísticas da tarefa 05 sem baixar nada.
- `vendor/` é referência de arquitetura: ler, aprender o desenho, não copiar código para o motor sem checar a licença (ver `vendor/README.md`).
