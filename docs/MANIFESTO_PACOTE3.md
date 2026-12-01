# MANIFESTO pacote 3 (ponta wip22 c79d461291095274b8a6ab563ea63c6a9c967b14) vs controlador af949326

Base do pacote: 62233300 (fechado, nao tocar). Pacote 3 = 72 commits sobre af949326, 115 arquivos.
Domingo roda SO o af949326 (DRY). Nada deste manifesto entra antes de segunda a noite ou depois do soak do af949326.
Gate: Linux feito na wip17 (5332 + 5646 passed, 0 falhas) e gate final unico na wip22 (resultado no relatorio do Dev).
Windows: gate do Driver so apos o DRY. Flag nova nasce DESLIGADA no codigo; ODT_ANTI_OVERFIT e ligada no ambiente do pacote 3 por decisão registrada.

## 1. Flags (ambiente). OFF por padrao no codigo
| Flag | Efeito | Estado na troca |
|---|---|---|
| ODT_ANTI_OVERFIT | encolhe pesos do aprendizado numerico quando o recente diverge do historico (fase 1, so peso, sem fase 2). OFF por padrao NO CODIGO; o perfil/ambiente do pacote 3 a LIGA (=1). O DRY de domingo (af949326) NAO a tem | ON no pacote 3 (decisão registrada). Exige ODT_APRENDIZADO_NUMERICO=1 junto |
| ODT_APRENDIZADO_NUMERICO | liga o wrapper de aprendizado numerico (pre-requisito do anti_overfit). Ja esta em _PERFIL_ENV_FIXA de scripts/launcher_demo_continuo.py | ON (ja no perfil) |
| ODT_BACKUP_LOGS | inclui logs do dia no backup (opt-in) | OFF |
| ODT_HEALTH_HOST | host do endpoint de saude legado (python -m engine.orchestrator). Padrao 127.0.0.1 (antes 0.0.0.0) | NAO definir |
| ODT_COLETA_ROOT | raiz do coletor publico (alternativa a --root; nao ha default) | so se o coletor for usado |
| ODT_WORK_ROOT | raiz do painel de saude; o coletor grava a fonte 'coletor' ai | DEFINIR na tarefa do coletor, igual ao work_root real do motor |
| OMNI_BACKUP_PASS | senha do backup, SO por ambiente do processo (nunca em arquivo/log/chat) | ja usada |
Atencao: o launcher herda os.environ inteiro; ODT_* esquecida na maquina vaza para o motor. O boot seco confere as ODT_* efetivas contra esta tabela (checklist C5).
Observacao: a lista completa de ODT_* do codigo esta em `grep -rhoE "ODT_[A-Z_0-9]+" engine scripts`.

## 2. Fontes de saude novas (/saude, painel 24/7)
- ack_espelho: ATENCAO se pendencia >5 min, FALHA >30 min (ACK duravel do espelho).
- coletor: usa a janela de mercado. Estados COLETANDO, CALENDAR_WAIT, PARADO. CALENDAR_WAIT vivo = "mercado fechado" (OK). FALHA so com mercado aberto sem tick, ou processo morto. LIMIAR 900 s.
- /saude passa a usar a janela de mercado do motor para as demais fontes (ao vivo fechado = OK); as outras seguem alertando.
- health_alert ligado ao /saude do painel 24x7 (alertas novos com cooldown; so prepara, nada e enviado).
- Fica na fila do Quadro (NAO neste pacote): fonte mercado_aberto via trading_times (tarefa de 1/h no servico news/painel), lint do web.

## 3. Tarefas novas / alteradas
- news e painel 24/7 como tarefas proprias; o launcher nao sobe irmao se o servico proprio esta vivo (scripts/news_runtime_service.py, scripts/install_news_runtime_task.ps1).
- Coletor publico versionado (engine/ops/coleta_publica_*.py, scripts/coletor_launch.py): ver secao 4.
- Backup diario real: run_backup_daily e o canonico (intencao duravel .attempt com PID + inicio do processo; dono morto vira INTERROMPIDO com evento e segue; dono vivo recusa; checagem de dono vivo no Windows com OpenProcess/GetProcessTimes; nunca bloqueia para sempre em dono morto). Senha so por env. Logs do dia via ODT_BACKUP_LOGS=1.
- caminho_evidencia: funcao unica no launcher; controlador DRY e instalador a usam (work-root explicito, pasta por commit, copia manifesto e zip).
- Rede (Driver, sem mudanca de codigo do Dev): teste de internet 1/min (TCP 443 em ws.derivws.com e DNS) por 24h.

## 4. Coletor publico versionado
- Arquivos: engine/ops/coleta_publica_deriv.py, coleta_publica_escada.py, engine/ops/coleta_publica_schemas/ (11/11 por hash do manifesto, -text no .gitattributes), engine/ops/coleta_publica_pins.json (sha256), scripts/coletor_launch.py.
- --root OBRIGATORIO (ou ODT_COLETA_ROOT); sem default.
- Auto-INTERRUPTED: begin_run sob o lock do kernel marca runs orfaos INTERRUPTED e grava o horario do ultimo tick do orfao. Sem DDL.
- Pin: qualquer mudanca em arquivo coleta_publica* ou schema exige regerar com `scripts/coletor_launch.py --gera-pins` ANTES de empacotar. O launcher recusa arquivo fora do pin.
- Chamada do Driver (so apos o DRY): `<raiz>\.venv\Scripts\python.exe -I -B <pacote>\scripts\coletor_launch.py --root <raiz> --hours 12`.
- docs/DUPLICATAS_JUSTIFICADAS.txt (lista da duplicata pairs/1) lida por scripts/checa_modulos.py.

## 5. ACK duravel do espelho JSON
- Tabela forex_demo_json_ack + 3 triggers; ordem espelho primeiro; valida outbox, ledger e arquivo antes de registrar; ligado ao runner em 3 pontos de settlement + reconcile de startup; reenvio testado.
- Retirados: forex_demo_terminal_json, forex_demo_panel_v7 (com testes mortos; e2e reescritos em tests/test_forex_aceite1_e2e_painel_atual.py e ..._aceite2_tokei_block_painel_atual.py), lifecycle, backup_adapter/runner/supervisor.

## 6. Painel
- Cartoes DESEMPENHO e O QUE APRENDEU em coluna lateral direita com rolagem; BACKTEST na esquerda; placar rola em vez de sobrepor. Conferido no CRD real 1920x993 .
- O QUE APRENDEU mostra encolhimentos do anti_overfit (feature, w antes/depois, z); lista vazia = "nao agiu em nenhum peso".
- /api/recusas (somente leitura) e aviso de recusas no painel.
- Correcao: montar_status aceitava so Path (str vinda do env zerava aprendizado); adaptador web descartava anti_overfit.
- tsconfig exclui _api_node (build_painel_export.sh funciona em copia limpa).

## 7. Guardas e testes novos relevantes
checa_modulos + docs/MAPA_MODULOS.txt, docs/DUPLICATAS_JUSTIFICADAS.txt, docs/LOCKS_JUSTIFICADOS.txt (excecoes "nome | motivo"), test_bind_somente_loopback, test_work_root_str_igual_path, test_painel_layout_cartoes_laterais, test_painel_grid_filhos_com_area, web/scripts/run_web_tests.sh (53 testes Node, entra no gate). Deselects com motivo em tests/gate_deselect_ambos_os.txt e tests/windows_gate_deselect.txt (um novo: guarda de lock antigo, substituido por teste novo que le LOCKS_JUSTIFICADOS).

## 8. Fora do pacote / nao fazer
Script de remocao do Omni antigo; soak; R_100/sintetico (cancelado); credenciais de dados externos de mercado; perfil do launcher sem decisão registrada.
