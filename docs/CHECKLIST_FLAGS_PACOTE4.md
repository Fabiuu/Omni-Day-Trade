# Flags novas do pacote 4 e em qual task cada uma entra

Nenhuma flag nova fica esquecida OFF depois da troca: todas tem default OFF no codigo e so a task listada liga.

| Flag | Task | Valor | Efeito | Observavel |
| --- | --- | --- | --- | --- |
| ODT_TRADING_TIMES_CHECK | task de NOTICIAS (news_runtime_service) | 1 | confere a tabela de janela com o trading_times publico da Deriv 1x/h; so le; TT fechado + tabela aberta = painel e mercado_aberto do /saude tratam como fechado; TT aberto + tabela fechada = so alerta; janela do motor nao muda | fonte `trading_times` no /saude (OK/ATENCAO) |
| ODT_ANTI_OVERFIT | task do MOTOR DEMO | 1 | so modula pesos (requer ODT_APRENDIZADO_NUMERICO=1, ja no perfil fixo do launcher) | linha "Anti-overfit" em O QUE APRENDEU |
| ODT_APRENDIZADO_NUMERICO | perfil fixo do launcher (_PERFIL_ENV_FIXA) | 1 | pre-requisito do anterior | idem |

## Boot seco: ODT_* efetivas
O launcher agora imprime no boot uma linha JSON `{"launcher_continuo": "odt_efetivas", "odt": {...}}`: toda ODT_* do ambiente (so o nome, valor "definida") e, para as flags logaveis (FLAGS_ODT_LOGAVEIS em scripts/launcher_demo_continuo.py), o valor. As 3 flags acima aparecem sempre ("ausente" se nao definidas). O news_runtime_service usa o mesmo helper (engine/data/saude_fontes.odt_efetivas): loga as ODT_* efetivas dele no boot e a cada rodada (45 min) e grava o campo `flags` na fonte de saude `news_servico`. Confirmacao em segundos: /saude -> fontes.news_servico.flags.ODT_TRADING_TIMES_CHECK == "1" (task de noticias). A fonte `trading_times` (OK depois de 1 h) e a segunda prova. ODT_ANTI_OVERFIT=1: linha do launcher no boot e linha "Anti-overfit" em O QUE APRENDEU. Valor de caminho ou segredo nunca e logado.
Isto substitui a nota do CHECKLIST_TROCA_PACOTE3 D5 ("o launcher nao loga as ODT_* efetivas").

## Perfil final (assistente 30/11)

| Flag | Onde liga | Efeito | Prova |
|---|---|---|---|
| ODT_MACRO_OFICIAL_FETCH | `scripts/boot/noticias_final.cmd` (task de NOTICIAS; encadeia `noticias_trading_times.cmd`) | coleta BLS + Eurostat 1x/dia, cache com data de acesso, fora da decisao | `macro_bls.json` e `macro_eurostat.json` na pasta do servico; /saude linhas `bls` e `eurostat` OK |
| ODT_SAUDE_LINHAS | `ops/painel/instala_tarefa_painel.ps1` (task do painel) | linhas proprias por fonte em /saude (`linhas_fontes`) | /saude -> `linhas_fontes.rba.texto` = indisponivel 403 + cobertura ff_calendar |

Reinstalar as duas tarefas (news e painel) para valer. So o Driver prova no Windows.
