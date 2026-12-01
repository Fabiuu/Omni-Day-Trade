# Omni Day Trade — kit de construção para IDE de IA

Este repositório é um **kit de construção**: tudo que uma IDE de IA (Claude Code, Codex, OpenCode, KiloCode, Antigravity etc.) precisa para construir o robô sem pesquisar nada na internet e sem tomar decisões de arquitetura. A pesquisa e as decisões já foram feitas; a IDE só conecta as peças e executa as tarefas.

**O que o robô é:** um motor em Python que analisa opções binárias na Deriv (sempre em conta demo), com agentes de IA que debatem cada candidato, um gerente de risco com regras duras e registro completo de tudo. A documentação completa do produto (PRD, TRD, fluxo, design, plano) foi aprovada pelo dono e não precisa ser lida pela IDE.

## Como usar com uma IDE de IA

1. Abra esta pasta na IDE.
2. Diga apenas: **"Leia AGENTS.md e depois execute a tarefa tasks/01-coletor-de-ticks.md"**.
3. Quando a tarefa terminar com os testes passando, abra uma **conversa nova** e peça a próxima tarefa numerada.
4. Uma tarefa por conversa. Isso mantém o contexto pequeno e barato.

## O que tem aqui

| Pasta/arquivo | Para que serve |
| --- | --- |
| `AGENTS.md` | As regras do projeto (a IDE lê primeiro). |
| `tasks/` | Fila numerada de tarefas, cada uma com implementação exata e critério de pronto. |
| `engine/` | Esqueleto do motor: interfaces, modelos e esquema de banco já prontos; a lógica é preenchida pelas tarefas. |
| `tests/` | Testes que definem "pronto". Falham até a tarefa correspondente ser implementada. |
| `references/` | Tudo que seria pesquisado na internet: API da Deriv, fontes de notícias e calendário, bibliotecas, repositórios e licenças. Verificado em 2026-11-05. |
| `vendored/` | Espaço para código de terceiros com licença permissiva (hoje vazio, ver references/repositorios.md). |
| `PROGRESS.md` | Arquivo de continuidade entre sessões: a IA atualiza ao fim de cada tarefa. |
| `scripts/setup.sh` | Cria o ambiente Python e instala as dependências fixadas. |

## Requisitos

- Python 3.12 ou superior (indicadores usam pandas-ta, que exige 3.12+).
- Node.js 20+ apenas quando chegar a tarefa do painel (11).
- Conta **demo** da Deriv com token de API (escopos Read e Trade) — o dono cria; instruções em `references/deriv-api.md`.

## Regras que não se quebram

- **Sem dinheiro real em nenhum caminho de código. Só conta demo.**
- **Sem segredos no repositório:** tokens e chaves só em `.env` (nunca commitado).
- **Sem martingale.**
- **Sem copiar código de licença GPL/AGPL ou incerta.** Referência com link apenas.
