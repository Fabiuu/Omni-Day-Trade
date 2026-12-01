# Wave3: fontes e verificacao

Escopo validado: testes tecnicos offline, somente DEMO. Sem ligacao do seletor ao executor e sem formula de score definida.

## Fontes no codigo atual
- `engine/data/economic_calendar.py`: espelho ForexFactory legado, XML em `nfs.faireconomy.media/ff_calendar_thisweek.xml`. O calendario oficial do commit `1ca8ed7` nao foi integrado; depende de decisao do DONO.
- `engine/data/myfxbook_sentiment.py`: Myfxbook, desabilitado por padrao.
- `engine/data/deriv_client.py`: cliente Deriv; uso restrito a DEMO neste trabalho.
- `engine/data/rss_connector.py`: RSS/Atom; feeds desabilitados por padrao.
- `engine/data/gdelt_events.py`: GDELT Events/GKG.
- `engine/data/gdelt_doc.py`: GDELT DOC.
- `engine/data/w3_selector.py`: scores opcionais do chamador; maior entre aprovados, empate pela ordem dos candidatos; sem scores preserva primeiro aprovado.
- `engine/data/w3_selection_audit.py`: funcao pura, registro symbol/selected_score/reason/selection_digest, sem I/O.

## Testes e gates
`tests/test_w3_integration_collector.py` verifica coexistencia e persistencia no mesmo SQLite com mocks. Os ciclos HTTP sao executados separadamente no teste. Isso nao prova agendamento automatico em producao.

```bash
.venv/bin/python -m pytest tests/test_w3*.py tests/test_gdelt_events.py tests/test_gdelt_doc.py tests/test_odt_logger.py -p no:randomly -x -q
```

Resultado observado em 18/11/2026: 228 passed. Nao equivale a suite completa verde.

Antes de publicar: verificar commit existente, ler pytest executado independentemente e scan gitleaks incremental; publicar somente branch task/* e confirmar hash remoto. Nunca push na main, force push ou reescrita de historia publicada. Nao abrir ou mergear PR sem decisao.

## Decisoes pendentes
- FILE_TYPES: mentions sem parser de registros; geo permanece pendente. Politica final depende de decisao.
- 32 achados historicos gitleaks ainda nao revisados: nao sao segredos nem falsos positivos confirmados.
- Agendamento automatico GDELT/RSS: nao verificado.
- `.omnidayt-fcc`: intocado, aguardando DONO.
- Formula/produtor de scores: nao definido neste escopo.
