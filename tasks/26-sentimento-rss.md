# Tarefa 26 — Sentimento determinístico de notícias via RSS

uma pontuação determinística de sentimento por palavras-chave. Não usar LLM,
serviços de IA nem dependências novas. A tarefa 04 já implementou um leitor
RSS; reutilizar seus padrões de parsing quando fizer sentido, sem alterar seu
contrato público. O coletor de calendário econômico da tarefa 17 permanece
independente. O `NewsAnalyst` da tarefa 13 já consome
`context["news_summary"]`; ampliar esse resumo preservando o formato atual de
string e os títulos do calendário.

## Arquivos que você pode criar/alterar

- `engine/data/news_sentiment.py` (criar; feeds, tabela própria, cache,
  parsing, pontuação e loop opcional)
- `engine/orchestrator.py` (alterar somente a composição de
  `context["news_summary"]` em `run_cycle` para acrescentar o sentimento RSS)
- `tests/test_26_sentimento_rss.py` (criar; HTTP falso, sem rede, sem IA e sem
  bind de portas)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py` nem `tests/conftest.py`. Não alterar arquivos de outras
tarefas ou atualizar `PROGRESS.md` nesta tarefa de especificação. Não adicionar
dependências.

## Implementação exata

### `engine/data/news_sentiment.py`

Definir uma lista de feeds configurável em código, por exemplo como tuplas
em uma constante substituível nos testes; não consultar feeds diferentes dos
configurados. Definir `REFRESH_INTERVAL_S` para o TTL do cache (padrão: 900
segundos) e `USER_AGENT = "OmniDayT/1.0 (personal demo project)"`.

Criar a tabela na conexão SQLite recebida pelo coletor, sem tocar no schema
global:

```sql
CREATE TABLE IF NOT EXISTS news_sentiment_items (
    source TEXT NOT NULL,
    link TEXT NOT NULL,
    title TEXT NOT NULL,
    published TEXT NOT NULL,
    sentiment INTEGER NOT NULL,
    fetched_at INTEGER NOT NULL,
    PRIMARY KEY (source, link)
)
```

Implementar as assinaturas:

```python
class NewsSentimentCollector:
    def __init__(self, conn, http_client, feeds=None,
                 ttl_s: float = REFRESH_INTERVAL_S, clock=None) -> None: ...
    async def refresh(self, force: bool = False) -> list[dict[str, str | int]]: ...
    def recent_summary(self, now_epoch: int, window_s: int = 6 * 3600,
                       limit: int = 20) -> str: ...

async def run_news_sentiment_loop(collector: NewsSentimentCollector,
                                  interval_s: float = REFRESH_INTERVAL_S,
                                  stop_event=None) -> None: ...
```

`http_client` é injetado e fornece `async get(url, headers=...)`; a resposta
fornece `raise_for_status()` e `content`. Não construir cliente de rede dentro
do coletor. `clock`, quando fornecido, é um callable que retorna epoch atual;
usar relógio UTC da biblioteca padrão quando ausente. Cachear o resultado
concluído em memória pelo TTL: chamada antes de expirar retorna os itens
cacheados sem HTTP; `force=True` ignora o cache. Uma falha de rede ou parsing
não deve substituir o cache bom nem apagar registros já persistidos. Validar
status HTTP chamando `raise_for_status()`.

Analisar XML RSS com `xml.etree.ElementTree`, aceitando namespaces comuns e
tags `item`/`title`, `link`, `pubDate` (ou `published` quando presente).
Limpar espaços e remover tags/HTML do título de forma tolerante. Ignorar item
sem título ou link. Uma resposta malformada de um feed não deve impedir os
demais feeds de serem lidos; falhas por feed devem ser isoladas, mantendo os
itens válidos coletados e persistidos dos outros feeds. Se todos falharem,
propagar uma exceção ao chamador. Deduplicar por `(source, link)` usando
`INSERT OR IGNORE`, fazer commit e retornar itens normalizados em ordem
cronológica quando as datas forem interpretáveis, preservando itens cuja
data não pôde ser analisada.

Pontuar usando somente dicionários fixos, em inglês, definidos no módulo:

- positivos: `surge`, `rally`, `gain`, `growth`, `bullish`, `adoption`,
  `approval`, `breakout`;
- negativos: `crash`, `drop`, `loss`, `decline`, `bearish`, `hack`,
  `lawsuit`, `ban`, `collapse`, `sell-off`.

Usar palavras inglesas ASCII nos dois dicionários e comparação sem distinção
entre maiúsculas e minúsculas. Contar ocorrências por palavra inteira no título
(hífen e pontuação delimitam palavras; `sell-off` pode corresponder ao termo
exato). O sentimento de cada item é `+1` se contiver mais ocorrências positivas
que negativas, `-1` se contiver mais negativas, e `0` em empate/sem
ocorrências. Persistir apenas esse escore discreto; não usar aleatoriedade,
embeddings, modelos, chamadas LLM ou inferência implícita. O teste deve fixar o
dicionário e exemplos para tornar o resultado reproduzível.

`recent_summary()` consulta itens publicados dentro da janela inclusiva
`now_epoch - window_s <= published_epoch <= now_epoch`, limitados a `limit`,
em ordem cronológica. Itens com data inválida não entram no resumo recente,
mas continuam persistidos. Retornar `""` sem itens. Caso contrário, retornar
uma string curta em português com agregado determinístico: quantidade de itens,
contagens positivos/neutros/negativos e escore médio arredondado a 2 casas,
por exemplo `Sentimento RSS (6h): 4 notícias, 2 positivas, 1 neutra, 1
negativa; escore médio +0,25`. Não incluir texto externo do feed sem limpeza.

`run_news_sentiment_loop()` atualiza ao iniciar e aguarda `interval_s` entre
atualizações; com `stop_event`, aguardar com timeout e sair sem ciclo extra
quando sinalizado. Capturar erros de ciclo para manter o loop vivo e propagar
`asyncio.CancelledError`.

### `engine/orchestrator.py`

Ao montar `context["news_summary"]`, preservar exatamente a informação e
serialização atuais dos títulos do calendário econômico: títulos únicos em
ordem cronológica separados por `"; "`, ou `""` quando não houver eventos.
Acrescentar o resumo agregado RSS recente, quando disponível, separado por
`"; "`. O RSS deve ser carregado sem bloquear o ciclo por falha do feed; uma
falha de atualização deixa disponível a última persistência válida. Manter a
chave como string para compatibilidade com `NewsAnalyst` e não alterar as
demais chaves do contexto nem o formato de outros campos.

### Testes (`tests/test_26_sentimento_rss.py`)

Usar SQLite temporário, feeds XML fixos e HTTP falso injetado. Não usar rede,
LLM real, bind de porta ou serviço externo.

- A tabela própria é criada pelo coletor e não depende de alteração em
  `schema.sql`.
- Requisições usam URLs configuradas, passam `User-Agent` e chamam
  `raise_for_status()`; erros de status são tratados conforme o contrato.
- Parsing de RSS com namespace, espaços, HTML no título e campos ausentes;
  item sem título/link é ignorado, XML ruim de um feed não impede outro válido,
  e falha de todos os feeds propaga erro sem apagar dados anteriores.
- Pontuação reproduzível por ocorrências positivas/negativas, comparação
  case-insensitive, empate e ausência de termos retornam os escores definidos.
- Duplicatas `(source, link)` não criam linhas extras; feeds diferentes com
  mesmo link permanecem distintos.
- Cache evita HTTP durante o TTL, expira conforme relógio injetado e
  `force=True` atualiza; falha não substitui cache válido.
- Resumo recente respeita janela inclusiva, limite, ordem e ignora datas
  inválidas; vazio retorna `""`; agregado segue o formato definido.
- Loop atualiza na entrada, respeita intervalo/`stop_event`, não inicia ciclo
  extra após parada, continua após falha e propaga cancelamento.
- Integração de `run_cycle` mantém títulos de calendário no mesmo formato,
  acrescenta resumo RSS quando disponível e continua com resumo anterior/vazio
  diante de falha do feed. Usar agente espião para inspecionar
  `context["news_summary"]`.

## Critério de pronto

1. `.venv/bin/pytest tests/test_26_sentimento_rss.py -q` passa sem rede ou
   bind de portas.
2. `.venv/bin/pytest -q` sem erros de coleta; erros de bind em
   `127.0.0.1` documentados no projeto são conhecidos e não devem ser
   contornados.
3. `PROGRESS.md` atualizado na implementação da tarefa 26 com estado e nota
   de duas linhas para a próxima sessão.

