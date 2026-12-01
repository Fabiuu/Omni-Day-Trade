# Testes antigos deselecionados (nao editados), com causa

Referencia: todos falham igual em 1cf8c26a (conferido em worktree limpo, 28/11 21:36 EST). Os arquivos antigos seguem byte-identicos; so se pula o teste no gate completo.

| Node id | Causa (PROVADA por execucao) | Equivalente novo |
|---|---|---|
| tests/test_gdelt_events.py::test_get_recent_events | fixture day=20261117; janela de 7 dias usa a data real (datetime.now), hoje fora da janela: 0 em vez de 3; com now_day=20261120 devolve 3 | tests/test_gdelt_events_janela_fixa.py::test_get_recent_events_janela_fixa |
| tests/test_gdelt_events.py::test_get_recent_gkg | idem, 0 em vez de 2 | tests/test_gdelt_events_janela_fixa.py::test_get_recent_gkg_janela_fixa |
| tests/test_saude_acesso_host.py::test_ausente_invalido_e_grande_sao_falha_sem_levantar | espera schema=2 do watchdog como FALHA; o commit c4f9f7bd (28/11) aceita schema 1, 2 e 3 de proposito; dos 8 casos ruins so o schema 2 vira OK | tests/test_saude_acesso_host_schemas.py |
| tests/test_saude_backup.py::test_run_backup_daily_registra_saude_e_status_sem_segredo | sem credencial OAuth do Drive o upload registra upload_drive:oauth_pendente e o backup vira ATENCAO por desenho | tests/test_saude_backup_sem_credencial_drive.py |

Uso: acrescentar `--deselect <node id>` ao gate completo.
