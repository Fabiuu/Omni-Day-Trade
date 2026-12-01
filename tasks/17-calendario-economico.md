# Tarefa 17 — Coletor gratuito de calendário econômico

Adicionar um coletor HTTP do espelho XML semanal ForexFactory (faireconomy),
fonte gratuita documentada em `references/noticias-e-calendario.md`. O coletor
mantém uma tabela própria de eventos para o `NewsAnalyst` ler por meio de
`context["news_summary"]`. Não alterar `engine/storage/schema.sql`: a tabela
é criada pelo módulo do coletor com `CREATE TABLE IF NOT EXISTS`.

O feed semanal é consultado no máximo uma vez por hora. O XML informa horários
no fuso configurado no Forex Factory (por padrão ET); converter esses horários
para epoch UTC usando `zoneinfo.ZoneInfo("America/New_York")`, conforme a
referência, e aplicar as regras DST da biblioteca padrão. Para eventos cujo
horário seja `All Day`, `Tentative`, ausente ou inválido, ignorar o evento,
pois não há horário confiável para o epoch. Impacto `Low`, `Medium`, `High` e
`Holiday` é normalizado para 1, 2, 3 e 0, respectivamente. A fonte é um espelho
não oficial; seu uso permanece interno e pessoal, sem redistribuição.

## Arquivos que você pode criar/alterar

- `engine/data/economic_calendar.py` (criar; tabela, cliente e loop do coletor)
- `engine/orchestrator.py` (alterar somente carga dos eventos e composição de
  `context["news_summary"]` em `run_cycle`)
- `tests/test_17_calendario_economico.py` (criar; HTTP falso, sem rede e sem IA
  real)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py`, `engine/data/news.py` ou `tests/conftest.py`. Não
adicionar dependências.

## Implementação exata

### `engine/data/economic_calendar.py`

Constantes:

```python
FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.xml"
REFRESH_INTERVAL_S = 3600
USER_AGENT = "OmniDayT/1.0 (personal demo project)"
```

Na inicialização do módulo/coletor, criar a tabela na conexão SQLite recebida,
sem modificar o schema global:

```sql
CREATE TABLE IF NOT EXISTS economic_calendar_events (
    epoch INTEGER NOT NULL,
    currency TEXT NOT NULL,
    title TEXT NOT NULL,
    impact INTEGER NOT NULL,
    PRIMARY KEY (epoch, currency, title)
)
```

Implementar as assinaturas:

```python
class EconomicCalendarCollector:
    def __init__(self, conn, http_client, timezone: str = "America/New_York") -> None: ...
    async def refresh(self) -> list[dict[str, int | str]]: ...
    def events_between(self, start_epoch: int, end_epoch: int) -> list[dict[str, int | str]]: ...

async def run_calendar_loop(collector: EconomicCalendarCollector,
                            interval_s: float = REFRESH_INTERVAL_S,
                            stop_event=None) -> None: ...
```

`http_client` é injetado e oferece `async get(url, headers=...)`, cuja resposta
oferece `raise_for_status()` e `content`; não criar cliente de rede dentro de
`refresh`. `refresh()` faz GET somente para `FEED_URL`, com o `User-Agent`
acima, valida o status e analisa o XML com `xml.etree.ElementTree`. Decodificar
`windows-1252` se necessário. Ler cada `<event>` com `title`, `country`,
`date`, `time` e `impact`; aparar espaços, preservar o título, normalizar
`country` em maiúsculas como `currency`, e ignorar item sem título, moeda,
data, hora válida ou impacto conhecido. Aceitar data `MM-DD-YYYY` e horários
12 horas como `8:30am`; converter para epoch inteiro UTC com o timezone
configurado.

Persistir cada evento com `INSERT OR IGNORE` usando a chave primária acima,
fazer commit ao terminar e retornar a lista normalizada. Uma repetição do
mesmo feed não duplica eventos. Falha HTTP/XML deve propagar a exceção para o
chamador sem apagar eventos existentes.

`events_between()` retorna somente eventos com `start_epoch <= epoch <=
end_epoch`, ordenados por `epoch`, como dicts com exatamente as chaves
`title`, `impact`, `epoch`, `currency`.

`run_calendar_loop()` executa uma atualização imediatamente ao iniciar e,
depois, aguarda `interval_s` antes de atualizar novamente. Com `stop_event`,
aguardar `stop_event.wait()` com timeout; se sinalizado, retornar sem nova
atualização. Capturar erros de cada atualização para manter o loop vivo e
continuar no próximo intervalo. Propagar `asyncio.CancelledError`.

### `engine/orchestrator.py`

Em `run_cycle`, carregar da tabela nova os eventos em janela de ±2 horas do
epoch do sinal (usar o método `events_between`, diretamente ou por helper
equivalente). Montar `context["news_summary"]` como os títulos separados por
`; `, em ordem cronológica; usar `""` quando não houver eventos. Remover
duplicatas de título no resumo sem alterar a persistência do feed. O
`NewsAnalyst` já consome essa chave; não alterar agentes nem formato dos
outros campos do contexto.

### Testes (`tests/test_17_calendario_economico.py`)

Usar SQLite temporário e cliente HTTP falso com respostas XML fixas; sem rede,
sem IA e sem serviço externo.

- Criação da tabela pelo módulo, sem alterar/aplicar mudança em `schema.sql`.
- Parser converte data/hora ET para epoch UTC, normaliza título, moeda e
  impactos Low/Medium/High/Holiday.
- Evento com horário `All Day`, campos necessários ausentes, horário/data
  inválidos ou impacto desconhecido é ignorado.
- Resposta HTTP chama `raise_for_status`; falha HTTP ou XML propaga erro e
  mantém eventos previamente persistidos.
- Duas atualizações do mesmo feed deixam uma linha por evento (dedupe pela
  chave); a consulta de janela é inclusiva e ordenada e devolve o payload
  `title`, `impact`, `epoch`, `currency`.
- Loop atualiza na entrada, respeita intervalo/`stop_event`, não inicia ciclo
  extra após parada, continua após uma falha de atualização e propaga
  cancelamento.
- Integração do `run_cycle`: títulos dos eventos dentro de ±2h aparecem em
  `context["news_summary"]` em ordem cronológica, eventos fora da janela não
  aparecem e janela vazia produz string vazia. Usar agente espião para
  inspecionar contexto.

## Critério de pronto

1. `.venv/bin/pytest tests/test_17_calendario_economico.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta (os erros de bind em
   `127.0.0.1` documentados no projeto são conhecidos; não contornar).
3. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.
