# Roteiro curto: gate manual de nova tentativa (Driver, DEMO, PC)

Objetivo: provar que, com `-ExigirGateNovaTentativa`, o supervisor nao relanca
sozinho apos MaxMinutes e so relanca com gate valido (uso unico).
Arquivo alvo: `ops/host/supervisor_producao.ps1` (confirmar que e o usado
pela task). Sem tocar STOP, STOP_dono nem HALT_SISTEMA. Nada em REAL.

Gate: `<WorkRoot>\GATE_NOVA_TENTATIVA.json` com
`{"liberado_por":"<nome>","motivo":"<texto curto>","ts_epoch":<epoch UTC agora>}`.
Valido por 15 min (900 s) a partir de ts_epoch; mais velho, futuro ou campo
invalido = nao libera. Uso unico: apos liberar, vira
`GATE_NOVA_TENTATIVA.usado-<epoch>.json`.

Teste A (sem gate): subir o supervisor com `-MaxMinutes 2 -ExigirGateNovaTentativa`
(demais parametros do ensaio DEMO). Esperado: ao fim dos 2 min o runner sai
(rc 0 ou 8), o log do supervisor mostra SUPERVISOR_ALERTA "nova tentativa exige
gate manual ... SEM retentar", o supervisor termina com codigo 0 e NAO ha nova
tentativa (nenhum runner novo).
Teste B (com gate valido): repetir; antes dos 2 min gravar o gate com ts_epoch
atual. Esperado: log "gate nova tentativa liberado por <nome> motivo=... ts_epoch=...",
arquivo renomeado para `.usado-<epoch>.json`, UMA nova tentativa; no fim dos
proximos 2 min, sem novo gate, o supervisor para (como no teste A).
Teste C (gate velho): ts_epoch de 20 min atras. Esperado: igual ao teste A.
Sem a flag o comportamento e o legado (relanca sozinho apos 60 s).
Ligar o gate: o controlador do host (controlador-ensaio1-live-demo.ps1) monta o proprio $cfg e faz dot-source do supervisor; por isso o gate liga por ENV `ODT_EXIGIR_GATE_NOVA_TENTATIVA=1` no processo do controlador (sem editar o controlador). O switch `-ExigirGateNovaTentativa` vale quando o supervisor e chamado direto.
