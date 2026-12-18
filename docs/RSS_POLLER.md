# RSS poller (prova de ligacao)

O poller de producao ja existe e nao e o `DEFAULT_FEEDS` generico:

- `scripts/news_runtime_service.py`: servico continuo, cadencia de
  45 min, instancia unica por lock/PID, primeiro fetch no start,
  parada graciosa e guards de checkpoint/RSS/banco/disco.
- `engine/jobs/news_runtime.py`: coleta as fontes aprovadas do
  registro, com pacing, ETag/304, teto de linhas e latch por fonte;
  o parser e `engine/data/rss_connector.py::parse_rss_xml`.
- `scripts/launcher_demo_continuo.py` sobe o servico irmao do commit
  atual; o motor le o SQLite/status somente leitura.
- `engine/jobs/rss_continuous.py` encadeia rodadas limitadas e
  `engine/jobs/rss_recovery.py` faz recuperacao/retencao local.

Os feeds genericos BBC/CNBC de `DEFAULT_FEEDS` seguem **desligados**:
BBC tem risco alto de termos e CNBC esta pendente de confirmacao.
Ligar qualquer um exige decisao de termos, nao so codigo.
