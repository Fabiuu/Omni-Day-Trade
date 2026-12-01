# Macro (BLS, BCB, IBGE): fora da decisao

Estado verificado no codigo (commit 1cf8c26a):

- `engine/data/macro_collector.py` (coletores BCB SGS, IBGE SIDRA, BLS v1) esta
  marcado `[sem-import]` em `docs/MAPA_MODULOS.md`. Nenhum modulo de `engine/`
  nem de `scripts/` o importa; so `tests/test_71_macro_collector.py`.
- `engine/data/source_registry.py`: a fonte `bls_v1` tem `enabled_default=False`
  e `terms_status="candidate"`. Termos BLS: citar data de acesso e aviso, sem
  logo, nao modificar, respeitar limites. Nao ha cache nem consumidor.
- Eurostat: nao existe no repo proprio (so comentario em `vendor/`). Nao
  implementado, por decisão registrada.
- Consequencia: nenhum dado macro entra no voto, no seletor, no gate ou no
  prompt dos agentes. Ligar qualquer coletor exige commit novo, termos de uso
  verificados na fonte e dry proprio.

Guarda: `tests/test_macro_fora_da_decisao.py` falha se algum modulo de
`engine/` ou `scripts/` passar a importar `macro_collector` ou se `bls_v1`
virar habilitada por padrao.

## Atualizacao 30/11 (registro)

- BLS e Eurostat agora tem coleta leve propria: `engine/data/macro_oficial_fetch.py`
  (nao importa `macro_collector`), 1 busca por dia e fonte, cache em
  `macro_bls.json` / `macro_eurostat.json` com data de acesso, aviso do BLS e
  atribuicao do Eurostat, parada em 403/429 e retry so apos 6 h.
- Flag `ODT_MACRO_OFICIAL_FETCH=1` no servico de noticias; OFF = legado.
- Fora da decisao: nenhum voto, gate ou prompt le esses arquivos. O voto so
  entra depois de provar dado bom ao vivo (decisão registrada).
- Saude: fontes `bls` e `eurostat` (linhas de `ODT_SAUDE_LINHAS`).
- Prova ao vivo (workspace Linux, registro): 4 GET reais, BLS e Eurostat
  `ok`. O BLS devolve '-' em meses sem dado; o parser pula so esses.
