# Driver diagnostic proposal. Must be reviewed and run only from commit archive.
# Real supervisor, real DEMO runner, no BUY. No global firewall rule.
param(
 [Parameter(Mandatory=$true)][string]$RepoDir,
 [Parameter(Mandatory=$true)][string]$RuntimeRoot,
 [Parameter(Mandatory=$true)][string]$OutDir,
 [Parameter(Mandatory=$true)][string]$RpcDir,
 [Parameter(Mandatory=$true)][string]$CodeHash,
 [ValidateSet('InProcess','Exhaustion')][string]$Mode='InProcess',
 [int]$TransientCutMilliseconds=8500,
 [int]$DeadlineSeconds=2400,
 [ValidateSet('BetweenCycles','DuringCollection')][string]$CutTiming='BetweenCycles',
 [string[]]$FeedHosts=@('ws.derivws.com','api.derivws.com')
)
$ErrorActionPreference='Stop'
$identity=[Security.Principal.WindowsIdentity]::GetCurrent()
$principal=[Security.Principal.WindowsPrincipal]::new($identity)
if($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){throw 'NONADMIN_REQUIRED'}
if($TransientCutMilliseconds -lt 8000 -or $TransientCutMilliseconds -gt 15000){throw 'CUT_DURATION_NOT_REVIEWED'}
$dummy=ConvertTo-SecureString 'UNUSED-DOT-SOURCE-ONLY' -AsPlainText -Force
# EMENDA (Driver 19:53): o dot-source roda no escopo ATUAL — os defaults
# do supervisor (RepoDir='C:\odt-aceite\build', CodeHash=381fa7a...)
# sobrescreveriam os params do controlador. Passar os DOIS explicitamente
# (RuntimeRoot/RpcDir nao sao params do supervisor e nao sofrem).
. (Join-Path $PSScriptRoot 'supervisor_producao.ps1') -Pin $dummy -Service unused -Username unused -LlmService unused -LlmUsername unused -OutDir $OutDir -RepoDir $RepoDir -CodeHash $CodeHash
# Runtime is exclusive to the test. Refuse every outsider before cutting.
$programs=@(($RuntimeRoot+'\venv\Scripts\python.exe'),($RuntimeRoot+'\venv\Scripts\pythonw.exe'),($RuntimeRoot+'\cpython313\pythonw.exe'))
$script:Diag=@{mode=$Mode;started=(Get-Date -Format o);admin=$false;cut=$false;removed=$false;first_exit6=$null;recovered=$false}
$script:CutClock=$null
$script:RunClock=[Diagnostics.Stopwatch]::StartNew()
$script:Rule='ODT_V22M_DRIVER-'+[guid]::NewGuid().ToString('N')
function Save-Diag(){[IO.File]::WriteAllText((Join-Path $OutDir 'drop-diagnostic.json'),($script:Diag|ConvertTo-Json -Depth 8))}
function Rpc([string[]]$Arguments){
 $req=Join-Path $RpcDir (([guid]::NewGuid().ToString('N'))+'.req.json');$res=$req.Replace('.req.json','.res.json')
 [IO.File]::WriteAllText(($req+'.tmp'),(@{Args=@($Arguments)}|ConvertTo-Json -Compress));Move-Item ($req+'.tmp') $req
 $timer=[Diagnostics.Stopwatch]::StartNew()
 while(-not (Test-Path $res)){if($timer.Elapsed.TotalSeconds -gt 20){throw 'FIREWALL_RPC_TIMEOUT'};Start-Sleep -Milliseconds 50}
 $j=Get-Content $res -Raw -Encoding UTF8|ConvertFrom-Json
 if([int]$j.Rc -ne 0){throw 'FIREWALL_RPC_FAILED'}
 return $j
}
function Own-Rules(){
 $j=Rpc @('advfirewall','firewall','show','rule','name=all')
 return @($j.Out|Where-Object {$_ -match [regex]::Escape($script:Rule)})
}
function Remove-Own(){
 # v22m2f4 (decisão registrada): cleanup NUNCA interfere no runner.
 # Idempotente: checa ANTES — regra ja ausente (ttl do helper ganhou a
 # corrida) conta como sucesso, sem nem tentar o delete. FALHA de
 # RPC/rede na checagem ou no delete vira warning no diag, nunca throw:
 # erro de cleanup so gera log; quem decide o resultado e a reconexao.
 # O throw RULE_REMOVAL_UNVERIFIED so resta para a anomalia real (delete
 # com rc=0 e a regra AINDA presente); a garantia final de remocao fica
 # no finally (varredura + OMNI_RULE_STILL_ACTIVE) e no ttl do helper.
 try{$antes=@(Own-Rules).Count}catch{$script:Diag.remove_own_warning='check_failed';Save-Diag;return}
 if($antes -eq 0){
  if(-not $script:Diag.removed){$script:Diag.removal_by='already_absent'}
  $script:Diag.removed=$true;$script:Diag.removal_at=(Get-Date -Format o)
  $script:Diag.removal_epoch=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()/1000.0;Save-Diag;return
 }
 try{Rpc @('advfirewall','firewall','delete','rule',('name='+$script:Rule))|Out-Null}
 catch{
  $script:Diag.remove_own_warning='delete_rpc_failed'
  # delete falhou mas a regra pode ter saido na corrida: ausencia = ok
  try{if(@(Own-Rules).Count -eq 0){
   if(-not $script:Diag.removed){$script:Diag.removal_by='race_absent'}
   $script:Diag.removed=$true;$script:Diag.removal_at=(Get-Date -Format o)
   $script:Diag.removal_epoch=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()/1000.0
  }}catch{}
  Save-Diag;return
 }
 if(@(Own-Rules).Count -gt 0){throw 'RULE_REMOVAL_UNVERIFIED'}
 if(-not $script:Diag.removed){$script:Diag.removal_by='controller'}
 $script:Diag.removed=$true;$script:Diag.removal_at=(Get-Date -Format o)
 $script:Diag.removal_epoch=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()/1000.0;Save-Diag
}
function Assert-Exclusive($Ctx){
 $all=@(Get-CimInstance Win32_Process);$root=@($all|Where-Object {$_.ProcessId -eq $Ctx.ProcessId})
 if($root.Count -ne 1 -or -not (Same-Instant $root[0].CreationDate $Ctx.ProcessCreated) -or $root[0].ExecutablePath -ne $Ctx.ProcessPath){throw 'RUNNER_IDENTITY_UNVERIFIED'}
 $members=@([int]$Ctx.ProcessId);$changed=$true
 while($changed){$changed=$false;foreach($p in $all){if($members -contains [int]$p.ParentProcessId -and $members -notcontains [int]$p.ProcessId){$members+=([int]$p.ProcessId);$changed=$true}}}
 $outsiders=@($all|Where-Object {$programs -contains $_.ExecutablePath -and $members -notcontains [int]$_.ProcessId})
 if($outsiders.Count -gt 0){throw 'TEST_RUNTIME_NOT_EXCLUSIVE'}
 foreach($p in @($all|Where-Object {$members -contains [int]$_.ProcessId})){if($programs -notcontains $p.ExecutablePath){throw 'UNEXPECTED_TEST_TREE_PROGRAM'}}
 return $members
}
function Running-Hook($Ctx){
 if($script:RunClock.Elapsed.TotalSeconds -gt $DeadlineSeconds){throw 'DIAGNOSTIC_DEADLINE'}
 if($script:Diag.cut -and -not $script:Diag.removed -and $Mode -eq 'InProcess' -and $script:CutClock.Elapsed.TotalMilliseconds -ge $TransientCutMilliseconds){Remove-Own}
 $path=Join-Path $Ctx.WorkRoot 'feed-ticks.jsonl'
 if(-not (Test-Path $path)){return}
 $ticks=@(Read-SharedLines $path|ForEach-Object {try{$x=$_|ConvertFrom-Json;if($x.type -eq 'FEED_TICK' -and $x.run_id -eq $Ctx.RunId -and $x.symbol -eq 'R_100'){$x}}catch{}})
 if($ticks.Count -eq 0){return}
 $members=Assert-Exclusive $Ctx
 $ticks=@($ticks|Where-Object {$members -contains [int]$_.pid})
 if($ticks.Count -eq 0){return}
 if(-not $script:Diag.cut){
  # v22m2c (decisão registrada): o instante do corte segue os eventos CYCLE
  # do proprio runner (feed-ticks.jsonl): (a) BetweenCycles = corta so
  # DEPOIS de um cycle_done (fora da janela de coleta; caso principal,
  # mede <10s); (b) DuringCollection = corta DENTRO da coleta (ultimo
  # evento collect_start) p/ provar o descarte do ciclo sem ordem.
  $cycs=@(Read-SharedLines $path|ForEach-Object {try{$x=$_|ConvertFrom-Json;if($x.type -eq 'CYCLE' -and $x.run_id -eq $Ctx.RunId -and $members -contains [int]$x.pid){$x}}catch{}})
  $last=($cycs|Sort-Object {[double]$_.emitted_epoch}|Select-Object -Last 1)
  if($null -eq $last){return}
  # v22m2e (Driver 20:44): entre ciclos o runner ESTACIONA ate a
  # proxima borda (sem recoleta na mesma; era ~1ms e invalidava a prova
  # do 'ciclo seguinte'). O corte principal cai NESSA espera observavel.
  if($CutTiming -eq 'BetweenCycles' -and $last.phase -ne 'cycle_done' -and $last.phase -ne 'waiting_next_edge'){return}
  if($CutTiming -eq 'DuringCollection' -and $last.phase -ne 'collect_start'){return}
  # Escopo do corte: SOMENTE IPs da Deriv (host resolvido NA HORA),
  # JUNTO com program= do runtime exclusivo (nunca regra global — o
  # executor e o collector de producao ficam fora). Sem resolucao = sem
  # corte (fail-closed), nunca regra ampla.
  $ips=@()
  # v22m2e (registro:30): resolver A E AAAA — a Deriv conecta via
  # IPv6 (Cloudflare 2606:4700::/32); filtrar so IPv4 derrubava o corte
  # (fail-closed segurou: nenhuma regra ampla foi criada).
  foreach($h in $FeedHosts){try{$ips+=@([System.Net.Dns]::GetHostAddresses($h)|Where-Object {$_.AddressFamily -eq 'InterNetwork' -or $_.AddressFamily -eq 'InterNetworkV6'}|ForEach-Object {$_.IPAddressToString})}catch{}}
  $ips=@($ips|Select-Object -Unique)
  if($ips.Count -eq 0){throw 'CUT_SCOPE_UNRESOLVED'}
  # Confere a conexao TCP por PID na hora do corte: um processo da
  # arvore do runner TEM que estar conectado aos IPs da Deriv.
  $conns=@(Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue|Where-Object {$members -contains [int]$_.OwningProcess -and $ips -contains $_.RemoteAddress})
  if($conns.Count -eq 0){return}
  if($CutTiming -eq 'DuringCollection'){
   # v22m2d (Driver 20:31): o ciclo cortado fica AMARRADO pelo entry_s
   # do collect_start que armou o corte — a prova de descarte so vale
   # para ESSE ciclo (uma coleta que terminou antes da queda ser
   # percebida NAO conta).
   $script:Diag.cut_cycle_entry_s=$last.entry_s
  }
  $script:Diag.cut_timing=$CutTiming;$script:Diag.cut_scope_ips=$ips
  $script:Diag.cut_tcp_connections=$conns.Count
  if(@(Own-Rules).Count -ne 0){throw 'RULE_COLLISION'}
  $script:Diag.cut_attempt=$Ctx.Attempt;$script:Diag.cut_run_id=$Ctx.RunId;$script:Diag.cut_members=$members
  $script:CutClock=[Diagnostics.Stopwatch]::StartNew()
  # EMENDA (Driver 19:53 item 2): a janela de INSTALACAO e medida a parte
  # (cut_requested_* -> cut_installed_*); cut_epoch passa a ser o FIM do
  # add das 3 regras — as medidas de recuperacao partem do corte REAL.
  $script:Diag.cut_requested_at=(Get-Date -Format o)
  $script:Diag.cut_requested_epoch=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()/1000.0
  foreach($program in $programs){
   $addArgs=@('advfirewall','firewall','add','rule',('name='+$script:Rule),'dir=out','action=block',('program='+$program),('remoteip='+($ips -join ',')))
   # EMENDA (Driver 19:53 item 3): no modo Exhaustion o corte precisa
   # sobreviver as 3 tentativas do pump (3x open_timeout 25s + backoffs
   # 1/2/4s ~= 82s) com margem; o watchdog padrao de 90s podia remover
   # o corte no meio do item 2 e falsear o resultado.
   # v22m2f (decisão registrada): a exaustao do pump agora e por TEMPO
   # TOTAL (default 120s) — o corte do Exhaustion precisa cobrir com
   # margem (180 -> 300).
   if($Mode -eq 'Exhaustion'){$addArgs+=('ttl=300')}
   # v22m2f (Driver 21:34 item 3): no InProcess a REMOCAO fica agendada
   # no HELPER (ttl=9s ~= alvo 8,5s), independente do laço de supervisao
   # — o watchdog OnAttemptRunning nao roda no backoff entre tentativas
   # e atrasou a remocao para 15,8s na (a) 21:44. Os caminhos Remove-Own
   # do controlador seguem como rede extra (idempotentes).
   if($Mode -eq 'InProcess'){$addArgs+=('ttl=9')}
   Rpc $addArgs|Out-Null
  }
  $script:Diag.cut_installed_at=(Get-Date -Format o)
  $script:Diag.cut_epoch=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()/1000.0
  $script:Diag.cut_install_s=$script:Diag.cut_epoch-$script:Diag.cut_requested_epoch
  $script:Diag.cut=$true;Save-Diag
  return
 }
 if(-not $script:Diag.removed){return}
 $post=@($ticks|Where-Object {[double]$_.tick_epoch -gt [double]$script:Diag.cut_epoch -and [double]$_.emitted_epoch -gt [double]$script:Diag.cut_epoch}|Sort-Object tick_epoch)
 if($post.Count -eq 0){return}
 if($Mode -eq 'InProcess' -and $Ctx.Attempt -ne $script:Diag.cut_attempt){throw 'UNEXPECTED_RESTART_IN_PROCESS_TEST'}
 if($Mode -eq 'Exhaustion' -and ($Ctx.Attempt -le 1 -or $null -eq $script:Diag.first_exit6)){return}
 if($Mode -eq 'InProcess'){
  # EMENDA (Driver 19:53 item 1): tick pos-corte sozinho NAO prova
  # reconnect — exige FEED_RECONNECT CONNECTED com attempt>=2, mesmo
  # run_id, PID da arvore do corte, emitido depois do corte INSTALADO
  # (cut_epoch = fim do add). Sem a prova: segue esperando.
  $recs=@(Read-SharedLines $path|ForEach-Object {try{$x=$_|ConvertFrom-Json;if($x.type -eq 'FEED_RECONNECT' -and $x.run_id -eq $Ctx.RunId -and $x.status -eq 'CONNECTED' -and [int]$x.attempt -ge 2 -and $members -contains [int]$x.pid -and [double]$x.emitted_epoch -gt [double]$script:Diag.cut_epoch){$x}}catch{}})
  if($recs.Count -eq 0){return}
  $script:Diag.reconnect_proof=$recs[0]
  # v22m2c (decisão registrada): a prova de recuperacao exige CICLOS —
  # smoke >=2 bordas (entry_s distintos) e o ciclo SEGUINTE concluido
  # depois da remocao do corte (pos-reconexao). Na variacao (b)
  # DuringCollection exige tambem o ciclo cortado concluido SEM ordem
  # (descarte: smoke nunca ordena; orders=0 confere na revisao offline).
  $cycs=@(Read-SharedLines $path|ForEach-Object {try{$x=$_|ConvertFrom-Json;if($x.type -eq 'CYCLE' -and $x.run_id -eq $Ctx.RunId){$x}}catch{}})
  $done=@($cycs|Where-Object {$_.phase -eq 'cycle_done'})
  $bordas=@($done|ForEach-Object {$_.entry_s}|Select-Object -Unique)
  $script:Diag.boundaries_observed=$bordas.Count
  $donePos=@($done|Where-Object {[double]$_.emitted_epoch -gt [double]$script:Diag.removal_epoch})
  if($bordas.Count -lt 2 -or $donePos.Count -eq 0){return}
  if($CutTiming -eq 'DuringCollection'){
   # v22m2d (Driver 20:31): descarte = o cycle_done do PROPRIO ciclo
   # cortado (entry_s amarrado no armem), concluido DEPOIS do corte,
   # com outcome documentado; e o next_cycle tem entry_s DISTINTO.
      # v22m2e (registro:30): outcome de DESCARTE — ciclo concluido
   # com direcao (v20_smoke_no_order) NAO prova descarte.
   $desc=@($done|Where-Object {[double]$_.emitted_epoch -gt [double]$script:Diag.cut_epoch -and $_.entry_s -eq $script:Diag.cut_cycle_entry_s -and $null -ne $_.outcome -and $_.outcome -ne 'v20_smoke_no_order'})
   # v22m2f5 (criterio do dev APROVADO peldecisão registrada: descarte
   # documentado OU conclusao normal valem; condicao de integridade do
   # ciclo cortado coberta no feed/diag pelo v22m2f6):
   # com o reconnect em processo (a (a) provou ~3,2s) o ciclo cortado
   # pode CONCLUIR NORMAL — o cycle_done com o MESMO entry_s do
   # collect_start que armou o corte tambem prova a (b); o outcome fica
   # registrado no diag (cut_cycle_completed=true).
   $comp=@($done|Where-Object {[double]$_.emitted_epoch -gt [double]$script:Diag.cut_epoch -and $_.entry_s -eq $script:Diag.cut_cycle_entry_s})
   if($desc.Count -gt 0){$script:Diag.discarded_cycle=$desc[0]}
   elseif($comp.Count -gt 0){$script:Diag.discarded_cycle=$comp[0];$script:Diag.cut_cycle_completed=$true}
   else{return}
   $donePos=@($donePos|Where-Object {$_.entry_s -ne $script:Diag.cut_cycle_entry_s})
   if($donePos.Count -eq 0){return}
  }
  $script:Diag.next_cycle=$donePos[0]
 }
 $script:Diag.recovered=$true;$script:Diag.recovery_at=(Get-Date -Format o);$script:Diag.recovery_tick=$post[0]
 $script:Diag.cut_to_observed_tick_s=$script:CutClock.Elapsed.TotalSeconds
 if($null -ne $script:Diag.first_exit6){$script:Diag.exit6_to_observed_tick_s=$script:RunClock.Elapsed.TotalSeconds-[double]$script:Diag.first_exit6}
 # This proves a new live tick, not generation/reconciliation. Final review
 # must require reconnect_attempt>=2 from runner diagnostics for InProcess.
 New-Item -ItemType File -Path (Join-Path $Ctx.WorkRoot 'STOP') -Force|Out-Null;Save-Diag
}
function End-Hook($Ctx){
 $script:Diag.last_child_exit=$Ctx.ExitCode;$script:Diag.last_child_attempt=$Ctx.Attempt
 if($Mode -eq 'Exhaustion' -and $Ctx.Attempt -eq 1){
  if([int]$Ctx.ExitCode -ne 6){throw 'EXHAUSTION_NOT_EXIT6'}
  $script:Diag.first_exit6=$script:RunClock.Elapsed.TotalSeconds;$script:Diag.exit6_at=(Get-Date -Format o)
  $script:Diag.cut_to_exit6_s=$script:CutClock.Elapsed.TotalSeconds
  Remove-Own
 }
 Save-Diag
}
$cfg=@{Pythonw=($RuntimeRoot+'\venv\Scripts\pythonw.exe');RepoDir=$RepoDir;StreamWrapper=(Join-Path $PSScriptRoot 'runner-wrapper-nonadmin.py');OutDir=$OutDir;MaxMinutes=40;CodeHash=$CodeHash;Service=$env:ODT_CFG_SERVICE;Username=$env:ODT_CFG_USERNAME;PinPlain=$env:ODT_CFG_PIN;LlmService=$env:ODT_CFG_LLM_SERVICE;LlmUsername=$env:ODT_CFG_LLM_USERNAME;StopGraceSeconds=20;MaxAttempts=1;MaxRelaunchesGlobal=1;MaxRelaunchesPerWindow=0;RelaunchWindowSeconds=600;BackoffSeconds=@(5);CleanPauseSeconds=0;OnAttemptRunning={param($ctx)Running-Hook $ctx};OnAttemptEnd={param($ctx)End-Hook $ctx};OnBeforeRelaunch=$null;RunnerExtraArgs=@('--feed-reconnect','on','--feed-tick-watchdog-s','10','--v20-smoke','--smoke-boundaries','2','--feed-tick-log','--export-votes-jsonl','--prompt-variant','anti_bias');ChildConfirmSeconds=2}
$env:AI_PROVIDERS_CHAIN='nvidia,groq';$env:AI_LLM_USERNAMES_GROQ='groq-1';$env:AI_MODELS_GROQ='openai/gpt-oss-120b';$env:ODT_RPC_DIR=$RpcDir
# v22m2f2 (decisão registrada + contrato de preflight do ):
# roda a MESMA config com --validate-config-only ANTES do helper e do
# supervisor (hidden, timeout 15s). Log mascarado: so status/fields,
# nunca argv nem valores. rc != 0 -> NAO cria helper nem inicia nada.
if($CodeHash -notmatch '^[0-9a-f]{40}$'){throw 'CONFIG_INVALID:CodeHash'}
$preTrial=New-TrialDir $OutDir
$preAtt=New-AttemptDir $preTrial 1
$preRunner=$RepoDir.TrimEnd('\')+'\scripts\aceite_1_live_demo.py'
$preArgv=@(Build-RunnerArgv $cfg $preRunner $preTrial $preAtt 1)+@('--validate-config-only')
$proc=Start-Process -FilePath $cfg.Pythonw -ArgumentList $preArgv -WindowStyle Hidden -PassThru
if(-not $proc.WaitForExit(15000)){try{$proc.Kill()}catch{};throw 'PREFLIGHT_TIMEOUT'}
$preStatus='';$preFields=''
foreach($l in (Get-Content -Encoding UTF8 $preAtt.Log -ErrorAction SilentlyContinue)){
 if($l -match '^\{'){try{$j=$l|ConvertFrom-Json;$preStatus=$j.status;if($j.fields){$preFields=($j.fields -join ',')}}catch{}}
}
Log ("preflight: rc={0} status={1} fields={2}" -f $proc.ExitCode,$preStatus,$preFields)
if($proc.ExitCode -ne 0 -or $preStatus -ne 'config_valid'){throw 'PREFLIGHT_CONFIG_INVALID'}
try{
 Save-Diag
 $rc=Invoke-SupervisorProducao $cfg
 $script:Diag.supervisor_rc=$rc;Save-Diag
 if(-not $script:Diag.recovered){throw 'RECOVERY_NOT_PROVEN'}
 # Offline evidence validation must additionally prove SQLite orders/intents0,
 # exact package hashes and post-cut generation; no PASS claimed by script.
}finally{
 if($script:Diag.cut -and -not $script:Diag.removed){Remove-Own}
 New-Item -ItemType File -Path (Join-Path $RpcDir 'STOP') -Force|Out-Null
 # EMENDA (decisão registrada): depois do STOP o helper roda o finally dele
 # (cleanup das regras + remocao da tarefa agendada). Esperar e conferir
 # SEM admin (leitura): NENHUMA regra Omni (ODT_) ativa + marca de
 # tarefa removida no log do helper. Resultado vai para o relatorio.
 # v22m2c (registro:58): esperar as DUAS condicoes no MESMO
 # deadline (o helper conclui a remocao da tarefa ~s DEPOIS das regras
 # zerarem; ler a marca uma vez so gerava HELPER_CLEANUP_UNVERIFIED
 # falso). 30s: cleanup medido em ~3s no drop r2.
 $sweepDeadline=(Get-Date).AddSeconds(30);$rest=@('pending');$taskOk=$false
 $helperLog=Join-Path $RpcDir 'admin-helper.log'
 while((Get-Date) -lt $sweepDeadline){
  $show=(& netsh advfirewall firewall show rule name=all 2>&1|Out-String)
  $rest=@([regex]::Matches($show,'ODT_'))
  $taskOk=(Test-Path $helperLog) -and ((Get-Content $helperLog -Raw -ErrorAction SilentlyContinue) -match 'HELPER_TASK_ABSENCE_VERIFIED')
  if($rest.Count -eq 0 -and $taskOk){break}
  Start-Sleep -Milliseconds 500
 }
 $script:Diag.omni_rules_remaining=$rest.Count
 $script:Diag.helper_task_absence_verified=$taskOk
 $cfg.PinPlain=$null;Remove-Item Env:ODT_CFG_PIN -ErrorAction SilentlyContinue
 $script:Diag.finished=(Get-Date -Format o);Save-Diag
 if($rest.Count -gt 0){throw 'OMNI_RULE_STILL_ACTIVE'}
 if(-not $script:Diag.helper_task_absence_verified){throw 'HELPER_CLEANUP_UNVERIFIED'}
}
