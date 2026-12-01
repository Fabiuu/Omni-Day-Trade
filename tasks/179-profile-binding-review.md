# T179: binding estrito perfil e correções da cross-review

bind_profile_llm usa os prompt builders/transformação do generator, mas substitui
somente instância do métodoLLM para passarGuardedLLMClientstageprofiles. ClientSDK
direto bloqueado. bio/persona exigidos antescompleted;semretry3x/fixJSON/rulefallback.
run_guarded_stage detecta erroengolido/fallbacksemrequestguarded. Nãoéledgerde
estágios nem orchestration completa; objeto generatorfake nos9testesbinding.

Cross-reviewB:comentárioT176corrigidoparanãoprometerretry apósfailed/uncertain.
Failclosedpermanecedeliberado; não há reset/replay ambiguo. Novo job depende de
reconciliaçãosupervisorexterna. Cap1024éfixoparapequenostestestodosestágios:
4096assinaturaupstreamécompatibilidade,nãoorçamento. Nãoexecutarrelatóriolongo
atéredesenharchunks/supervisãoevalidarFree,semampliarcapsilencioso.
Tokensnãoescritosduasvezes;statusincluiattemptID/stage/reasoncontrolado,
semtextoLLM/provider. Conexãoéthreadowned,erroclaroseoutrathreadusa;cadathread
precisaconexãoprópria.SQLitepersistereservaIMMEDIATEcontraoverlap.

11novos (9binding+2review) /45focadospassaram. Fullsuíte abaixo no checkpoint.
Nenhumprovedor/nuvem/modelo/ordemexecutado. Próximogatebindingperfilrealupstream,
sequenciadorZep/ingestão/memória/report/supervisor/artefato e consumomotor.
