# Driver diagnostic proposal. Must be reviewed and run only from commit archive.
# Controlador dedicado do ensaio 1 (t1c): 1 ordem DEMO de US$1 no R_100,
# camada fina sobre o supervisor de PRODUCAO (supervisor_producao.ps1):
# o controlador do ensaio E o supervisor de producao (decisao registrada,
# verificado na fonte: mesmo launcher, mesmas flags de producao - LLM,
# memoria, reconnect, watchdog, code-hash - e so as flags do teste por
# cima via RunnerExtraArgs), nao um script so do ensaio.
#
# DUAS ETAPAS EXPLICITAS (t1d, Driver; decisao registrada verificado na
# fonte: o DRIVER libera o BUY so depois que o checker aceitar o dry
# real - NADA de fluxo automatico dry->buy):
#   -Etapa Dry (alias -Stage): RunnerExtraArgs + '--dry-dispatch' - o
#     fluxo REAL roda ate o dispatch_validated SEM compra
#     (kernel.dispatch_once nao roda; a reserva vira resolved_no_buy).
#     O checker --post --dry valida o log REAL; com dry_ok a etapa PARA
#     com evidencia (zip + manifesto ensaio1-dry-evidence.json com
#     sha256 do zip, code-hash do commit e account_ref derivado do pin).
#   -Etapa Buy -DryEvidence <manifesto>: EXIGE a referencia verificavel
#     ao dry aceito (checker --valida-dry-evidence: dry_ok, MESMO
#     commit/code-hash, MESMA conta via account_ref, sha256 exato do
#     zip; adulteracao/outro commit/outro pin = recusa) e SO ENTAO roda
#     o BUY em trial e relogio NOVOS - ciclo NOVO, nunca reutiliza
#     sinal/reserva do dry. Sem -Etapa = recusa (parametro obrigatorio).
#   Teto de 2h POR ETAPA (decisao registrada, verificado na fonte): o teto
#   e para ACHAR sinal, nao para abandonar liquidacao - vista a linha
#   dispatch_validated no cycle-log do trial, o deadline NUNCA mais
#   escreve STOP e o contrato e acompanhado ate liquidacao/estado
#   explicito (sem segunda ordem, sem relancar).
# GATE DE RELANCAMENTO (Driver na revisao do t1b): so e autorizado
#   repetir janela SEM SINAL. Antes de CADA relancamento: status final
#   da tentativa anterior EXATAMENTE 'no_signal_documented' + checker
#   --audit-empty no run.sqlite do trial (0 ordens, 0 decisoes
#   aprovadas, 0 intents incertos, outbox vazio) + --pre NOVO. Qualquer
#   outra saida (BUY, intent incerto, erro, queda): o hook FALHA, o
#   supervisor PARA (rc 3) e o desfecho e ENSAIO1_REVISAO_MANUAL -
#   nunca novo runner negociador.
# ISSUE #274 (decisao registrada 09/12): EXCECAO do gate acima para
#   manual_review_reconnect_diverged - trial e producao na MESMA conta
#   DEMO: o contrato aberto que a memoria do trial nao conhece pode ser
#   DA PRODUCAO. No fim da tentativa divergente o controlador cruza
#   READ-ONLY o portfolio DEMO com a omni.db da producao
#   (scripts/cruza_divergencia_producao.py; guarda do runner INTOCAVEL):
#   100% casado = 'esperado sem fix', marcador CRUZA_ESPERADO_SEM_FIX.json
#   no work do trial e relancamento NA HORA, mesma janela (o gate exige
#   o marcador DA tentativa que morreu + audit-empty + --pre); perdeu
#   slot = janela estende pra -MaxMinutesEstendido (105). Sem casamento
#   ou cruzamento ilegivel = HALT real. Producao NUNCA e tocada.
#   -ProducaoDbPath vazio desliga o cruzamento (legado byte-identico).
# DECLARACAO ENSAIO vs PRODUCAO (preservada do t1b):
#   PRODUCAO: MaxAttempts=3 consecutivos, escada 5s/15s/60s, limite por
#     JANELA 3/600s, sem limite global, RunnerExtraArgs=@(), sessao ate
#     STOP.
#   ENSAIO 1: RunnerExtraArgs = conjunto validado do f7c MENOS
#     --persist-panel-db (que saltaria a ordem; a ordem e o objeto do
#     ensaio). Janela deslizante DESLIGADA; o runner sai com rc=2
#     (no_signal_documented) quando a janela nao aprova sinal e o
#     ensaio QUER janelas seguidas ate sair 1 sinal aprovado (o dono
#     02:02:01, verificado na fonte). MaxAttempts=24: o GATE de
#     relancamento acima e o controle real; o numero so corta um laco
#     insano (24 falhas fatais consecutivas) e fica muito acima do que
#     o teto de 2h por etapa permite de janelas.
#   Paradas: settled/dry_dispatch_validated -> STOP -> fim limpo;
#     manual_review* -> STOP IMEDIATO + REVISAO (NUNCA repetir apos
#     BUY incerto, regra Driver/o dono); deadline sem dispatch -> STOP
#     gracioso; rc 3 do supervisor (gate/alerta) -> REVISAO MANUAL.
#   Ausencia de processo EXIGIDA no fim (revisao do Driver no t1:
#   ausencia so registrada NAO basta - reprova se sobrar), antes do
#   checker --post, que amarra a conta do despacho ao pin (account_ref).
# Credenciais via env ODT_CFG_* (padrao f7c). PIN nunca em log.
# PS 5.1: ASCII-only. DEMO only; REAL nunca.
param(
 [Parameter(Mandatory=$true)][string]$RepoDir,
 [Parameter(Mandatory=$true)][string]$RuntimeRoot,
 [Parameter(Mandatory=$true)][string]$OutDir,
 # o dono: work-root EXPLICITO (o --work-root da tarefa Logon do launcher).
 # NAO derivar de RuntimeRoot (instalacao Python) nem de OutDir.
 [Parameter(Mandatory=$true)][string]$WorkRoot,
 [Parameter(Mandatory=$true)][string]$CodeHash,
 # t1d : etapa OBRIGATORIA (alias -Stage); sem ela, recusa.
 [Parameter(Mandatory=$true)][Alias('Stage')][ValidateSet('Dry','Buy')][string]$Etapa,
 [string]$DryEvidence='',
 # t2b (decisao registrada): simbolo opcional; R_100 segue default e
 # byte-identico (sintetico). Forex roda o MESMO caminho.
 [ValidateSet('frxEURUSD','frxGBPUSD','frxUSDJPY')][string]$Symbol='frxEURUSD',
 [int]$MaxMinutes=30,
 # Item 267 (ordem do dono): porta do stop-server do painel. -1 (padrao)
 # = nao informada -> o supervisor escolhe uma porta LIVRE em runtime;
 # 0 = sem stop-server; >0 = porta fixa escolhida pelo operador. NUNCA
 # assume 8137 (conflita com a producao instalada).
 [int]$StopServerPorta=-1,
 # Issue #274 (decisao registrada 09/12): banco da PRODUCAO para o
 # cruzamento read-only da divergencia de reconnect (trial e producao
 # na MESMA conta DEMO). Vazio = cruzamento DESLIGADO: divergencia
 # segue HALT real (comportamento legado byte-identico).
 [string]$ProducaoDbPath='',
 # Janela estendida quando o relancamento pos-divergencia casada perde
 # slot (decisao registrada 09/12): 105 min.
 [int]$MaxMinutesEstendido=105,
 [int]$DeadlineSeconds=7200,
 [int]$DryDeadlineSeconds=7200,
 # Bug 37: tentativas do supervisor. Padrao 24 = ensaio manual
 # (janelas seguidas ate sinal). A migracao instalada passa 1:
 # sem sinal com votos gravados ja e evidencia aceita (bug 36),
 # relancar so segura a producao por horas.
 [int]$MaxAttempts=24,
 # Bug 38: teto de janelas limpas (0/8) da etapa; 0 = legado sem
 # teto. Migracao de evidencia passa 1: no_signal e terminal.
 [int]$MaxJanelasLimpas=0,
 # v22w2 (Driver 00:06 item 1): flags NOVAS do runner entram por
 # parametro versionado (ex.: -RunnerExtraFlags
 # '--feed-reconnect-infinito','--feed-fallback-par','frxGBPUSD'),
 # NUNCA por patch no host. Padrao @() = conjunto f7c byte-identico.
 [string[]]$RunnerExtraFlags=@(),
 # v22w2: liga o watchdog versionado (scripts/runner_watchdog.py) como
 # alvo do wrapper - STOP sagrado, allowlist de rc, gate de intents.
 [switch]$UsarWatchdog,
 # v22x (Driver 00:20, commit 6): universo forex COMPLETO - sem
 # --symbols e sem --synthetic-r100, caminho exigido pelo
 # --feed-fallback-par do runner (que e booleano e rejeita universo
 # estreito, scripts/aceite_1_live_demo.py gate feed_fallback_par).
 [switch]$UniversoForexCompleto,
 # Dry 3: pasta com o cache do estudo base M15 (frx*.json do dia) a ser
 # semeada em <trial>\work\base-study ANTES do runner (supervisor ->
 # scripts/seed_base_study.py). Vazio = nada muda.
 [string]$SeedBaseStudyDir='',
 # Bug 7: app instalado nao tem venv, tem Python embeddable proprio.
 # Overrides explicitos do interpretador; vazio = layout venv legado
 # em RuntimeRoot (byte-identico).
 [string]$PythonExe='',
 [string]$Pythonw=''
)
$ErrorActionPreference='Stop'
$identity=[Security.Principal.WindowsIdentity]::GetCurrent()
$principal=[Security.Principal.WindowsPrincipal]::new($identity)
if($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){throw 'NONADMIN_REQUIRED'}
if($CodeHash -notmatch '^[0-9a-f]{40}$'){throw 'CONFIG_INVALID:CodeHash'}
foreach($v in @('ODT_CFG_SERVICE','ODT_CFG_USERNAME','ODT_CFG_PIN','ODT_CFG_LLM_SERVICE','ODT_CFG_LLM_USERNAME')){
 if([string]::IsNullOrEmpty([Environment]::GetEnvironmentVariable($v))){throw ('CONFIG_INVALID:'+$v)}
}
# Captura ANTES do dot-source: os defaults do supervisor sobrescrevem os
# params de mesmo nome (emenda Driver 19:53 no controlador da queda).
$workRootCfg=$WorkRoot
$pythonExeCfg=$PythonExe
$pythonwCfg=$Pythonw
$maxMinCfg=$MaxMinutes
$deadlineCfg=$DeadlineSeconds
$dryDeadlineCfg=$DryDeadlineSeconds
$maxAttemptsCfg=$MaxAttempts
$maxJanelasCfg=$MaxJanelasLimpas
# t1e (Driver 03:15): a variavel de estado da etapa colidia com o
# param $Etapa (mesmo namespace no PS, sem distincao de escopo/caso);
# a inicializacao do estado sobrescrevia a selecao e -Etapa Buy caia
# no ramo Dry. Captura da selecao original ANTES de qualquer estado,
# com nome sem colisao.
$etapaSel=$Etapa
$dummy=ConvertTo-SecureString 'UNUSED-DOT-SOURCE-ONLY' -AsPlainText -Force
. (Join-Path $PSScriptRoot 'supervisor_producao.ps1') -Pin $dummy -Service unused -Username unused -LlmService unused -LlmUsername unused -OutDir $OutDir -RepoDir $RepoDir -CodeHash $CodeHash
# Interpretador: override explicito (embed do instalado) ou venv legado.
if([string]::IsNullOrEmpty($pythonExeCfg)){$pythonExeCfg=($RuntimeRoot+'\venv\Scripts\python.exe')}
if([string]::IsNullOrEmpty($pythonwCfg)){$pythonwCfg=($RuntimeRoot+'\venv\Scripts\pythonw.exe')}
foreach($pyCfg in @($pythonExeCfg,$pythonwCfg)){if(-not (Test-Path $pyCfg)){throw ('PYTHON_AUSENTE:'+$pyCfg)}}
# Marcador do wrapper FORA do RepoDir: no app instalado, arquivo novo
# dentro de app quebra o MANIFEST de conjunto exato do motor.
if([string]::IsNullOrEmpty($env:ODT_RPC_DIR)){$env:ODT_RPC_DIR=(Join-Path $OutDir 'firewall-rpc')}
# Runtime EXCLUSIVO do teste (a verificacao de ausencia nunca mira nada
# fora deste interpretador).
$programs=@($pythonExeCfg,$pythonwCfg,($RuntimeRoot+'\venv\Scripts\python.exe'),($RuntimeRoot+'\venv\Scripts\pythonw.exe'),($RuntimeRoot+'\cpython313\pythonw.exe'))
$script:RunClock=[Diagnostics.Stopwatch]::StartNew()
$script:EtapaAtual=$etapaSel.ToLower()
$script:DispatchVisto=$false
 # v22x3 (decisao registrada): convencao de sentinelas - 'STOP'/'STOP_DONO'
 # sao a sentinela sagrada do PARAR TUDO (so o dono cria/remove);
 # paradas automaticas do sistema escrevem 'HALT_SISTEMA' com motivo
 # (o Driver pode limpar apos diagnosticar).
$script:Diag=@{test='ensaio1_live_demo';started=(Get-Date -Format o);phases=@();failed=$null;resultado=$null;supervisor_rc=$null;trial_dir=$null;trial_dry=$null;trial_buy=$null;settled_log=$null;last_log=$null;manual_review=$false;stop_escrito=$false}
$script:Resultado='ENSAIO1_REPROVADO'
function Save-Diag(){[IO.File]::WriteAllText((Join-Path $OutDir 'controlador-ensaio1-diag.json'),($script:Diag|ConvertTo-Json -Depth 8))}
function Get-RunnerProcs(){
 return @(Get-CimInstance Win32_Process|Where-Object {$_.CommandLine -and $_.CommandLine.Contains('aceite_1_live_demo') -and $programs -contains $_.ExecutablePath})
}
function Assert-NoRunner([string]$Fase){
 # Ausencia EXIGIDA, SEM force kill (ordem 21:31): se sobrar processo do
 # runner, registra alerta no diag e aguarda o HALT natural (janela de
 # graca); persistindo, reprova a fase SEM matar nada.
 $vivos=@(Get-RunnerProcs)
 if($vivos.Count -eq 0){return}
 $script:Diag.phases+=@{fase=$Fase;alerta='runner_sobrevivente_sem_force_kill';pids=@($vivos|ForEach-Object{[int]$_.ProcessId});em=(Get-Date -Format o)}
 Save-Diag
 Start-Sleep -Seconds 15
 if(@(Get-RunnerProcs).Count -gt 0){throw ('AUSENCIA_NAO_CONFIRMADA:'+$Fase+':runner_sobrevivente_sem_force_kill')}
}
function Read-LastStatus([string]$LogPath){
 # Ultimo JSON de status do log da tentativa (leitura compartilhada, a
 # ultima linha vale mesmo sem \n final).
 if(-not (Test-Path $LogPath)){return $null}
 $st=$null
 foreach($line in @(Read-SharedLines $LogPath)){
  try{$j=$line|ConvertFrom-Json}catch{continue}
  if($null -ne $j -and $null -ne $j.status){$st=$j}
 }
 return $st
}
function Running-Hook($Ctx){
 $script:Diag.trial_dir=$Ctx.TrialDir
 # Issue #274: slot (15 min) do inicio da tentativa - o relancamento
 # pos-divergencia casada compara e estende a janela pra 105 min se um
 # slot inteiro foi queimado.
 $script:SlotDaTentativa=[math]::Floor([double](Get-Date -UFormat %s)/900)
 if(-not $script:DispatchVisto){
  # Uma vez visto o dispatch_validated no cycle-log do trial, o teto
  # NUNCA mais escreve STOP: o contrato e acompanhado ate liquidacao/
  # estado explicito FORA do teto (Driver/decisao registrada). Varredura
  # textual do artefato local (a auditoria autoritativa e o checker).
  $clog=Join-Path (Join-Path ([string]$Ctx.TrialDir) 'work') 'cycle-log.jsonl'
  if((Test-Path $clog) -and (Select-String -Path $clog -Pattern 'dispatch_validated' -Quiet)){
   $script:DispatchVisto=$true
   $script:Diag.phases+=@{action='dispatch_visto';etapa=$script:EtapaAtual;attempt=$Ctx.Attempt;at=(Get-Date -Format o)}
   Save-Diag
  }
 }
 $teto=$deadlineCfg
 if($script:EtapaAtual -eq 'dry'){$teto=$dryDeadlineCfg}
 if($script:RunClock.Elapsed.TotalSeconds -gt $teto -and -not $script:Diag.stop_escrito -and -not $script:DispatchVisto){
  # Teto de tempo da ETAPA: STOP gracioso; sem sinal o desfecho vira
  # INCONCLUSIVO no checker (nunca forca sinal).
  # v22x3 (decisao registrada): teto do ensaio = parada automatica ->
  # HALT_SISTEMA com motivo (nunca a sentinela sagrada do dono).
  (@{ts=(Get-Date -Format o);motivo=('teto_'+$teto+'s_etapa_'+$script:EtapaAtual);origem='controlador_ensaio1'} | ConvertTo-Json -Compress) | Set-Content -Encoding UTF8 (Join-Path $Ctx.WorkRoot 'HALT_SISTEMA')
  $script:Diag.stop_escrito=$true
  $script:Diag.phases+=@{action='deadline_stop';etapa=$script:EtapaAtual;attempt=$Ctx.Attempt;at=(Get-Date -Format o)}
  Log ('ensaio1: teto de '+$teto+'s atingido na etapa '+$script:EtapaAtual+'; HALT_SISTEMA gracioso escrito')
  Save-Diag
 }
}
function End-Hook($Ctx){
 $script:Diag.trial_dir=$Ctx.TrialDir
 $script:Diag.last_log=$Ctx.Log
 $st=Read-LastStatus $Ctx.Log
 $status=''
 if($null -ne $st){$status=[string]$st.status}
 $script:Diag.phases+=@{action='attempt_end';etapa=$script:EtapaAtual;attempt=$Ctx.Attempt;exit_code=$Ctx.ExitCode;status=$status;at=(Get-Date -Format o)}
 Save-Diag
 if($status -eq 'settled' -and [int]$Ctx.ExitCode -eq 0){
  $script:Diag.settled_log=$Ctx.Log
  (@{ts=(Get-Date -Format o);motivo='settled_fim_do_ensaio';origem='controlador_ensaio1'} | ConvertTo-Json -Compress) | Set-Content -Encoding UTF8 (Join-Path (Join-Path $Ctx.TrialDir 'work') 'HALT_SISTEMA')
  Log ('ensaio1: settled na tentativa '+$Ctx.Attempt+'; HALT_SISTEMA escrito (fim do ensaio)')
 }
 if($script:EtapaAtual -eq 'dry' -and $status -eq 'dry_dispatch_validated' -and [int]$Ctx.ExitCode -eq 0){
  # Etapa DRY concluida: STOP para o supervisor encerrar limpo SEM
  # relancar (o dry e one-shot por trial).
  $script:Diag.settled_log=$Ctx.Log
  (@{ts=(Get-Date -Format o);motivo='dry_dispatch_validated_fim_etapa_dry';origem='controlador_ensaio1'} | ConvertTo-Json -Compress) | Set-Content -Encoding UTF8 (Join-Path (Join-Path $Ctx.TrialDir 'work') 'HALT_SISTEMA')
  Log ('ensaio1: dry_dispatch_validated na tentativa '+$Ctx.Attempt+'; HALT_SISTEMA escrito (fim da etapa dry)')
 }
 if($status -eq 'manual_review_reconnect_diverged' -and $ProducaoDbPath -ne ''){
  # Issue #274 (decisao registrada 09/12): divergencia de reconnect com
  # a MESMA conta DEMO da producao - o contrato aberto que a memoria do
  # trial nao conhece pode ser DA PRODUCAO. Cruzamento read-only
  # (portfolio x order_intents da producao; guarda do runner INTOCAVEL):
  # 100% casado = 'esperado sem fix' + relanca na hora, SEM HALT; sem
  # casamento ou cruzamento ilegivel = HALT real (caminho abaixo).
  $env:ODT_CRUZA_SERVICE=$env:ODT_CFG_SERVICE
  $env:ODT_CRUZA_USERNAME=$env:ODT_CFG_USERNAME
  $env:ODT_CRUZA_PIN=$env:ODT_CFG_PIN
  $env:ODT_CRUZA_DB_PRODUCAO=$ProducaoDbPath
  $cruzaOut=(& $script:PyExe -X utf8 $script:CruzaPath 2>$null)
  $cruzaRc=$LASTEXITCODE
  $cruza=$null
  if($cruzaOut){try{$cruza=($cruzaOut|Select-Object -Last 1|ConvertFrom-Json)}catch{$cruza=$null}}
  $cruzaRes='ilegivel'
  if($null -ne $cruza){$cruzaRes=[string]$cruza.resultado}
  $script:Diag.phases+=@{action='cruza_divergencia';etapa=$script:EtapaAtual;attempt=$Ctx.Attempt;rc=$cruzaRc;resultado=$cruzaRes;at=(Get-Date -Format o)}
  Save-Diag
  if($cruzaRc -eq 0 -and $null -ne $cruza -and $cruza.resultado -eq 'esperado_sem_fix'){
   $marker=@{ts=(Get-Date -Format o);attempt=[int]$Ctx.Attempt;resultado='esperado_sem_fix';detalhe=[string]$cruza.detalhe;origem='controlador_ensaio1'}
   ($marker|ConvertTo-Json -Compress)|Set-Content -Encoding UTF8 (Join-Path (Join-Path $Ctx.TrialDir 'work') 'CRUZA_ESPERADO_SEM_FIX.json')
   if($null -ne $script:SlotDaTentativa -and [math]::Floor([double](Get-Date -UFormat %s)/900) -gt $script:SlotDaTentativa -and $cfg.MaxMinutes -lt $MaxMinutesEstendido){
    # Perdeu slot no relancamento: janela estende pra 105 min (decisao registrada 09/12).
    $cfg.MaxMinutes=$MaxMinutesEstendido
    $script:Diag.phases+=@{action='janela_estendida_105';etapa=$script:EtapaAtual;attempt=$Ctx.Attempt;at=(Get-Date -Format o)}
    Save-Diag
   }
   Log ('ensaio1: divergencia 100% casada com a producao na tentativa '+$Ctx.Attempt+' ('+[string]$cruza.detalhe+'); esperado sem fix - relancamento liberado, SEM HALT')
   return
  }
  Log ('ensaio1: divergencia NAO casada (ou cruzamento ilegivel) na tentativa '+$Ctx.Attempt+'; HALT real')
 }
 if([int]$Ctx.ExitCode -eq 3 -or $status.StartsWith('manual_review') -or $status -eq 'stop_failed_manual_review'){
  # BUY incerto: STOP imediato e REVISAO - NUNCA repetir.
  $script:Diag.manual_review=$true
  (@{ts=(Get-Date -Format o);motivo=('manual_review:'+$status);origem='controlador_ensaio1'} | ConvertTo-Json -Compress) | Set-Content -Encoding UTF8 (Join-Path (Join-Path $Ctx.TrialDir 'work') 'HALT_SISTEMA')
  Log ('ensaio1: manual_review na tentativa '+$Ctx.Attempt+'; HALT_SISTEMA imediato; REVISAO obrigatoria')
 }
 Save-Diag
}
function Gate-AntesDeRelancar($Ctx){
 # t1c (Driver na revisao do t1b): SO se relanca janela SEM SINAL
 # auditada. Qualquer BUY/intent incerto/saida sem prova BLOQUEIA: o
 # supervisor PARA (rc 3) e o desfecho vira REVISAO MANUAL.
 $anterior=[int]$Ctx.ProximaTentativa-1
 $logAnt=Join-Path (Join-Path ([string]$Ctx.TrialDir) ('attempt_{0:d3}' -f $anterior)) 'exec.log'
 $st=Read-LastStatus $logAnt
 $status=''
 if($null -ne $st){$status=[string]$st.status}
 if($status -ne 'no_signal_documented'){
  # Issue #274: divergencia de reconnect SO relanca com o marcador do
  # cruzamento DESTA tentativa (End-Hook ja provou 100% casado).
  $liberadoCruza=$false
  if($status -eq 'manual_review_reconnect_diverged'){
   $mk=Join-Path (Join-Path ([string]$Ctx.TrialDir) 'work') 'CRUZA_ESPERADO_SEM_FIX.json'
   if(Test-Path $mk){
    $mj=$null
    try{$mj=Get-Content $mk -Raw|ConvertFrom-Json}catch{$mj=$null}
    if($null -ne $mj -and [int]$mj.attempt -eq $anterior){$liberadoCruza=$true}
   }
  }
  if(-not $liberadoCruza){
   $script:Diag.phases+=@{action='gate_bloqueou';etapa=$script:EtapaAtual;motivo='status_anterior';status=$status;attempt=$anterior;at=(Get-Date -Format o)}
   Save-Diag
   throw ('GATE_RELAUNCH:status_anterior='+$status)
  }
  $script:Diag.phases+=@{action='gate_cruza_liberou';etapa=$script:EtapaAtual;attempt=$anterior;at=(Get-Date -Format o)}
  Save-Diag
 }
 $trialDb=Join-Path ([string]$Ctx.TrialDir) 'run.sqlite'
 & $script:PyExe -X utf8 $script:CheckerPath --audit-empty --db-path $trialDb 2>$null |Out-Null
 if($LASTEXITCODE -ne 0){
  $script:Diag.phases+=@{action='gate_bloqueou';etapa=$script:EtapaAtual;motivo='banco_sujo';attempt=$anterior;at=(Get-Date -Format o)}
  Save-Diag
  throw 'GATE_RELAUNCH:banco_sujo'
 }
 & $script:PyExe -X utf8 $script:CheckerPath --pre --service $env:ODT_CFG_SERVICE --username $env:ODT_CFG_USERNAME --pin $env:ODT_CFG_PIN --runner $script:RunnerPath 2>$null |Out-Null
 if($LASTEXITCODE -ne 0){
  $script:Diag.phases+=@{action='gate_bloqueou';etapa=$script:EtapaAtual;motivo='pre_falhou';attempt=$anterior;at=(Get-Date -Format o)}
  Save-Diag
  throw 'GATE_RELAUNCH:pre_falhou'
 }
 $script:Diag.phases+=@{action='gate_liberou';etapa=$script:EtapaAtual;attempt=$anterior;at=(Get-Date -Format o)}
 Save-Diag
}
# v22x2 (Driver 00:28, commit 7): com -UniversoForexCompleto o
# simbolo dos gates/manifesto NAO pode ser o $Symbol (fica R_100) nem
# hardcode - e o par REALMENTE operado, lido do cycle-log da rodada
# via checker --resolve-symbol (fail-closed: rc!=0 ou symbol vazio =
# throw, nunca gate com par errado).
function Resolve-SymbolOperado([string]$Py,[string]$Checker,[string]$WorkRoot){
 $out=(& $Py -X utf8 $Checker --resolve-symbol --work-root $WorkRoot 2>$null)
 if($LASTEXITCODE -ne 0){throw 'SYMBOL_OPERADO_FALHOU'}
 $sym=[string](($out|ConvertFrom-Json).symbol)
 if([string]::IsNullOrEmpty($sym)){throw 'SYMBOL_OPERADO_FALHOU'}
 return $sym
}
$symbolDry=$Symbol
$symbolBuy=$Symbol
$symbolEvid=$Symbol
$extrasEnsaio=@('--feed-reconnect','on','--feed-tick-watchdog-s','10','--e4-memory-enabled','--feed-tick-log','--export-votes-jsonl','--prompt-variant','anti_bias')
$extrasDry=@($extrasEnsaio)+@('--dry-dispatch')
if($RunnerExtraFlags.Count -gt 0){
 $extrasEnsaio=$extrasEnsaio+$RunnerExtraFlags
 $extrasDry=$extrasDry+$RunnerExtraFlags
}
# Issue #268 (decisao registrada 09/12): o ensaio valida o fix no MESMO perfil
# da producao - o launcher injeta ODT_FALLBACK_ANTECIPADO_E20=1 (cancelamento
# antecipado E-20 do fallback forcado, frente a) e ODT_QUORUM_5DE8=1 (regra de
# quorum da producao); o controlador propaga pelo proprio env ao runner filho.
$env:ODT_FALLBACK_ANTECIPADO_E20='1'
$env:ODT_QUORUM_5DE8='1'
$cfg=@{Pythonw=$pythonwCfg;PythonExe=$pythonExeCfg;RepoDir=$RepoDir;StreamWrapper=(Join-Path $PSScriptRoot 'runner-wrapper-nonadmin.py');OutDir=$OutDir;MaxMinutes=$maxMinCfg;CleanPauseSeconds=5;BackoffSeconds=@(5,15,60);MaxAttempts=$maxAttemptsCfg;MaxJanelasLimpas=$maxJanelasCfg;MaxRelaunchesGlobal=0;MaxRelaunchesPerWindow=0;RelaunchWindowSeconds=600;CodeHash=$CodeHash;Service=$env:ODT_CFG_SERVICE;Username=$env:ODT_CFG_USERNAME;PinPlain=$env:ODT_CFG_PIN;LlmService=$env:ODT_CFG_LLM_SERVICE;LlmUsername=$env:ODT_CFG_LLM_USERNAME;StopGraceSeconds=120;OnAttemptRunning={param($ctx)Running-Hook $ctx};OnAttemptEnd={param($ctx)End-Hook $ctx};OnBeforeRelaunch={param($ctx)Gate-AntesDeRelancar $ctx};RunnerExtraArgs=$extrasDry;ChildConfirmSeconds=2}
if ($StopServerPorta -ge 0) { $cfg['StopServerPorta'] = $StopServerPorta }
# t2b (decisao registrada): forex exige SyntheticMode=$false + Symbols no
# supervisor; R_100 segue o default sintetico (byte-identico).
$cfg.SyntheticMode=$false;$cfg.Symbols=@($Symbol)
# v22x (commit 6): universo forex = SyntheticMode desligado e SEM
# Symbols. v22x36h (decisao registrada): universo forex COMPLETO
# = os 25 pares via --universo-forex-25 (sem a flag o supervisor
# cairia no universo PAIRS de 3). Exclui -Symbol explicito.
# v22x36h fix (Driver 16:49): a flag entra nos DOIS arrays de extras -
# os ramos Dry/Buy REATRIBUEM cfg.RunnerExtraArgs ($extrasDry/
# $extrasEnsaio), e injetar so no cfg ja montado PERDIA a flag nos
# dois ramos. Assim os 25 pares rodam no DRY e no BUY.
if($UniversoForexCompleto){
 if($PSBoundParameters.ContainsKey('Symbol')){throw 'UNIVERSO_EXCLUI_SYMBOL'}
 $cfg.SyntheticMode=$false
 $cfg.Symbols=@()
 $extrasEnsaio=$extrasEnsaio+@('--universo-forex-25')
 $extrasDry=$extrasDry+@('--universo-forex-25')
}
if(-not [string]::IsNullOrEmpty($SeedBaseStudyDir)){$cfg.SeedBaseStudyDir=$SeedBaseStudyDir}
if($UsarWatchdog){$cfg.WatchdogPath=(Join-Path $RepoDir 'scripts\runner_watchdog.py')}
$zipPath=Join-Path $OutDir 'ensaio1-evidencia.zip'
try{
 Save-Diag
 $script:PyExe=$cfg.PythonExe
 $script:CheckerPath=Join-Path $RepoDir 'scripts\check_ensaio1_live_demo.py'
 # Issue #274: cruzamento read-only divergencia x producao (mesmo padrao
 # do checker: script versionado chamado pelo python do runtime).
 $script:CruzaPath=Join-Path $RepoDir 'scripts\cruza_divergencia_producao.py'
 $script:ZipEvidenciaPath=Join-Path $RepoDir 'ops\host\zip_evidencia.py'
 $script:RunnerPath=Join-Path $RepoDir 'scripts\aceite_1_live_demo.py'
 # Exclusividade ANTES de lancar: nenhum runner do ensaio vivo.
 if(@(Get-RunnerProcs).Count -gt 0){throw 'EXCLUSIVIDADE_VIOLADA'}
 $script:Diag.phases+=@{action='exclusividade_ok';at=(Get-Date -Format o)}
 # Trava PRE-despacho: qualquer falha aborta ANTES de subir o runner
 # (stdout/stderr preservados como evidencia; rc != 0 nunca passa).
 $preOut=Join-Path $OutDir 'checker-pre.stdout.txt'
 $preErr=Join-Path $OutDir 'checker-pre.stderr.txt'
 $preTxt=(& $cfg.PythonExe -X utf8 $script:CheckerPath --pre --service $env:ODT_CFG_SERVICE --username $env:ODT_CFG_USERNAME --pin $env:ODT_CFG_PIN --runner $script:RunnerPath 2>$preErr)
 $rcPre=$LASTEXITCODE
 if($null -ne $preTxt){[IO.File]::WriteAllText($preOut,($preTxt -join "`n"))}
 $script:Diag.phases+=@{action='pre';rc=$rcPre;at=(Get-Date -Format o)};Save-Diag
 if($rcPre -ne 0){throw 'ENSAIO1_ABORTADO_PRE'}
 if($etapaSel -eq 'Dry'){
  # ETAPA DRY (t1d): fluxo real ate o dispatch_validated, SEM compra.
  $script:EtapaAtual='dry'
  $script:DispatchVisto=$false
  $script:Diag.stop_escrito=$false
  $script:RunClock=[Diagnostics.Stopwatch]::StartNew()
  $cfg.RunnerExtraArgs=$extrasDry
  $rcDry=Invoke-SupervisorProducao $cfg
  $script:Diag.supervisor_rc=$rcDry
  $script:Diag.trial_dry=$script:Diag.trial_dir
  Save-Diag
  Assert-NoRunner 'pos_dry'
  if($rcDry -ne 0){
   if($rcDry -eq 3){$script:Resultado='ENSAIO1_REVISAO_MANUAL';throw 'ENSAIO1_DRY_ALERTA_SUPERVISOR'}
   throw ('SUPERVISOR_ALERTA:rc='+$rcDry)
  }
  if($script:Diag.manual_review){$script:Resultado='ENSAIO1_REVISAO_MANUAL';throw 'ENSAIO1_DRY_REVISAO'}
  # Checker do ensaio DRY real: com dry_ok a etapa PARA aqui com
  # evidencia (o manifesto sai no finally, depois do zip).
  $dryWork=Join-Path $script:Diag.trial_dry 'work'
  $dryDb=Join-Path $script:Diag.trial_dry 'run.sqlite'
  $dryLog=$script:Diag.settled_log
  if($null -eq $dryLog){$dryLog=$script:Diag.last_log}
  if($null -eq $dryLog){throw 'ENSAIO1_SEM_LOG'}
  # Janela SEM par operado (sem dispatch_validated) nao e falha de software
  # por si: cai no checker --post --dry com o simbolo padrao, que audita o
  # banco (0 ordens, 0 intents, 0 outbox) e so devolve rc 2 (INCONCLUSIVO)
  # nesse caso. Qualquer outro rc com resolve falho continua FAIL abaixo.
  $symResolveFalhou=$false
  if($UniversoForexCompleto){
   try{$symbolDry=Resolve-SymbolOperado $cfg.PythonExe $script:CheckerPath $dryWork}
   catch{
    if($_.Exception.Message -eq 'SYMBOL_OPERADO_FALHOU'){
     $symResolveFalhou=$true;$symbolDry=$Symbol
     $script:Diag.phases+=@{action='symbol_sem_par_operado';at=(Get-Date -Format o)};Save-Diag
    }else{throw}
   }
  }
  $dryPostOut=Join-Path $OutDir 'checker-dry.stdout.txt'
  $dryPostErr=Join-Path $OutDir 'checker-dry.stderr.txt'
  $dryTxt=(& $cfg.PythonExe -X utf8 $script:CheckerPath --post --dry --work-root $dryWork --db-path $dryDb --stdout-json $dryLog --symbol $symbolDry --pin $env:ODT_CFG_PIN 2>$dryPostErr)
  $rcDryPost=$LASTEXITCODE
  if($null -ne $dryTxt){[IO.File]::WriteAllText($dryPostOut,($dryTxt -join "`n"))}
  $script:Diag.phases+=@{action='post_dry';rc=$rcDryPost;at=(Get-Date -Format o)};Save-Diag
  if($rcDryPost -eq 3){$script:Resultado='ENSAIO1_REVISAO_MANUAL';throw 'ENSAIO1_DRY_REVISAO'}
  if($symResolveFalhou -and $rcDryPost -ne 2){throw 'SYMBOL_OPERADO_FALHOU'}
  if($rcDryPost -eq 2){
   # t1d : sem sinal/teto = INCONCLUSIVO auditado, NUNCA
   # falha de software; intent reservado/pendencia segue falhando
   # (o checker devolve rc 1 nesses casos, nao 2).
   $script:Resultado='ENSAIO1_INCONCLUSIVO'
   # decisao registrada: janela SEM sinal (status no_signal_documented, ja
   # auditada pelo checker: 0 ordens/0 intents/0 outbox) sai rc 0 com
   # SEM_SINAL_NA_JANELA. market_closed/feed/stopped seguem INCONCLUSIVO rc 2.
   # Issue 631: SEM_SINAL_NA_JANELA e evidencia ACEITA e exige votos
   # gravados > 0 provados pelo checker (mesmo gate da emissao). Trial
   # inteiro em janela fechada termina no_signal com 0 votos: segue
   # INCONCLUSIVO rc 2 para o gerador reagendar na reabertura, nunca
   # REPROVADO na emissao nem prova queimada.
   $stDry=''
   try{$lnDry=(Get-Content -LiteralPath $dryLog | Where-Object {$_ -match '^\s*\{'} | Select-Object -Last 1);$stDry=[string](($lnDry|ConvertFrom-Json).status)}catch{$stDry=''}
   $votosDry=$null
   try{$lnChk=($dryTxt | Where-Object {$_ -match '^\s*\{'} | Select-Object -Last 1);$votosDry=($lnChk|ConvertFrom-Json).votos_gravados}catch{$votosDry=$null}
   # Motivo do rc 2 SEMPRE gravado no diag (market_closed, feed_unavailable_persistent,
   # stopped_by_owner, no_signal_documented...). Nao dispara nada: so registro.
   $script:Diag.motivo_inconclusivo=$stDry
   $script:Diag.votos_gravados=$votosDry
   $script:Diag.phases+=@{action='dry_inconclusivo';motivo=$stDry;votos=$votosDry;at=(Get-Date -Format o)};Save-Diag
   if($stDry -eq 'no_signal_documented' -and $null -ne $votosDry -and [int]$votosDry -gt 0){
    $script:Resultado='SEM_SINAL_NA_JANELA'
    $script:Diag.phases+=@{action='sem_sinal_na_janela';at=(Get-Date -Format o)};Save-Diag
   }
  }elseif($rcDryPost -ne 0){throw 'ENSAIO1_DRY_REPROVADO'}
  else{
   $script:Diag.phases+=@{action='dry_aceito';at=(Get-Date -Format o)};Save-Diag
   $script:Resultado='ENSAIO1_DRY_OK'
  }
 }else{
  # ETAPA BUY (t1d): EXIGE referencia verificavel ao dry aceito ANTES
  # de qualquer runner (Driver; decisao registrada: o Driver libera o BUY).
  if([string]::IsNullOrEmpty($DryEvidence)){throw 'ENSAIO1_DRY_EVIDENCIA_AUSENTE'}
  if($UniversoForexCompleto){
   try{$symbolEvid=[string]((Get-Content $DryEvidence -Raw | ConvertFrom-Json).symbol)}catch{$symbolEvid=''}
   if([string]::IsNullOrEmpty($symbolEvid)){throw 'ENSAIO1_DRY_EVIDENCIA_SEM_SIMBOLO'}
  }
  & $cfg.PythonExe -X utf8 $script:CheckerPath --valida-dry-evidence --evidence $DryEvidence --pin $env:ODT_CFG_PIN --code-hash $CodeHash --symbol $symbolEvid 2>$null|Out-Null
  if($LASTEXITCODE -ne 0){throw 'ENSAIO1_DRY_EVIDENCIA_INVALIDA'}
  $script:Diag.phases+=@{action='dry_evidence_aceita';evidence=$DryEvidence;at=(Get-Date -Format o)};Save-Diag
  # v22x2 (Driver 00:30): BUY fail-closed no par validado - o runner
  # recebe --par-validado-dry e NUNCA despacha outro candidato, mesmo
  # com feeds/payout mudando entre DRY e BUY.
  if($UniversoForexCompleto){$extrasEnsaio=$extrasEnsaio+@('--par-validado-dry', $symbolEvid)}
  # trial e relogio NOVOS, mesmas flags de producao: ciclo NOVO, nunca
  # reutiliza sinal/reserva do dry.
  $script:EtapaAtual='buy'
  $script:DispatchVisto=$false
  $script:Diag.stop_escrito=$false
  $script:RunClock=[Diagnostics.Stopwatch]::StartNew()
  $cfg.RunnerExtraArgs=$extrasEnsaio
  $rc=Invoke-SupervisorProducao $cfg
  $script:Diag.supervisor_rc=$rc
  $script:Diag.trial_buy=$script:Diag.trial_dir
  Save-Diag
  # Ausencia EXIGIDA ao fim da sessao (reprova se sobrar processo).
  Assert-NoRunner 'pos_supervisor'
  $script:Diag.phases+=@{action='ausencia_confirmada';at=(Get-Date -Format o)};Save-Diag
  if($rc -ne 0){
   if($rc -eq 3){$script:Resultado='ENSAIO1_REVISAO_MANUAL';throw 'ENSAIO1_BUY_ALERTA_SUPERVISOR'}
   throw ('SUPERVISOR_ALERTA:rc='+$rc)
  }
  if($script:Diag.manual_review){$script:Resultado='ENSAIO1_REVISAO_MANUAL'}
  else{
   $stdoutAlvo=$script:Diag.settled_log
   if($null -eq $stdoutAlvo){$stdoutAlvo=$script:Diag.last_log}
   if($null -eq $stdoutAlvo){throw 'ENSAIO1_SEM_LOG'}
   $trialWork=Join-Path $script:Diag.trial_buy 'work'
   $trialDb=Join-Path $script:Diag.trial_buy 'run.sqlite'
   if($UniversoForexCompleto){
    $symbolBuy=Resolve-SymbolOperado $cfg.PythonExe $script:CheckerPath $trialWork
    if($symbolBuy -ne $symbolEvid){throw 'ENSAIO1_BUY_SIMBOLO_DIVERGENTE'}
   }
   $postOut=Join-Path $OutDir 'checker-post.stdout.txt'
   $postErr=Join-Path $OutDir 'checker-post.stderr.txt'
   $postTxt=(& $cfg.PythonExe -X utf8 $script:CheckerPath --post --work-root $trialWork --db-path $trialDb --stdout-json $stdoutAlvo --symbol $symbolBuy --pin $env:ODT_CFG_PIN 2>$postErr)
   $rcPost=$LASTEXITCODE
   if($null -ne $postTxt){[IO.File]::WriteAllText($postOut,($postTxt -join "`n"))}
   $script:Diag.phases+=@{action='post';rc=$rcPost;at=(Get-Date -Format o)}
   $statusFinal=@{0='ENSAIO1_OK';2='ENSAIO1_INCONCLUSIVO';3='ENSAIO1_REVISAO_MANUAL'}[[int]$rcPost]
   if($null -eq $statusFinal){$statusFinal='ENSAIO1_REPROVADO'}
   $script:Resultado=$statusFinal
  }
 }
}catch{
 $script:Diag.failed=$_.Exception.Message
 if($_.Exception.Message -eq 'ENSAIO1_ABORTADO_PRE'){$script:Resultado='ENSAIO1_ABORTADO_PRE'}
 elseif($script:Resultado -ne 'ENSAIO1_REVISAO_MANUAL' -and $script:Resultado -ne 'ENSAIO1_INCONCLUSIVO' -and $script:Resultado -ne 'SEM_SINAL_NA_JANELA'){$script:Resultado='ENSAIO1_REPROVADO'}
}finally{
 # Parada graciosa de emergencia + ausencia EXIGIDA tambem na saida por
 # erro; sobrevivente aqui reprova (nunca runner solto).
 try{
  if($null -ne $script:Diag.trial_dir){
   # v22x3 (decisao registrada): parada de emergencia do controlador =
   # HALT_SISTEMA com motivo; a sentinela sagrada STOP/STOP_DONO
   # continua so com dono.
   (@{ts=(Get-Date -Format o);motivo='parada_emergencia_finally';origem='controlador_ensaio1'} | ConvertTo-Json -Compress) | Set-Content -Encoding UTF8 (Join-Path (Join-Path $script:Diag.trial_dir 'work') 'HALT_SISTEMA') -ErrorAction SilentlyContinue
  }
  try{Assert-NoRunner 'finally'}catch{
   $script:Diag.failed='AUSENCIA_NAO_CONFIRMADA:finally'
   $script:Resultado='ENSAIO1_REPROVADO'
  }
 }catch{
  $script:Diag.phases+=@{action='finally_erro';erro=$_.Exception.GetType().Name;at=(Get-Date -Format o)}
 }
 $cfg.PinPlain=$null
 $script:Diag.finished=(Get-Date -Format o)
 $script:Diag.resultado=$script:Resultado
 Save-Diag
 # ZIP cronologia+evidencia (sem o pin: ele nunca e gravado em arquivo).
 try{
  if(Test-Path $zipPath){Remove-Item $zipPath -Force}
  $alvos=@((Join-Path $OutDir 'controlador-ensaio1-diag.json'),(Join-Path $OutDir 'supervisor_producao.log'),(Join-Path $OutDir 'checker-pre.stdout.txt'),(Join-Path $OutDir 'checker-pre.stderr.txt'),(Join-Path $OutDir 'checker-dry.stdout.txt'),(Join-Path $OutDir 'checker-dry.stderr.txt'),(Join-Path $OutDir 'checker-post.stdout.txt'),(Join-Path $OutDir 'checker-post.stderr.txt'))
  if($null -ne $script:Diag.trial_dry){$alvos+=$script:Diag.trial_dry}
  if($null -ne $script:Diag.trial_buy){$alvos+=$script:Diag.trial_buy}
  # t1f (decisao registrada): ZIP pelo Python de producao (zipfile, entradas
  # POSIX). Compress-Archive grava separador invertido no PS5.1. Sem
  # Python garantido, falha fechado com mensagem clara.
  if($null -eq $cfg.PythonExe -or -not (Test-Path $cfg.PythonExe)){throw 'ENSAIO1_SEM_PYTHON_ZIP'}
  & $cfg.PythonExe -X utf8 $script:ZipEvidenciaPath $zipPath ($alvos|Where-Object {Test-Path $_})
  if($LASTEXITCODE -ne 0){throw 'ENSAIO1_ZIP_FALHOU'}
 }catch{
  $script:Diag.phases+=@{action='zip_erro';erro=$_.Exception.GetType().Name;at=(Get-Date -Format o)}
  Save-Diag
 }
 # t1d: a etapa Dry aceita PARA com evidencia verificavel - manifesto
 # com sha256 do zip + code-hash + account_ref derivado do pin (o BUY
 # exige -DryEvidence apontando para ele; o Driver libera o BUY).
 if($script:Resultado -eq 'ENSAIO1_DRY_OK' -or $script:Resultado -eq 'SEM_SINAL_NA_JANELA'){
  try{
   $trialDryId=Split-Path -Leaf $script:Diag.trial_dry
   $stdoutAlvo=$script:Diag.settled_log
   if($null -eq $stdoutAlvo){$stdoutAlvo=$script:Diag.last_log}
   if($null -eq $stdoutAlvo){throw 'ENSAIO1_SEM_LOG'}
   if(-not $stdoutAlvo.StartsWith($script:Diag.trial_dry)){throw 'ENSAIO1_LOG_FORA_DO_TRIAL'}
   $stdoutRel=($stdoutAlvo.Substring($script:Diag.trial_dry.Length+1)).Replace('\','/')
   # t1e (registro:26 item 1): stdout_rel/symbol no manifesto; a
   # validacao reexecuta o post-dry nos artefatos do zip.
   $resultadoTrial='dry_ok';$dbTrialArg=@()
   if($script:Resultado -eq 'SEM_SINAL_NA_JANELA'){$resultadoTrial='no_signal_documented';$dbTrialArg=@('--db-path',(Join-Path $script:Diag.trial_dry 'run.sqlite'))}
   & $cfg.PythonExe -X utf8 $script:CheckerPath --emite-dry-evidence --pin $env:ODT_CFG_PIN --code-hash $CodeHash --trial-id $trialDryId --zip-path $zipPath --out (Join-Path $OutDir 'ensaio1-dry-evidence.json') --stdout-rel $stdoutRel --symbol $symbolDry --resultado-trial $resultadoTrial @dbTrialArg 2>$null|Out-Null
   if($LASTEXITCODE -ne 0){throw 'emite_falhou'}
   # o dono: o launcher procura a evidencia no caminho calculado pela
   # funcao caminho_evidencia (UM ponto, sem string duplicada aqui). O work-root
   # e EXPLICITO (-WorkRoot = o --work-root da tarefa Logon; RuntimeRoot e a
   # instalacao Python e OutDir e independente). Copia manifesto E o zip
   # adjacente (a validacao acha o zip ao lado do manifesto pelo zip_name).
   # Falha aqui REPROVA o DRY: evidencia fora do lugar = HALT gate_evidencia depois.
   $evCanon=(& $cfg.PythonExe -X utf8 (Join-Path $RepoDir 'scripts\launcher_demo_continuo.py') --imprime-caminho-evidencia --work-root $workRootCfg --runner-commit $CodeHash 2>$null)
   if($LASTEXITCODE -ne 0 -or [string]::IsNullOrEmpty($evCanon)){throw 'caminho_evidencia_falhou'}
   $evCanon=([string]($evCanon | Select-Object -First 1)).Trim()
   $evDirCanon=(Split-Path -Parent $evCanon)
   New-Item -ItemType Directory -Force -Path $evDirCanon | Out-Null
   Copy-Item -LiteralPath $zipPath -Destination (Join-Path $evDirCanon (Split-Path -Leaf $zipPath)) -Force
   Copy-Item -LiteralPath (Join-Path $OutDir 'ensaio1-dry-evidence.json') -Destination $evCanon -Force
   $script:Diag.phases+=@{action='dry_evidence_caminho_canonico';path=$evCanon;at=(Get-Date -Format o)}
   $script:Diag.phases+=@{action='dry_evidence_emitida';at=(Get-Date -Format o)}
  }catch{
   $script:Diag.failed='DRY_EVIDENCE_NAO_EMITIDA'
   $script:Resultado='ENSAIO1_REPROVADO'
  }
  Save-Diag
 }
 Remove-Item Env:ODT_CFG_PIN -ErrorAction SilentlyContinue
}
Write-Output $script:Resultado
if($script:Resultado -eq 'ENSAIO1_OK' -or $script:Resultado -eq 'ENSAIO1_DRY_OK' -or $script:Resultado -eq 'SEM_SINAL_NA_JANELA'){exit 0}
elseif($script:Resultado -eq 'ENSAIO1_INCONCLUSIVO'){exit 2}
elseif($script:Resultado -eq 'ENSAIO1_REVISAO_MANUAL'){exit 3}
else{exit 1}
