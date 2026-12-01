# Verificação ao vivo das fontes Fed e ECB (2026-11-06)

Executada uma vez, manualmente, no Codespace (fora do sandbox do Codex, que não resolve DNS externo).

## Saída real

```
================================================================================
Omni Day Trade - News Source Live Check
UTC Timestamp: 2026-11-06T23:33:42.967336+00:00
================================================================================

[federal_reserve] https://www.federalreserve.gov/feeds/press_all.xml
  HTTP Status: 200
  Items found: 20
  Most recent: Federal Reserve Board announces termination of enforcement action with Allegiant United Holdings, LLC, Nano Financial Holdings, Inc., and Nano Banc
  Published:   Thu, 5 Nov 2026 16:00:00 GMT
  BINARY filter: 20/20 passed

[ecb] https://www.ecb.europa.eu/rss/press.html
  HTTP Status: 200
  Items found: 15
  Most recent: ECB publishes consolidated banking data for end-June 2026
  Published:   Fri, 06 Nov 2026 10:00:00 +0100
  BINARY filter: 15/15 passed

================================================================================
All approved sources (Fed, ECB) reachable and parseable.
================================================================================
```

## O que isto prova
- Os dois feeds respondem HTTP 200 e são lidos pelo parser do projeto.

## O que NÃO prova
- Uptime contínuo: foi uma coleta única.
- O filtro BINARY aqui é por domínio/categoria (macro compartilhado), não mede relevância de cada notícia; 100% de passagem não significa 100% úteis.
- BCB, BLS, IBGE ainda não verificados.
- Dentro do sandbox do Codex a coleta falha por falta de DNS: coleta real só roda fora dele.
