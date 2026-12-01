# Driver diagnostic proposal. Must be reviewed and run only from commit archive.
# Teste 4 de aceitacao (decisão registrada; f7c: decisão registrada + revisao do
# ): fechar e reabrir o app com a memoria salva, em CICLO REAL de
# DEMO (sem --v20-smoke, com --persist-panel-db: o painel avaliado
# persiste signals/votes REAIS e o caminho de ordem e saltado, ZERO
# ordens estrutural). UM trial fixo (mesmo run.sqlite/work nas 3
# execucoes):
#   A) ciclo real concluido (baseline com o runner VIVO) -> STOP graceful;
#   B) REABERTURA 1 -> novo ciclo persistido (baseline viva) -> KILL -9
#      SOMENTE na arvore do venv de teste com CreationDate conferida;
#   C) REABERTURA 2 -> novo ciclo persistido (baseline viva) -> STOP.
# A conclusao do ciclo e observada pelo PROPRIO run.sqlite (signals
# crescem), o runner nao emite eventos CYCLE novos (contrato do
# harness). O verificador SOMENTE LEITURA (check_memoria_restart.py)
# roda ANTES de parar/matar (baseline/hash com o runner vivo, em UMA
# transacao de leitura consistente) e DEPOIS (comparacao imediata):
# SQLite integro, baseline NAO vazio (signals/votes reais), contagens
# e hashes de linhas nunca regridem, estado dos agentes preservado,
# tag conta=DEMO, snapshot de recusas DEMO valido. Falha do checker
# encerra NA HORA (LASTEXITCODE != 0 SEMPRE reprova, stderr preservado)
# e o finally SEMPRE encerra a arvore e verifica a ausencia final.
# NUNCA apaga, poda ou escreve no app/db; DEMO apenas; PIN nunca em log.
param(
 [Parameter(Mandatory=$true)][string]$RepoDir,
 [Parameter(Mandatory=$true)][string]$RuntimeRoot,
 [Parameter(Mandatory=$true)][string]$OutDir,
 [Parameter(Mandatory=$true)][string]$CodeHash,
 [int]$CycleTimeoutSeconds=1500,
 [int]$DeadlineSeconds=5400
)
$ErrorActionPreference='Stop'
$identity=[Security.Principal.WindowsIdentity]::GetCurrent()
$principal=[Security.Principal.WindowsPrincipal]::new($identity)
if($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){throw 'NONADMIN_REQUIRED'}
if($CodeHash -notmatch '^[0-9a-f]{40}$'){throw 'CONFIG_INVALID:CodeHash'}
$script:RunClock=[Diagnostics.Stopwatch]::StartNew()
$script:Diag=@{test='restart_memoria';started=(Get-Date -Format o);phases=@();failed=$null;resultado=$null}
function Save-Diag(){[IO.File]::WriteAllText((Join-Path $OutDir 'restart-diagnostic.json'),($script:Diag|ConvertTo-Json -Depth 8))}
# Trial FIXO do teste (continuidade entre as execucoes).
$ts=Get-Date -Format 'yyyyMMdd-HHmmss'
$TrialDir=Join-Path $OutDir "trial_restart_$ts"
$WorkRoot=Join-Path $TrialDir 'work'
$DbPath=Join-Path $TrialDir 'run.sqlite'
New-Item -ItemType Directory -Force -Path $WorkRoot|Out-Null
# Runtime EXCLUSIVO do teste (o kill -9 nunca mira nada fora deste venv).
$programs=@(($RuntimeRoot+'\venv\Scripts\python.exe'),($RuntimeRoot+'\venv\Scripts\pythonw.exe'),($RuntimeRoot+'\cpython313\pythonw.exe'))
$script:UltimoCtx=$null
function Tree-Members([int]$RootId,$RootCreation){
 $all=@(Get-CimInstance Win32_Process);$members=@($RootId);$changed=$true
 while($changed){$changed=$false;foreach($p in $all){if($members -contains [int]$p.ParentProcessId -and $members -notcontains [int]$p.ProcessId){$members+=([int]$p.ProcessId);$changed=$true}}}
 # SOMENTE processos do runtime de teste podem ser mortos; o PID raiz so
 # vale se a CreationDate (DateTime do CIM, sem conversao) ainda for a
 # do processo que ESTE teste abriu, PID reutilizado NUNCA e morto.
 $alvo=@($all|Where-Object {$members -contains [int]$_.ProcessId -and $programs -contains $_.ExecutablePath})
 if($null -ne $RootCreation){
  $raiz=@($all|Where-Object {[int]$_.ProcessId -eq $RootId})
  if($raiz.Count -eq 1 -and $raiz[0].CreationDate -ne $RootCreation){
   $script:Diag.phases+=@{action='pid_reutilizado_ignorado';pid=$RootId;at=(Get-Date -Format o)}
   return @()
  }
 }
 return @($alvo|ForEach-Object {[int]$_.ProcessId})
}
function Invoke-Checker([string]$ExpectFile,[string]$SaveFile){
 # UMA chamada do verificador SOMENTE LEITURA com stdout/stderr/rc
 # preservados. LASTEXITCODE != 0 NUNCA passa: reprova mesmo que o
 # stdout traga um JSON (revisao do Driver, item 4).
 $errFile=$SaveFile+'.stderr.txt'
 $pyArgs=@((Join-Path $RepoDir 'scripts\check_memoria_restart.py'),'--db-path',$DbPath,'--work-root',$WorkRoot,'--require-memory')
 if($ExpectFile -and (Test-Path $ExpectFile)){$pyArgs+=@('--expect-min',$ExpectFile)}
 $pyArgs+=@('--save-snapshot',$SaveFile)
 $out=& (Join-Path $RuntimeRoot 'venv\Scripts\python.exe') -X utf8 @pyArgs 2>$errFile|Select-Object -Last 1
 $rc=$LASTEXITCODE
 $errTxt=''
 if(Test-Path $errFile){$errTxt=([IO.File]::ReadAllText($errFile)).Trim()}
 $tail=$errTxt
 if($tail.Length -gt 400){$tail=$tail.Substring($tail.Length-400)}
 $j=$null;try{$j=$out|ConvertFrom-Json}catch{}
 return @{rc=$rc;json=$j;stderr_tail=$tail;raw=$out}
}
function Wait-PanelCycle([int]$Exec,[int]$MinSignals,[string]$ExpectFile,[string]$SaveFile){
 # Ciclo concluido = o painel REAL foi persistido no run.sqlite
 # (signals >= MinSignals) com o runner VIVO. Estados TRANSITORIOS
 # esperados antes do primeiro ciclo (db ausente, tabelas ainda nao
 # criadas, baseline ainda vazio, snapshots ainda nao gravados) so
 # esperam; qualquer outra falha encerra na hora.
 $t0=[Diagnostics.Stopwatch]::StartNew()
 while($t0.Elapsed.TotalSeconds -lt $CycleTimeoutSeconds){
  if($script:RunClock.Elapsed.TotalSeconds -gt $DeadlineSeconds){throw 'DIAGNOSTIC_DEADLINE'}
  $r=Invoke-Checker $ExpectFile $SaveFile
  $j=$r.json
  if($null -eq $j){
   $script:Diag.failed=('CHECKER_SEM_JSON exec_'+$Exec+' rc='+$r.rc)
   $script:Diag.phases+=@{exec=$Exec;action='panel_wait';rc=$r.rc;stderr_tail=$r.stderr_tail}
   Save-Diag
   throw ('CHECKER_SEM_JSON:'+$Exec)
  }
  if($j.status -eq 'memory_ok' -and $j.counts.signals -ge $MinSignals){
   $script:Diag.phases+=@{exec=$Exec;action='baseline_viva';status=$j.status;counts=$j.counts;at=(Get-Date -Format o)}
   Save-Diag
   return $j
  }
  $transitorio=$false
  if($j.status -eq 'memory_corrupt' -and ($j.integrity -eq 'open_failed' -or $j.tabelas_ausentes)){$transitorio=$true}
  if($j.status -eq 'memory_regressed' -and ($j.baseline_vazio -or $j.snapshots_ausentes)){$transitorio=$true}
  if($j.status -eq 'memory_ok' -and $j.counts.signals -lt $MinSignals){$transitorio=$true}
  if(-not $transitorio){
   $script:Diag.failed=('PANEL_WAIT_FALHOU exec_'+$Exec+': '+$j.status)
   $script:Diag.phases+=@{exec=$Exec;action='panel_wait';rc=$r.rc;status=$j.status;stderr_tail=$r.stderr_tail}
   Save-Diag
   throw ('PANEL_WAIT_FALHOU:'+$j.status)
  }
  Start-Sleep -Seconds 10
 }
 throw 'CYCLE_TIMEOUT'
}
function Check-Memory([int]$Exec,[string]$ExpectFile,[string]$SaveFile){
 # Verificacao POS stop/kill contra a baseline viva da MESMA execucao.
 # rc!=0 reprova SEMPRE; status != memory_ok reprova NA HORA (nunca
 # segue para a proxima execucao).
 $r=Invoke-Checker $ExpectFile $SaveFile
 $j=$r.json
 $script:Diag.phases+=@{exec=$Exec;action='memory_check';rc=$r.rc;status=($(if($j){$j.status}else{'sem_json'}));stderr_tail=$r.stderr_tail}
 Save-Diag
 if($r.rc -ne 0){
  $script:Diag.failed=('CHECKER_RC exec_'+$Exec+' rc='+$r.rc+' status='+$(if($j){$j.status}else{'sem_json'}))
  Save-Diag
  throw ('CHECKER_FALHOU:'+$Exec)
 }
 if($null -eq $j){$script:Diag.failed='CHECKER_SEM_JSON';Save-Diag;throw 'CHECKER_SEM_JSON'}
 if($j.status -ne 'memory_ok'){
  $script:Diag.failed=('exec_'+$Exec+': '+$j.status)
  Save-Diag
  throw ('MEMORIA_RESTART_FALHOU:'+$j.status)
 }
}
function Get-SignalsCount([string]$SnapFile){
 $j=Get-Content $SnapFile -Encoding UTF8|ConvertFrom-Json
 return [int]$j.counts.signals
}
function Start-RunnerOnce([int]$Exec){
 $attDir=Join-Path $TrialDir ('attempt_{0:d3}' -f $Exec)
 New-Item -ItemType Directory -Force -Path $attDir|Out-Null
 $log=Join-Path $attDir 'exec.log';$err=Join-Path $attDir 'exec.err.log'
 $runId=('{0}-r{1:000}' -f "trial_restart_$ts",$Exec)
 $runner=$RepoDir.TrimEnd('\')+'\scripts\aceite_1_live_demo.py'
 # padrao do host: -X utf8 antes de -I -B (log nunca em cp1252)
 # --e4-memory-enabled: memoria LIGADA so nesta sessao de teste
 # (default do build inalterado), sem ela o teste nao prova nada.
 # v22m2f7c: ciclo REAL sem --v20-smoke, com --persist-panel-db: o
 # painel avaliado persiste signals/votes REAIS no run.sqlite e o
 # caminho de ordem e saltado (ZERO ordens estrutural, decisão registrada).
 $argLine=(@('-X','utf8','-I','-B',(Join-Path $PSScriptRoot 'runner-wrapper-nonadmin.py'),'--log',$log,'--',
  $runner,'--aceite1-live-demo','--synthetic-r100','--code-hash',$CodeHash,
  '--max-minutes','20','--db-path',$DbPath,'--work-root',$WorkRoot,
  '--service',$env:ODT_CFG_SERVICE,'--username',$env:ODT_CFG_USERNAME,'--pin',$env:ODT_CFG_PIN,
  '--llm-service',$env:ODT_CFG_LLM_SERVICE,'--llm-username',$env:ODT_CFG_LLM_USERNAME,
  '--feed-reconnect','on','--feed-tick-watchdog-s','10','--e4-memory-enabled',
  '--persist-panel-db','--feed-tick-log','--export-votes-jsonl','--prompt-variant','anti_bias'
 )|ForEach-Object {if($_ -match '\s'){'"'+$_+'"'}else{$_}}) -join ' '
 $env:ODT_RUN_ID=$runId
 $p=Start-Process -FilePath ($RuntimeRoot+'\venv\Scripts\pythonw.exe') -ArgumentList $argLine -WorkingDirectory $RepoDir -WindowStyle Hidden -RedirectStandardError $err -PassThru
 $h=$p.Handle  # identidade: ExitCode/HasExited so sobem depois do Handle
 $cim=@(Get-CimInstance Win32_Process|Where-Object {[int]$_.ProcessId -eq $p.Id})
 $creation=$null
 if($cim.Count -eq 1){$creation=$cim[0].CreationDate}
 $ctx=@{Process=$p;RunId=$runId;Log=$log;CreationDate=$creation}
 $script:UltimoCtx=$ctx
 return $ctx
}
function Assert-ProcessGone($Ctx,[string]$Fase){
 # Verificacao de AUSENCIA final: o processo saiu E nao resta ninguem
 # da arvore de teste (timeout/falha nunca deixa runner solto).
 $g=0
 while(-not $Ctx.Process.HasExited -and $g -lt 60){Start-Sleep -Seconds 1;$g+=1;$Ctx.Process.Refresh()}
 $restantes=@(Tree-Members $Ctx.Process.Id $Ctx.CreationDate)
 if(-not $Ctx.Process.HasExited -or $restantes.Count -gt 0){
  foreach($m in $restantes){try{Stop-Process -Id $m -Force -ErrorAction Stop}catch{}}
  Start-Sleep -Seconds 2
  $restantes=@(Tree-Members $Ctx.Process.Id $Ctx.CreationDate)
  if($restantes.Count -gt 0){throw ('AUSENCIA_NAO_CONFIRMADA:'+$Fase)}
 }
}
function Stop-Graceful($Ctx){
 New-Item -ItemType File -Path (Join-Path $WorkRoot 'STOP') -Force|Out-Null
 $g=0
 while(-not $Ctx.Process.HasExited -and $g -lt 120){Start-Sleep -Seconds 2;$g+=2;$Ctx.Process.Refresh()}
 if(-not $Ctx.Process.HasExited){throw 'GRACEFUL_NAO_HONRADO'}
 Remove-Item (Join-Path $WorkRoot 'STOP') -Force -ErrorAction SilentlyContinue
 Assert-ProcessGone $Ctx 'graceful'
}
function Kill-Tree9($Ctx){
 # kill -9 SOMENTE na arvore do venv de teste com CreationDate conferida
 foreach($m in @(Tree-Members $Ctx.Process.Id $Ctx.CreationDate)){try{Stop-Process -Id $m -Force -ErrorAction Stop}catch{}}
 Assert-ProcessGone $Ctx 'kill9'
}
try{
 Save-Diag
 # A) execucao 1: ciclo real persistido (baseline VIVA) -> STOP graceful
 $c=Start-RunnerOnce 1
 $script:Diag.phases+=@{exec=1;action='start';run_id=$c.RunId;pid=$c.Process.Id;at=(Get-Date -Format o)};Save-Diag
 $null=Wait-PanelCycle 1 1 '' (Join-Path $OutDir 'memoria-r1-pre.json')
 Stop-Graceful $c
 $script:Diag.phases+=@{exec=1;action='graceful_stop';exit_code=$c.Process.ExitCode;at=(Get-Date -Format o)}
 Check-Memory 1 (Join-Path $OutDir 'memoria-r1-pre.json') (Join-Path $OutDir 'memoria-r1-pos.json')
 # B) REABERTURA 1: novo ciclo persistido -> KILL -9 na arvore de teste
 $min2=(Get-SignalsCount (Join-Path $OutDir 'memoria-r1-pos.json'))+1
 $c=Start-RunnerOnce 2
 $script:Diag.phases+=@{exec=2;action='start';run_id=$c.RunId;pid=$c.Process.Id;at=(Get-Date -Format o)};Save-Diag
 $null=Wait-PanelCycle 2 $min2 (Join-Path $OutDir 'memoria-r1-pos.json') (Join-Path $OutDir 'memoria-r2-pre.json')
 Kill-Tree9 $c
 $script:Diag.phases+=@{exec=2;action='kill9';exit_code=$c.Process.ExitCode;at=(Get-Date -Format o)}
 Check-Memory 2 (Join-Path $OutDir 'memoria-r2-pre.json') (Join-Path $OutDir 'memoria-r2-pos.json')
 # C) REABERTURA 2: novo ciclo persistido -> STOP graceful
 $min3=(Get-SignalsCount (Join-Path $OutDir 'memoria-r2-pos.json'))+1
 $c=Start-RunnerOnce 3
 $script:Diag.phases+=@{exec=3;action='start';run_id=$c.RunId;pid=$c.Process.Id;at=(Get-Date -Format o)};Save-Diag
 $null=Wait-PanelCycle 3 $min3 (Join-Path $OutDir 'memoria-r2-pos.json') (Join-Path $OutDir 'memoria-r3-pre.json')
 Stop-Graceful $c
 $script:Diag.phases+=@{exec=3;action='graceful_stop';exit_code=$c.Process.ExitCode;at=(Get-Date -Format o)}
 Check-Memory 3 (Join-Path $OutDir 'memoria-r3-pre.json') (Join-Path $OutDir 'memoria-r3-pos.json')
 $script:Diag.resultado='RESTART_MEMORIA_OK'
}finally{
 # SEMPRE encerra o que restou do teste e verifica a ausencia final, 
 # timeout/falha do checker NUNCA deixa runner solto. Excecao aqui e
 # REGISTRADA (nunca engolida). So depois limpa o arquivo STOP e as envs.
 if($script:UltimoCtx){
  try{
   foreach($m in @(Tree-Members $script:UltimoCtx.Process.Id $script:UltimoCtx.CreationDate)){try{Stop-Process -Id $m -Force -ErrorAction Stop}catch{}}
   $script:UltimoCtx.Process.Refresh()
   $restantes=@(Tree-Members $script:UltimoCtx.Process.Id $script:UltimoCtx.CreationDate)
   if($restantes.Count -gt 0 -and -not $script:Diag.failed){$script:Diag.failed='AUSENCIA_NAO_CONFIRMADA:finally'}
  }catch{
   $script:Diag.phases+=@{action='finally_erro';erro=$_.Exception.GetType().Name;at=(Get-Date -Format o)}
  }
 }
 try{Remove-Item (Join-Path $WorkRoot 'STOP') -Force -ErrorAction SilentlyContinue}catch{
  $script:Diag.phases+=@{action='finally_erro';erro=$_.Exception.GetType().Name;at=(Get-Date -Format o)}
 }
 Remove-Item Env:ODT_CFG_PIN -ErrorAction SilentlyContinue
 Remove-Item Env:ODT_RUN_ID -ErrorAction SilentlyContinue
 $script:Diag.finished=(Get-Date -Format o);Save-Diag
}
