# Como executar as tarefas (leia uma vez)

- Execute as tarefas **na ordem numérica**, **uma por conversa** da IDE.
- Cada tarefa diz: o objetivo, os arquivos que você pode tocar, a implementação exata (assinaturas, payloads, schemas) e o critério de pronto.
- **Não pesquise na internet.** Tudo que você precisa está na tarefa e em `references/`.
- **Não altere** `tests/conftest.py`, `engine/models.py`, `engine/storage/schema.sql` nem `engine/storage/db.py`: eles são o contrato do projeto. Se achar que precisa mudar um contrato, anote em `PROGRESS.md` e pare.
- Ao terminar: testes da tarefa passando, `pytest -q` sem erros de coleta, `PROGRESS.md` atualizado (estado + nota de 2 linhas para a próxima sessão). Pare ali.
- Antes da tarefa 01 funcionar de verdade (contra a Deriv, não contra o servidor falso), o dono precisa preencher o `.env` com o token da conta demo.
