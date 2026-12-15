# Análise offline dos itens 1, 11 e 12 (journal SQLite)

Scripts prontos para rodar no export real do journal SQLite do
PC de teste assim que ele chegar (só DEMO, somente leitura, sem mudar
nada lá). Enquanto o export não chega, tudo foi testado com uma
fixture SINTÉTICA (nunca dado real).

## Plano (o que cada script mede)

| Item | Script | O que mede |
| --- | --- | --- |
| 1 | `analysis/entradas_forcadas.py` | Entradas forçadas: decisões com reasons `"quorum=nao"` + `"desempate="` (a mesma marca do motor), aprovadas. Conta n, proporção sobre aprovadas, stake (esperado US$1; qualquer outro é listado), intervalo entre forçadas (minutos; cadência esperada 15 min), por par, por hora (BRT) e por direção, e o resultado liquidado das forçadas que liquidaram. Forçada não aprovada não conta como entrada. |
| 11 | `analysis/payout_sinal.py` | Payout cotado vs usado: registros `payout_sinal` do payload JSON da tabela journal (disponível vs usado, convenção TOTAL; divergente quando \|disponível − usado\| > 0,05, a mesma tolerância do motor). Conta n, divergentes, taxa, divergência média/máxima, por par; e a distribuição do payout usado (`decisions.payout`) como contexto. Sem medição no journal, n=0 e motivo `sem_medicao_payout_sinal` (nunca inventa). |
| 12 | `analysis/calibracao_confianca.py` | Confiança prevista vs acerto real, por faixa e por agente, com n e IC de Wilson 95%. Reusa as funções puras do motor (nunca duplica): `confidence_calibration.mapa_isotonic`, `calibracao_estabilidade.valida_calibracao`, `reporting_desempenho.calibracao` e `medidor_estatistica.wilson`. Confiança da decisão = média dos votos approve=1 do sinal; por agente, cada voto é uma observação. Mapa isotonico e veredito exigem n ≥ 100 (split-half exige 200); abaixo disso saem None e o relatório marca `amostra_insuficiente`. |

Leitura compartilhada: `analysis/journal_leitura.py` (abre o SQLite
em modo read-only + `PRAGMA query_only=ON`, nunca escreve; fail-closed).

## Como rodar no export real

Na raiz do repo, com o arquivo do export (ex.: `journal.db`):

```sh
python3 -m analysis.entradas_forcadas --journal journal.db --saida saida/item01
python3 -m analysis.payout_sinal --journal journal.db --saida saida/item11
python3 -m analysis.calibracao_confianca --journal journal.db --saida saida/item12
```

Cada comando escreve `relatorio.json` + `relatorio.md` no diretório
de saída. Saída 0 = ok, 1 = erro de dados, 2 = argumentos inválidos.
Determinístico: mesma entrada => mesma saída (chaves ordenadas, sem
relógio no relatório). Os scripts só leem; o journal original não é
modificado (abertura `mode=ro` + `query_only`).

## Fixture sintética (para testar, nunca evidência)

`tests/analysis/fixtures/journal_sintetico_1_11_12.py` gera um journal
SQLite fake com o MESMO schema do repo (executa
`engine/storage/schema.sql` e `engine/storage/schema_intents.sql`) e
casos de borda dos 3 itens. Gerar uma cópia para rodar à mão:

```sh
python3 -c "from tests.analysis.fixtures.journal_sintetico_1_11_12 import cria_journal_sintetico; print(cria_journal_sintetico('journal-sintetico.db'))"
```

## Testes

```sh
python3 -m pytest tests/analysis/test_entradas_forcadas.py tests/analysis/test_payout_sinal.py tests/analysis/test_calibracao_confianca.py -q
```

15 testes, incluindo a==b determinístico (cada script roda 2x e o
relatório tem de ser byte a byte idêntico).
