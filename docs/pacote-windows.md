# Pacote Windows leve - estado 06/11 16:57

Apenas ponte Deriv/nuvem. Manual por duplo clique, sem auto-start, serviço
Build x64, tamanho do.exe, wheels e consumo real AINDA NÃO validados.
Não existe download de.exe aprovado por este documento.

## Autovigilância implementada como módulo, integração pendente

engine/relay/resource_guard.py: prioridade BelowNormal no Windows,
WorkingSetSize por GetProcessMemoryInfo, CPU process_time normalizada por
os.cpu_count. Corte de500MiB no processo e50%CPU total sustentada10s,
com polling1s a ser chamado pelo entrypoint. Callback uma vez, latch sem
retomada automática. Erro de amostragem/prioridade falha fechado.

Não é hardcap do sistema: pode haver pico entre amostras ou watchdog
atrasado se processo travar. Não cobre processos filhos; a ponte mínima não
deve criar processos pesados filhos. Não é garantia absoluta de metade dos
recursos. Alvo normal<=300MiB eCPU média<5%; teto produto metade permanece.

O entrypoint deve start() ANTES de conexões/ordens, bloquear ordens enquanto
guarda não ativa, chamar check_once a cada1s e encerrar com callback que
primeiro impede novas ordens. Integrar após revisãoT41. Medir memória/CPU
real Windows durante conexão/reconexão e uso prolongado com dono, reconciliar
portfolio/outbox após parada. Não liberar só porque testes fake passaram.

12 testes offline verdes. Backend Windows real não executado aqui.

Fontes API:
https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters
https://learn.microsoft.com/en-us/windows/win32/api/psapi/nf-psapi-getprocessmemoryinfo
https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setpriorityclass

## Runner de vigilância 06/11 17:24
Módulo guarded_runner integra guarda com callback SÍNCRONO de bloqueio antes de aguardar rede. Poll mínimo1s, startfail não inicia trabalho, latch sem retomada, limpeza em sucesso/erro/cancelamento. Cancelamento tem prazo e falha explícita se coroutine não cooperar; Python não promete matar trabalho que ignora cancelamento.24 testes guarda+runner e35 com parada/contexto passaram. Entrada real da ponte T41 ainda não conectada; build e medição Windows pendentes.
