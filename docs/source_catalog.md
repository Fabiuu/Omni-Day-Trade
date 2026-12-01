# Context source catalog - 2026-11-06

Code wiring is not proof of a deployed service. The OBSERVE entrypoint now starts a bounded RSS context runtime for the two selected official sources when an AI model is configured. No new service was deployed during this change. No real orders. Refresh is 15 minutes, not real time. Source, link, publication time and fetched time accompany each headline; only five bounded items go to a prompt.

| Source | Current technical check | Reuse/authority status | Product status |
| --- | --- | --- | --- |
| Federal Reserve Board press RSS | HTTP200/XML20 items, checked18:24BRT; latest05Nov16:00UTC | Board's own information public domain, cite source; exclude marked third parties/logos | Selected by OBSERVE startup |
| ECB press RSS | HTTP200/XML15 items, checked18:24BRT; latest06Nov10:00+01 | Free use with accuracy and attribution, modifications disclosed; authored papers/third parties excluded | Selected by OBSERVE startup |
| BCB SGS (Selic, IPCA, CDI) | Offline tests only; never run live | Terms NOT confirmed (portal FAQ says open license; exact license unverified). Disabled by default, no redistribution |
| IBGE SIDRA (IPCA, PIB) | Offline tests only; never run live | Terms NOT confirmed. Disabled by default, no redistribution |
| BLS API v1 (unemployment, payroll, CPI) | Offline tests only; never run live | Terms read at bls.gov/developers/termsOfService.htm: cite access date and the BLS disclaimer, no logo, do not modify content, respect limits. Rate limits to confirm. Disabled by default |
| BBC business/world | HTTP200/XML checked17:47 | Owner personal risk acceptance06Nov18:21/18:22, NOT provider permission for AI/computer analysis | Not default; provider permission unresolved |
| FRED | Terms/2024 notice read, no account/API key queried | Owner risk acceptance, not provider license; third-party data rights and AI/cache restrictions remain | Audit only; prefer Fed/BLS originals |
| Agência Brasil economy/international | HTTP200/XML10 each checked17:47 | Current reproduction policy details incomplete; old statement alone not current broad AI license | Pending, not default |
| CNBC markets | HTTP200/XML30 checked17:47 | Terms read partly; no permission conclusion | Pending, not default |
| Deriv | Public WebSocket HTTP520 in two routes06Nov18:04 | User said stop cloud attempts, no login/retry loops | Wait for PC install/new connectivity signal; asset not chosen |

## Sources and policy URLs

- Fed data: https://www.federalreserve.gov/feeds/press_all.xml
- Fed policy: https://www.federalreserve.gov/disclaimer.htm
- ECB data: https://www.ecb.europa.eu/rss/press.html
- ECB policy: https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html
- BCB SGS data: https://api.bcb.gov.br/dados/serie/bcdata.sgs.11/dados/ultimos/100?formato=json
- BCB SGS docs: https://dadosabertos.bcb.gov.br/dataset/sgs
- BCB terms: https://dadosabertos.bcb.gov.br/termo-de-uso
- IBGE SIDRA data: https://servicodados.ibge.gov.br/api/v3/agregados/1737/periodos/last%2012/variaveis/63?localidades=N1[all]
- IBGE SIDRA docs: https://servicodados.ibge.gov.br/api/docs/
- IBGE SIDRA terms: https://servicodados.ibge.gov.br/api/docs/versao-3
- BLS API v1 data: https://api.bls.gov/publicAPI/v1/timeseries/data/
- BLS API docs: https://www.bls.gov/developers/api_signature_v1.htm
- BLS terms: https://www.bls.gov/developers/termsOfService.htm
- BLS copyright: https://www.bls.gov/opub/copyright-information.htm
- BBC: https://www.bbc.co.uk/usingthebbc/terms-of-use/
- FRED: https://fred.stlouisfed.org/docs/api/terms_of_use.html
- FRED change notice: https://fred.stlouisfed.org/news/2024/06/weve-updated-our-terms-of-use-action-requested
- Agência Brasil: https://agenciabrasil.ebc.com.br/sobre
- CNBC: https://www.cnbc.com/terms/
- Deriv docs: https://developers.deriv.com/docs/websockets

## Limits and remaining work


Need broader official-source coverage, dataset-specific permissions, durable error/last-success telemetry, retention limits and source health, a BCB/BLS macro collector, and real deployment verification. Rate limiting and stop-on-throttle behavior for the provider must be preserved; a 15-minute cadence alone is not an uptime or feed availability guarantee.

Macro collectors (BCB SGS, IBGE SIDRA, BLS v1) are implemented as read-only, disabled by default, no credentials, no redistribution. Enable via config only after owner reviews terms for each source.
