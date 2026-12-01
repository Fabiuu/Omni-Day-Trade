# Tarefa 32 — Teste de fumaça read-only da API sem bind

## Objetivo

Adicionar uma verificação rápida dos contratos dos endpoints de consulta do
painel. Os testes chamam diretamente as funções/handlers Python, sem iniciar
servidor, abrir socket ou acessar rede, para funcionar em ambientes que
bloqueiam bind em `127.0.0.1`.

## Arquivos que você pode criar/alterar

- `tests/test_32_fumaca_api.py` (criar)
- `engine/api/main.py` (somente se um endpoint read-only não puder ser chamado
  diretamente; extrair o helper mínimo necessário, sem mudar comportamento)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py` ou `tests/conftest.py`. Não adicionar dependências.
Nenhum outro arquivo pode ser criado ou alterado nesta tarefa.

## Implementação exata

### Teste de fumaça (`tests/test_32_fumaca_api.py`)

- Usar SQLite temporário com o schema existente. Substituir/injetar a função
  `_db()` da API para abrir esse banco e garantir seu fechamento no teardown.
- Chamar diretamente as funções/handlers dos endpoints, passando os parâmetros
  e fixtures mínimos necessários. Não usar `TestClient`, cliente HTTP,
  servidor, bind, rede, `DerivClient` ou IA.
- Exercitar também os caminhos sem dados quando aplicável, e preparar fixtures
  explícitas para que respostas com coleções possam validar o tipo de seus
  itens. A consulta deve ser de fumaça: validar ausência de exceção, chaves
  esperadas e tipos/formatos básicos do contrato, sem duplicar testes
  detalhados de cálculo das tarefas anteriores.
- Garantir que os endpoints cobertos permaneçam somente leitura: comparar o
  estado persistido relevante antes e depois; nenhuma fixture deve depender de
  escrita feita pelo handler.
- Caso algum endpoint read-only não seja chamável diretamente, extrair em
  `engine/api/main.py` somente o helper mínimo que torne a consulta chamável,
  preservando sua assinatura pública, resposta e comportamento existentes.

### Checklist obrigatório de cobertura

Conferir o código atual e manter este checklist completo no teste/spec. Cobrir
cada handler GET read-only existente; se os nomes ou contratos mudarem em
tarefas futuras, atualizar esta lista para refletir o código:

- [ ] `GET /health` (saúde, criado por `engine.health.build_app`): status como
  texto, `uptime_s` inteiro, `ws_connected` booleano, `mode` texto e
  `last_activity_age_s` numérico. Testar o handler diretamente com
  `HealthReporter` controlado; não precisa bind.
- [ ] `GET /` da aplicação de saúde: texto simples de confirmação.
- [ ] `GET /status`: `running` booleano, `mode` texto, contagens e perda do
  dia numéricas, e `remaining` com `trades` e `daily_loss` numéricos.
- [ ] `GET /live`: chaves `operation`, `for` e `against`; operação nula ou
  objeto com campos do contrato, listas compostas por objetos.
- [ ] `GET /scoreboard`: chave `agents`, lista de objetos com agente,
  cenário, peso, vitórias e derrotas nos tipos esperados.
- [ ] `GET /curve`: chave `points`, lista de objetos com `decision_id` e
  `result` numéricos; cobrir chamada sem filtros e filtros opcionais válidos.
- [ ] `GET /agents/accuracy`: chave `agents`, lista de objetos contendo
  `agent_name`, `regime`, `eligible`, `correct`, `accuracy`, `weight`,
  `acuracia_7d`, `acuracia_30d` e `state`, nos tipos previstos; cobrir
  parâmetros opcionais sem exigir validação detalhada de cálculo.
- [ ] `GET /agents/promotions`: chave `events`, lista de objetos com
  `id`, `kind`, `agent_name`, `regime`, `eligible`, `correct` e
  `accuracy`.
- [ ] `GET /agents/relatorio-diario`: chaves `agents` e `resumo`; cada agente
  contém métricas acumuladas e móveis, `state` e `ultima_transicao`; resumo é
  texto.

As rotas `POST /stop`, `POST /mode` e `POST /limits` não fazem parte desta
fumaça read-only e não devem ser chamadas pelo teste.

## Critério de pronto

1. `.venv/bin/pytest tests/test_32_fumaca_api.py -q` passa.
2. `.venv/bin/pytest -q` não apresenta erros de coleta; falhas de bind dos
   testes antigos em `127.0.0.1` não devem ser contornadas nesta tarefa.
3. Nenhum servidor é iniciado, nenhum bind/socket/rede é usado e nenhuma
   dependência é adicionada.
4. Todos os itens do checklist de endpoints read-only estão cobertos, com
   validação de ausência de exceção, chaves e tipos básicos de resposta.
5. Nenhum arquivo além dos listados nesta especificação é criado ou alterado
   pela implementação.
6. `PROGRESS.md` atualizado com o estado da tarefa e nota de duas linhas para
   a próxima sessão.

